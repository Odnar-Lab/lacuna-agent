"""Windows-AppContainer über ctypes: Behälter anlegen und einen Prozess darin starten (nur Windows, siehe sandbox.py)."""

import ctypes
import msvcrt
import os
import subprocess
from ctypes import wintypes as W

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)
userenv = ctypes.WinDLL("userenv", use_last_error=True)


class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", W.DWORD)]


class SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [("AppContainerSid", ctypes.c_void_p), ("Capabilities", ctypes.POINTER(SID_AND_ATTRIBUTES)),
                ("CapabilityCount", W.DWORD), ("Reserved", W.DWORD)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR), ("lpTitle", W.LPWSTR)] + \
        [(n, W.DWORD) for n in ("dwX", "dwY", "dwXSize", "dwYSize", "dwXCountChars", "dwYCountChars",
                                "dwFillAttribute", "dwFlags")] + \
        [("wShowWindow", W.WORD), ("cbReserved2", W.WORD), ("lpReserved2", ctypes.c_void_p),
         ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE), ("hStdError", W.HANDLE)]


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE), ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]


class JOB_LIMITS(ctypes.Structure):      # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [("PerProcessUserTimeLimit", W.LARGE_INTEGER), ("PerJobUserTimeLimit", W.LARGE_INTEGER), ("LimitFlags", W.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", W.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", W.DWORD), ("SchedulingClass", W.DWORD),
                ("IoInfo", ctypes.c_ulonglong * 6), ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, W.LPCWSTR]
k32.CreateJobObjectW.restype = W.HANDLE
k32.SetInformationJobObject.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD]
k32.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
k32.TerminateJobObject.argtypes = [W.HANDLE, W.UINT]
k32.ResumeThread.argtypes = [W.HANDLE]
k32.ResumeThread.restype = W.DWORD
userenv.CreateAppContainerProfile.argtypes = [W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, ctypes.c_void_p, W.DWORD,
                                              ctypes.POINTER(ctypes.c_void_p)]
userenv.CreateAppContainerProfile.restype = ctypes.c_long
userenv.DeriveAppContainerSidFromAppContainerName.argtypes = [W.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
userenv.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_long
userenv.DeleteAppContainerProfile.argtypes = [W.LPCWSTR]
userenv.DeleteAppContainerProfile.restype = ctypes.c_long
adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(W.LPWSTR)]
adv.ConvertStringSidToSidW.argtypes = [W.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
k32.CreatePipe.argtypes = [ctypes.POINTER(W.HANDLE), ctypes.POINTER(W.HANDLE), ctypes.c_void_p, W.DWORD]
k32.SetHandleInformation.argtypes = [W.HANDLE, W.DWORD, W.DWORD]
k32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, W.DWORD, W.DWORD, ctypes.POINTER(ctypes.c_size_t)]
k32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, W.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                                          ctypes.c_void_p, ctypes.c_void_p]
k32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
k32.CreateProcessW.argtypes = [W.LPCWSTR, W.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, W.BOOL, W.DWORD, ctypes.c_void_p,
                               W.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(PROCESS_INFORMATION)]
k32.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
k32.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
k32.TerminateProcess.argtypes = [W.HANDLE, W.UINT]
k32.CloseHandle.argtypes = [W.HANDLE]
k32.LocalFree.argtypes = [ctypes.c_void_p]
adv.FreeSid.argtypes = [ctypes.c_void_p]


def profile(name: str):
    """(SID, SID als Text) des Behälters; legt ihn beim ersten Mal an."""
    sid = ctypes.c_void_p()
    hr = userenv.CreateAppContainerProfile(name, name, name, None, 0, ctypes.byref(sid))
    if hr & 0xFFFFFFFF == 0x800700B7:      # gibt es schon
        hr = userenv.DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(sid))
    if hr:
        raise OSError("AppContainer: HRESULT %08x" % (hr & 0xFFFFFFFF))
    text = W.LPWSTR()
    adv.ConvertSidToStringSidW(sid, ctypes.byref(text))
    value = text.value
    k32.LocalFree(text)
    return sid, value


def delete_profile(name: str) -> None:
    userenv.DeleteAppContainerProfile(name)


def sid_text(name: str) -> str:
    """SID eines Behälters als Text, ohne ihn anzulegen."""
    sid, text = ctypes.c_void_p(), W.LPWSTR()
    if userenv.DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(sid)):
        return ""
    adv.ConvertSidToStringSidW(sid, ctypes.byref(text))
    value = text.value or ""
    k32.LocalFree(text)
    adv.FreeSid(sid)
    return value


def _job() -> int:
    """Sammelbehälter: Schließt sich sein Handle (auch wenn Lacuna Agent abstürzt), beendet Windows alle Prozesse darin."""
    job = k32.CreateJobObjectW(None, None)
    limits = JOB_LIMITS(LimitFlags=0x2000)      # KILL_ON_JOB_CLOSE
    if not job or not k32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        raise ctypes.WinError(ctypes.get_last_error())
    return job


