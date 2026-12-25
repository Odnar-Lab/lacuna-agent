"""Sandbox für Befehle: Ein Befehl sieht nur die Ordner des Agenten und hat ohne Freigabe kein Netz.

Windows: AppContainer (seit Windows 8 eingebaut, ohne Administratorrechte). Linux: bubblewrap, falls installiert.
macOS: nicht vorhanden. Ist die Sandbox verlangt, aber nicht möglich, wird der Befehl NICHT ungeschützt ausgeführt."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time

from . import plat, store
from .i18n import tr

_SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|SSH_AUTH|DBUS", re.I)
_granted = set()      # (SID, Ordner), für die das Zugriffsrecht in diesem Lauf schon eingetragen ist
_linux_ok = None
_linux_net_ok = None
_probed = 0.0      # wann zuletzt geprüft: Ein Fehlschlag gilt nur eine Minute (Pakete lassen sich nachinstallieren)


class SandboxError(ValueError):
    pass


def clean_env(env: dict) -> dict:
    """Schlüssel und Zugangsdaten aus Umgebungsvariablen gehören nicht in die Sandbox."""
    return {k: v for k, v in env.items() if not _SECRET_NAME.search(k)}


def status():
    """(verfügbar, Grund). Der Grund ist ein Satz für den Nutzer, wenn die Sandbox nicht geht."""
    global _linux_ok, _linux_net_ok, _probed
    if _linux_ok is False or _linux_net_ok is False:
        if time.monotonic() - _probed > 60:
            _linux_ok = _linux_net_ok = None
    if plat.IS_WIN:
        return True, ""
    if plat.IS_MAC:
        return False, tr("Unter macOS gibt es noch keine Sandbox.")
    if _linux_ok is None:
        exe = shutil.which("bwrap")
        _linux_ok, _probed = False, time.monotonic()
        if exe:
            try:
                _linux_ok = subprocess.run([exe, "--unshare-all", "--ro-bind", "/", "/", "true"],
                                           capture_output=True, timeout=10).returncode == 0
            except (OSError, subprocess.SubprocessError):
                pass
    if _linux_ok:
        return True, ""
    if shutil.which("bwrap"):
        return False, tr("bubblewrap ist installiert, aber dieses System lässt es nicht laufen (zum Beispiel durch AppArmor).")
    return False, tr("Die Sandbox braucht bubblewrap. Installiere es zum Beispiel mit: sudo apt install bubblewrap")


def _within(path: str, parent: str) -> bool:
    path, parent = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(parent))
    return path == parent or path.startswith(parent.rstrip(os.sep) + os.sep)


def check_roots(roots: list) -> None:
    """Zu weite oder heikle Ordner würden die Sandbox wertlos machen. Dann wird abgelehnt."""
    home = os.path.expanduser("~")
    system = [os.environ.get(n) for n in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")] \
        if plat.IS_WIN else ["/usr", "/etc", "/bin", "/boot", "/var"]
    program = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for root in roots:
        if (_within(root, program) or _within(program, root) or _within(home, root) or _within(root, store.APPDIR) or _within(store.APPDIR, root)
                or _within(root, os.path.join(home, ".ssh")) or any(d and _within(root, d) for d in system)):
            raise SandboxError(tr("Für die Sandbox ist der Ordner „{0}“ zu weit gefasst oder geschützt. "
                                  "Wähle beim Agenten einen Unterordner.", root))


# ---------------------------------------------------------------- Linux

# Internet wie unter Windows: pasta gibt der Sandbox ein eigenes Netz nach draußen. Der eigene Rechner bleibt gesperrt
# (keine Weiterleitung von Ports, kein Umweg über das Gateway), sonst könnte ein Befehl die Steuerung von Lacuna Agent
# erreichen und die Sandbox abschalten.
PASTA_ARGS = ["--config-net", "--quiet", "--no-map-gw", "-t", "none", "-u", "none", "-T", "none", "-U", "none"]
DNS_ADDR = "169.254.1.1"      # Namensauflösung: pasta leitet Anfragen an diese Adresse an den Rechner weiter


def linux_argv(argv: list, roots: list, net: bool = False) -> list:
    """Ohne net hat die Sandbox gar kein Netz. Mit net läuft bwrap innerhalb des Netzes von pasta, nie im Netz des Rechners."""
    out = [shutil.which("bwrap") or "bwrap", "--die-with-parent", "--unshare-all", "--new-session"]
    if net:
        out.append("--share-net")      # „geteilt“ wird hier das abgeschottete Netz von pasta
    for d in ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/lib32", "/etc/alternatives", "/etc/ssl", "/etc/pki",
              "/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/nsswitch.conf", "/etc/gitconfig", "/etc/hosts",
              "/etc/passwd", "/etc/group", "/etc/localtime"):
        out += ["--ro-bind-try", d, d]
    out += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--setenv", "HOME", "/tmp", "--setenv", "LC_ALL", "C.UTF-8"]
    # Ein für den Benutzer installiertes Python (wie unter Windows) lesbar machen.
    if _within(sys.base_prefix, os.path.expanduser("~")):
        out += ["--ro-bind-try", sys.base_prefix, sys.base_prefix]
    for root in roots:
        out += ["--bind", root, root]
    if not net:
        return out + ["--chdir", roots[0], "--"] + argv
    out += ["--ro-bind", _resolv_conf(), "/etc/resolv.conf", "--chdir", roots[0], "--"] + argv
    return [shutil.which("pasta") or "pasta"] + PASTA_ARGS + ["--dns-forward", DNS_ADDR, "--"] + out


def _resolv_conf() -> str:
    path = os.path.join(store.APPDIR, "sandbox-resolv.conf")
    with open(path, "w", encoding="ascii") as f:
        f.write("nameserver %s\n" % DNS_ADDR)
    return path


def net_status():
    """(verfügbar, Grund) für „Internet in der Sandbox erlauben“."""
    global _linux_net_ok, _probed
    ok, why = status()
    if not ok or plat.IS_WIN:
        return ok, why
    if _linux_net_ok is None:
        _linux_net_ok, _probed = False, time.monotonic()
        if shutil.which("pasta"):
            try:
                _linux_net_ok = subprocess.run(linux_argv(["true"], ["/tmp"], True), capture_output=True,
                                               timeout=20).returncode == 0
            except (OSError, subprocess.SubprocessError):
                pass
    if _linux_net_ok:
        return True, ""
    return False, tr("Für Internet in der Sandbox braucht es zusätzlich pasta. Installiere es zum Beispiel mit: sudo apt install passt")


# ---------------------------------------------------------------- Windows (AppContainer)

def container_name(agent_id: str, roots: list) -> str:
    """Je Agent und Ordnerauswahl ein eigener Behälter: So erbt kein Agent die Rechte eines anderen, und nach einem
    Ordnerwechsel gelten die alten Einträge für niemanden mehr."""
    key = "\n".join([agent_id] + [os.path.normcase(r) for r in roots])
    return "lacuna.sandbox." + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def _grant(sid: str, folder: str, rights: str) -> None:
    if (sid, folder) in _granted:
        return
    inherit = "" if os.path.isfile(folder) else "(OI)(CI)"      # bei Dateien trägt icacls mit (OI)(CI) nichts ein
    have = subprocess.run(["icacls", folder], capture_output=True, timeout=60, **plat.popen_kwargs()).stdout
    if ("%s:%s(%s)" % (sid, inherit, rights)).encode("ascii") in have:      # schon eingetragen: nicht erneut vererben
        _granted.add((sid, folder))
        return
    r = subprocess.run(["icacls", folder, "/grant", "*%s:%s%s" % (sid, inherit, rights), "/q"],
                       capture_output=True, timeout=300, **plat.popen_kwargs())
    if r.returncode:
        raise SandboxError(tr("Die Sandbox konnte das Zugriffsrecht für „{0}“ nicht eintragen.", folder))
    _granted.add((sid, folder))


def powershell_prefix(root: str) -> str:
    """PowerShell kann die übergeordneten Ordner nicht lesen und braucht deshalb ein eigenes Laufwerk auf den Arbeitsordner.
    Git hält den Ordner aus der Sandbox heraus für fremd, safe.directory hebt das für diesen Ordner auf."""
    q = root.replace("'", "''")
    return ("$null = New-PSDrive -Name Arbeit -PSProvider FileSystem -Root '%s'; Set-Location Arbeit:\\; "
            "$env:PYTHONIOENCODING='utf-8'; $env:GIT_CONFIG_COUNT='1'; $env:GIT_CONFIG_KEY_0='safe.directory'; "
            "$env:GIT_CONFIG_VALUE_0='%s'; " % (q, q.replace("\\", "/")))


def start(argv: list, roots: list, agent_id: str, net: bool, env: dict = None):
    """Startet argv in der Sandbox und gibt ein Objekt wie subprocess.Popen zurück (stdout, wait, returncode, pid)."""
    ok, why = status()
    if not ok:
        raise SandboxError(why)
    env = clean_env(dict(os.environ) if env is None else env)
    roots = roots[:1] + [r for r in roots[1:] if os.path.exists(r)]      # verschobene Anhänge oder Ordner
    check_roots(roots)
    if not plat.IS_WIN:
        net = net and net_status()[0]      # geht pasta nicht, läuft der Befehl ohne Netz, nie mit dem Netz des Rechners
        return subprocess.Popen(linux_argv(argv, roots, net), cwd=roots[0], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, env=env)
    from . import appcontainer
    name = container_name(agent_id, roots)
    sid, sid_text = appcontainer.profile(name)
    try:
        # Ein für den Benutzer installiertes Python ist sonst nicht lesbar (in „Programme“ ist es das ohnehin).
        own_python = [sys.base_prefix] if _within(sys.base_prefix, os.path.expanduser("~")) else []
        _remember(name, agent_id, roots + own_python)
        for root in roots:
            _grant(sid_text, root, "M")
        for folder in own_python:
            _grant(sid_text, folder, "RX")
        return appcontainer.Process(argv, roots[0], sid, net, env)
    finally:
        appcontainer.adv.FreeSid(sid)


_file = store.JsonFile("sandbox.json")      # Behälter -> {"agent", "folders"}, damit sie sich mit dem Agenten entfernen lassen
_file_lock = threading.Lock()


def _remember(name: str, agent_id: str, folders: list) -> None:
    with _file_lock:
        known = _file.read()
        if (known.get(name) or {}).get("folders") != folders:
            _file.write({**known, name: {"agent": agent_id, "folders": folders}})


def cleanup(agent_id: str) -> None:
    """Agent gelöscht: seine Behälter und deren Zugriffsrechte an den Ordnern entfernen. Die Ordner selbst bleiben unberührt."""
    if not plat.IS_WIN:
        return
    from . import appcontainer
    with _file_lock:
        known = dict(_file.read())
        for name in [n for n, e in known.items() if e.get("agent") == agent_id]:
            sid = appcontainer.sid_text(name)
            for folder in known[name].get("folders") or []:
                if sid and os.path.exists(folder):
                    subprocess.run(["icacls", folder, "/remove", "*" + sid, "/q"], capture_output=True, timeout=300, **plat.popen_kwargs())
                _granted.discard((sid, folder))
            appcontainer.delete_profile(name)
            del known[name]
            _file.write(known)


def forget() -> None:      # für Tests
    global _linux_ok, _linux_net_ok
    _granted.clear()
    _linux_ok = _linux_net_ok = None