class Process:
    """Prozess im AppContainer mit der Schnittstelle, die tools.t_run_command von subprocess.Popen nutzt."""

    def __init__(self, argv: list, cwd: str, sid, net: bool, env: dict):
        self.returncode = None
        caps = SECURITY_CAPABILITIES(sid, None, 0, 0)
        if net:
            internet = ctypes.c_void_p()
            if not adv.ConvertStringSidToSidW("S-1-15-3-1", ctypes.byref(internet)):      # Fähigkeit „internetClient“
                raise ctypes.WinError(ctypes.get_last_error())
            allowed = (SID_AND_ATTRIBUTES * 1)(SID_AND_ATTRIBUTES(internet, 4))
            caps.Capabilities, caps.CapabilityCount = allowed, 1
        rd, wr = W.HANDLE(), W.HANDLE()
        if not k32.CreatePipe(ctypes.byref(rd), ctypes.byref(wr), None, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        with open(os.devnull, "rb") as nul:
            stdin = W.HANDLE(msvcrt.get_osfhandle(nul.fileno()))
            # Nur diese beiden Handles erbt der Prozess, nichts anderes aus Lacuna Agent.
            handles = (W.HANDLE * 2)(stdin, wr)
            for h in handles:
                k32.SetHandleInformation(h, 1, 1)
            size = ctypes.c_size_t()
            k32.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
            attrs = ctypes.create_string_buffer(size.value)
            # Jeder Schritt muss gelingen: Ohne SECURITY_CAPABILITIES liefe der Befehl sonst ungeschützt.
            if not (k32.InitializeProcThreadAttributeList(attrs, 2, 0, ctypes.byref(size))
                    and k32.UpdateProcThreadAttribute(attrs, 0, 0x00020009, ctypes.byref(caps), ctypes.sizeof(caps), None, None)
                    and k32.UpdateProcThreadAttribute(attrs, 0, 0x00020002, handles, ctypes.sizeof(handles), None, None)):
                err = ctypes.get_last_error()
                k32.CloseHandle(rd)
                k32.CloseHandle(wr)
                raise ctypes.WinError(err)
            si = STARTUPINFOEXW()
            si.StartupInfo.cb = ctypes.sizeof(si)
            si.StartupInfo.dwFlags = 0x100                                        # eigene Standard-Handles
            si.StartupInfo.hStdInput = stdin
            si.StartupInfo.hStdOutput = si.StartupInfo.hStdError = wr
            si.lpAttributeList = ctypes.addressof(attrs)
            pi = PROCESS_INFORMATION()
            line = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
            block = ctypes.create_unicode_buffer("".join("%s=%s\0" % (k, env[k]) for k in sorted(env, key=str.upper)) + "\0")
            # Angehalten starten (0x4): Er läuft erst los, wenn er im Sammelbehälter steckt. So entkommt kein Kindprozess.
            ok = k32.CreateProcessW(None, line, None, None, True, 0x00080000 | 0x08000000 | 0x400 | 0x4, block, cwd,
                                    ctypes.byref(si), ctypes.byref(pi))
            err = ctypes.get_last_error()
            k32.DeleteProcThreadAttributeList(attrs)
            if net:
                k32.LocalFree(internet)
        k32.CloseHandle(wr)
        if not ok:
            k32.CloseHandle(rd)
            raise ctypes.WinError(err)
        self._handle, self.pid, self._job = pi.hProcess, pi.dwProcessId, None
        try:
            self._job = _job()
            if not k32.AssignProcessToJobObject(self._job, pi.hProcess):
                raise ctypes.WinError(ctypes.get_last_error())
            k32.ResumeThread(pi.hThread)
        except OSError:
            k32.TerminateProcess(pi.hProcess, 1)
            for h in (pi.hProcess, rd, self._job):
                if h:
                    k32.CloseHandle(h)
            raise
        finally:
            k32.CloseHandle(pi.hThread)
        self.stdout = os.fdopen(msvcrt.open_osfhandle(rd.value, os.O_RDONLY), "rb", 0)

    def wait(self, timeout=None):
        if self.returncode is None:
            if k32.WaitForSingleObject(self._handle, 0xFFFFFFFF if timeout is None else int(timeout * 1000)):
                raise subprocess.TimeoutExpired("sandbox", timeout)
            code = W.DWORD()
            k32.GetExitCodeProcess(self._handle, ctypes.byref(code))
            self.returncode = code.value
            k32.CloseHandle(self._handle)
            k32.CloseHandle(self._job)      # beendet auch, was der Befehl im Hintergrund gestartet hat (wie unter Linux)
        return self.returncode

    def kill(self):
        if self.returncode is None:
            k32.TerminateJobObject(self._job, 1)
