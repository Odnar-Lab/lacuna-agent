"""Prüft Befehle auf zwei Dinge, die eine reine Musterliste nicht erkennt:

- Löschen, Verschieben, Umbenennen, Leeren oder Schreiben außerhalb der Ordner des Agenten, oder mit unklarem Ziel. Innerhalb arbeitet er frei.
- Schreiben auf Systempfade und Startdateien (.bashrc, Autostart …), so wie es auch write_file prüft.

Das fängt typische Fehler eines Modells ab und ist kein Schutz gegen Absicht: Ein Skript kann alles, was der Nutzer kann.
Dafür gibt es die Sandbox."""

import os
import re
import tempfile

from . import plat
from .i18n import tr

REMOVE = {"rm", "del", "erase", "unlink", "shred", "rmdir", "rd", "remove-item", "ri", "mv", "move", "move-item", "mi",
          "truncate", "clear-content", "clc",
          "ren", "rni", "rename", "rename-item"}
RENAME = {"ren", "rni", "rename-item"}      # das zweite Wort ist nur der neue Name
WRITE_ALL = {"tee", "tee-object", "touch", "mkdir", "md"}
WRITE_LAST = {"cp", "copy", "copy-item", "cpi", "ln", "install", "xcopy", "mv", "move", "move-item", "mi"}
WRITE_FIRST = {"set-content", "sc", "add-content", "ac", "out-file", "new-item", "ni"}
CHDIR = {"cd", "chdir", "pushd", "popd", "set-location", "sl", "push-location", "pop-location"}
SHELLS = {"bash", "sh", "zsh", "dash", "powershell", "pwsh", "cmd"}
SKIP = {"then", "do", "else", "elif", "if", "while", "until", "!", "time", "nohup", "env", "command", "exec", "nice", "builtin"}
_ASSIGN = re.compile(r"^\w+=")
_CMD_SWITCH = re.compile(r"^/[a-z](:\S*)?$", re.I)
# Schalter mit einem Wert, der kein Ziel ist
_NO_PATH = {"-encoding", "-filter", "-include", "-exclude", "-erroraction", "-ea", "-warningaction", "-value", "-itemtype", "-type",
            "-size", "-s", "--size", "-inputobject", "-width", "-newname"}
_TARGET = {"-destination", "-t", "--target-directory"}
_PATH = {"-path", "-literalpath", "-filepath", "-name"}
_HERE = re.compile(r"((?:^|[\n;&|])[ \t]*(?:cat|tee)\b[^\n]*?)<<-?[ \t]*(['\"]?)(\w+)\2([^\n]*)\n.*?\n[ \t]*\3(?=\s|$)", re.S)
_PS_HERE = re.compile(r"@(['\"])[ \t]*\n.*?\n\1@", re.S)
# Löschen oder Verschieben aus Programmzeilen heraus: Das Ziel ist hier nicht zu erkennen
_IN_CODE = re.compile(r"\brmtree\b|\bos\.(remove|unlink|rmdir|removedirs)\b|\bshutil\.move\b|\.unlink\(|\bfs\.(rm|unlink|rmdir)\w*\(|\]::(Delete|Move)\(|\.(Delete|MoveTo)\(|(\bForEach-Object|\bforeach|%)\s+(-MemberName\s+)?(Delete|MoveTo)\b", re.I)
_OPEN = re.compile(r"\$|`|%\w+%")      # nicht aufgelöste Variable
_NOWHERE = {"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty", "nul", "$null"}


def _segments(cmd: str) -> list:
    """Zerlegt in einzelne Befehle: [(Wörter, Ziele von > und >>)]. Anführungszeichen werden beachtet."""
    out, words, targets, inner = [], [], [], []
    buf, has, want = [], False, ""      # want: das nächste Wort gehört zu einer Umleitung

    def word():
        nonlocal has, want
        if has:
            w = "".join(buf)
            if want == ">":
                targets.append(w)
            elif want != "<":
                words.append(w)
            want = ""
        buf.clear()
        has = False

    def end():
        nonlocal words, targets, want
        word()
        if words or targets:
            out.append((words, targets))
        words, targets, want = [], [], ""

    i, n = 0, len(cmd)
    while i < n:
        c = cmd[i]
        if c in "'\"":
            j = i + 1
            while j < n and cmd[j] != c:
                j += 2 if c == '"' and not plat.IS_WIN and cmd[j] == "\\" else 1
            text = cmd[i + 1:j]
            buf.append(text)
            has = True
            if c == '"':
                inner += re.findall(r"\$\(([^()]*)\)|`([^`]*)`", text)
            i = j + 1
            continue
        if c == "\\" and not plat.IS_WIN and i + 1 < n and not cmd[i + 1].isalnum():
            if cmd[i + 1] != "\n":
                buf.append(cmd[i + 1])
                has = True
            i += 2
            continue
        if cmd.startswith("{}", i) or cmd.startswith("${", i):
            j = i + 2 if c == "{" else (cmd.find("}", i) + 1 or n)
            buf.append(cmd[i:j])
            has = True
            i = j
            continue
        if c == "#" and not has:
            while i < n and cmd[i] != "\n":
                i += 1
            continue
        if c in "<>":
            if has and re.fullmatch(r"\d|\*", "".join(buf)):      # 2> gehört zur Umleitung
                buf.clear()
                has = False
            word()
            while i < n and cmd[i] in "<>|":
                i += 1
            if i < n and cmd[i] == "&":
                m = re.match(r"&(\d|-)", cmd[i:])
                i += m.end() if m else 1
                if m:
                    continue
            want = c
            continue
        if c in ";|&\n(){}":
            end()
        elif c.isspace():
            word()
        else:
            buf.append(c)
            has = True
        i += 1
    end()
    for a, b in inner:
        out += _segments(a or b)
    return out


def _verb(words: list):
    """(Befehlsname, übrige Wörter) ohne vorangestellte Zuweisungen und Schlüsselwörter."""
    k = 0
    while k < len(words) and (words[k].lower() in SKIP or _ASSIGN.match(words[k])):
        k += 1
    if k == len(words):
        return "", []
    name = re.split(r"[\\/]", words[k])[-1].lower()
    return re.sub(r"\.exe$", "", name), words[k + 1:]


def _arguments(name: str, rest: list):
    """(Pfade ohne Schalter, ausdrücklich genannte Ziele, ausdrücklich genannte Pfade)"""
    plain, target, path = [], [], []
    if "-" in name or plat.IS_WIN:      # PowerShell: -Path:a.txt
        parts = [re.match(r"(-\w+):(.+)", w) for w in rest]
        rest = [x for w, m in zip(rest, parts) for x in (m.groups() if m and m[1].lower() in _PATH | _TARGET else (w,))]
    i, literal = 0, False
    while i < len(rest):
        w = rest[i]
        low = w.lower()
        if not literal and w == "--":
            literal = True
        elif not literal and low.startswith("--target-directory="):
            target.append(w.split("=", 1)[1])
        elif not literal and low in _NO_PATH and (low != "-s" or name == "truncate"):
            i += 1
        elif not literal and (low in _TARGET or low in _PATH) and i + 1 < len(rest):
            i += 1
            (target if low in _TARGET else path).append(rest[i])
        elif not literal and (w.startswith("-") or name in ("del", "erase", "rd", "rmdir", "move", "copy", "xcopy", "robocopy") and _CMD_SWITCH.match(w)):
            pass
        else:
            plain.append(w)
        i += 1
    if "-" in name or plat.IS_WIN:      # PowerShell: a.txt,b.txt sind zwei Dateien
        plain, target, path = ([p for w in ws for p in w.split(",") if p] for ws in (plain, target, path))
    return plain, target, path


# Laden und Entpacken: Programme, deren Zielangabe _arguments nicht kennt
_FETCH = {"curl", "wget", "iwr", "irm", "invoke-webrequest", "invoke-restmethod", "expand-archive", "unzip", "tar"}


def _outputs(name: str, rest: list) -> list:
    """Wohin ein Download oder Entpacken schreibt. "." ist der aktuelle Ordner."""
    out, plain = [], []

    def value(pattern: str) -> None:
        """Schalter, deren Wert ein Ziel ist: als eigenes Wort, angehängt oder mit = bzw. :"""
        for i, w in enumerate(rest):
            m = re.match(r"(?:%s)(?:[=:](.+))?$" % pattern, w)
            if m:
                out.extend([m[1]] if m[1] else rest[i + 1:i + 2])

    if name in ("curl", "iwr", "irm", "invoke-webrequest", "invoke-restmethod"):      # in PowerShell ist curl auch iwr
        value(r"(?i:-outf(?:i(?:l(?:e)?)?)?)")
    if name == "curl":
        value(r"-[sSLfkvgJ#]*o|--output|--output-dir")
        out += [m[1] for m in (re.match(r"-[sSLfkv]*o([^u].*)$", w) for w in rest) if m]      # -oDatei, nicht -OutFile
        if any(re.match(r"-[sSLfkvgJ#]*O$|--remote-name", w) for w in rest):
            out.append(".")
    elif name == "wget":
        value(r"-[qcNv]*O|--output-document|-P|--directory-prefix|-o|--output-file")
        if not out:
            out.append(".")
    elif name == "expand-archive":
        value(r"(?i:-dest[a-z]*)")
        if not out:
            plain = [w for i, w in enumerate(rest) if not w.startswith("-") and not (i and rest[i - 1].lower() in ("-path", "-literalpath"))]
            named = any(w.lower() in ("-path", "-literalpath") for w in rest)
            out.extend(plain[0 if named else 1:][:1] or ["."])
    elif name == "unzip":
        if not any(re.match(r"-[a-z]*[lptvz]", w) for w in rest):      # nur ansehen
            value(r"-d")
            out = out or ["."]
    elif name == "tar":
        flags = (rest[:1] if rest and not rest[0].startswith("-") else []) + [w for w in rest if re.match(r"-[A-Za-z]+$", w)]
        if "--extract" in rest or "--get" in rest or any("x" in f for f in flags):
            value(r"-C|--directory")
            out = out or ["."]
    return [w for w in out if w != "-"]


def temp_dirs() -> list:
    """Temp-Ordner des Systems. Zwischendateien dort sind alltäglich und fragen nicht nach."""
    dirs = [tempfile.gettempdir()] + ([] if os.name == "nt" else ["/tmp"])
    home = os.path.normcase(os.path.realpath(os.path.expanduser("~")))
    out = [os.path.normcase(os.path.realpath(d)) for d in dirs]
    # Zeigt die Temp-Variable auf den Benutzerordner, einen Ordner darüber oder das Laufwerk, gilt die Ausnahme nicht
    return [d for d in out if os.path.dirname(d) != d and not (home + os.sep).startswith(d.rstrip(os.sep) + os.sep)]


def in_temp(path: str) -> bool:
    p = os.path.normcase(os.path.realpath(path))      # eine Verknüpfung im Temp-Ordner nach draußen zählt nicht
    return any(p.startswith(d.rstrip(os.sep) + os.sep) for d in temp_dirs())


def check(cmd: str, roots: list, expand, protected) -> str:
    """Leer, wenn nichts auffällt, sonst der Grund für die Rückfrage.
    expand(Pfad) ersetzt ~ und übliche Variablen, protected(voller Pfad) nennt den Grund bei Systempfaden."""
    cmd = _PS_HERE.sub("''", _HERE.sub(r"\1\4", cmd.replace("\r\n", "\n")))
    unclear = tr("löscht oder verschiebt Dateien, das Ziel ist nicht eindeutig")
    bases = [roots[0]]      # alle Ordner, in denen der Befehl arbeiten könnte; None = unbekannt
    found = []

    def full(word: str) -> list:
        """Mögliche volle Pfade. None: nicht zu bestimmen."""
        w = re.sub(r"\$env:(\w+)", r"${\1}", word, flags=re.I)
        w = re.sub(r"\$(HOME\b|\{HOME\})", lambda _m: os.path.expanduser("~"), w, flags=re.I)
        w = expand(re.sub(r"^[\w.]+::", "", w))
        if _OPEN.search(w):
            return [None]
        if not plat.IS_WIN and re.match(r"[a-z]:[\\/]", w, re.I):
            return [w]
        if os.path.isabs(w):
            return [os.path.realpath(w)]
        return [os.path.realpath(os.path.join(b, w)) if b else None for b in bases]

    def inside(p: str) -> bool:
        p = os.path.normcase(p)
        return any(p == os.path.normcase(r) or p.startswith(os.path.normcase(r).rstrip(os.sep) + os.sep) for r in roots)

    def written(word: str) -> None:
        if word.lower() in _NOWHERE:
            return
        for p in full(word):
            why = protected(p if p else os.path.join(os.sep, re.split(r"[\\/]", word)[-1]))      # sonst zählt wenigstens der Dateiname
            if why:
                found.append((0, why))
            if p is None:
                found.append((2, tr("schreibt Dateien, das Ziel ist nicht eindeutig")))
            elif not inside(p) and not in_temp(p):
                found.append((1, tr("schreibt Dateien außerhalb des Arbeitsordners")))

    def robocopy(rest: list) -> None:
        options = {w.lower().split(":")[0] for w in rest if re.fullmatch(r"/[a-z]+(:.*)?", w, re.I)}
        folders = [w for w in rest if not re.fullmatch(r"/[a-z]+(:.*)?", w, re.I)]
        if len(folders) < 2:
            return
        changed = folders[1:2] + (folders[:1] if options & {"/mov", "/move"} else [])      # /MOVE leert auch die Quelle
        for w in changed:
            written(w)
            for p in full(w):
                if p is None:
                    found.append((2, unclear))
                elif not inside(p):
                    found.append((1, tr("kopiert mit robocopy in Ordner außerhalb des Arbeitsordners oder räumt dort auf")))

    def scan(text: str, depth: int) -> None:
        for words, targets in _segments(text):
            for t in targets:
                written(t)
            name, rest = _verb(words)
            low = [w.lower() for w in rest]
            if name in ("find", "xargs", "parallel"):
                k = next((k for k, w in enumerate(low) if re.split(r"[\\/]", w)[-1] in REMOVE and (name != "find" or low[k - 1] in ("-exec", "-execdir", "-ok", "-okdir"))), None)
                if k is not None:
                    found.append((2, unclear))
                continue
            if name in SHELLS and depth < 3:
                scan(" ".join(rest[1:]) if name == "cmd" and low and low[0] in ("/c", "/k") else "\n".join(w for w in rest if " " in w), depth + 1)
                continue
            if name == "robocopy":
                robocopy(rest)
                continue
            if name in _FETCH:
                for w in _outputs(name, rest):
                    written(w)
                continue
            plain, target, path = _arguments(name, rest)
            if name in CHDIR:
                new = full((plain + path)[0]) if plain + path else [None if "p" in name[:1] or not plat.IS_WIN else roots[0]]
                bases.extend(b for b in new if b not in bases)
                continue
            if name in WRITE_LAST:
                dest = (target or plain[-1:])[:1]
                for d in dest:
                    written(d)
                    for s in (plain + path if target else plain[:-1] + path):      # „cp .bashrc ~/“ schreibt ~/.bashrc
                        written(d.rstrip("\\/") + "/" + re.split(r"[\\/]", s.rstrip("\\/"))[-1])
            elif name in WRITE_FIRST:
                for w in path or plain[:1]:
                    written(w)
            elif name in WRITE_ALL:
                for w in plain + path:
                    written(w)
            elif name == "sed" and any(re.match(r"-[a-z]*i|--in-place", w) for w in low):
                script_given = any(re.match(r"-[a-z]*[ef]$|--(expression|file)", w) for w in low)
                for w in plain[0 if script_given else 1:] + path:      # das erste Wort ist sonst das sed-Programm, keine Datei
                    written(w)
            if name in REMOVE:
                every = (path or plain[:1]) if name in RENAME else plain + path + target
                if name in RENAME:
                    for w in plain[1:]:
                        written(re.split(r"[\\/]", w)[-1])      # „ren x .bashrc“
                if not every:
                    found.append((2, unclear))
                for w in every:
                    written(w)
                    for p in full(w):
                        if p is None:
                            found.append((2, unclear))
                        elif not inside(p):
                            found.append((1, tr("löscht oder verschiebt Dateien außerhalb des Arbeitsordners")))

    scan(cmd, 0)
    if _IN_CODE.search(cmd):
        found.append((2, unclear))
    return min(found)[1] if found else ""


# ---------------------------------------------------------------- Wofür „Immer erlauben“ gilt

# Programme, bei denen erst das zweite Wort sagt, was geschieht (git status, npm test)
_SUB = {"git", "npm", "pnpm", "yarn", "pip", "pip3", "docker", "podman", "cargo", "go", "dotnet", "gh", "uv", "make", "just", "poetry", "conda",
        "apt", "apt-get", "brew", "winget", "choco", "kubectl", "flatpak", "snap"}
# Führen eine Datei aus: frei ist dann genau diese Datei
_SCRIPT = {"python", "python3", "py", "node", "perl", "ruby", "php", "deno", "bun", "bash", "sh", "zsh", "dash", "powershell", "pwsh"}
# Starten beliebige andere Befehle: nur wortgleich
_ANY = {"cmd", "eval", "source", ".", "xargs", "parallel", "ssh", "npx", "bunx", "uvx", "awk", "gawk", "mawk", "watch", "timeout", "start", "start-process",
        "invoke-command", "icm", "start-job", "invoke-item", "ii", "sudo", "doas", "wsl", "script", "expect", "foreach-object", "where-object"}
_RUNS = {"run", "exec", "x", "compose", "shell"}
_AWAY = re.compile(r"(^|[=,:])(~|[\\/]|[a-z]:[\\/])|^-\w+[\\/~]|(^|[\\/=,])\.\.([\\/,]|$)|[$`]|%\w+%|::", re.I)


def kinds(cmd: str, roots: list) -> list:
    """Befehlsarten wie ["git status", "ls"], für die eine dauerhafte Freigabe gelten darf. Leer: nur wortgleich.
    Im Zweifel leer, zum Beispiel bei Pfaden außerhalb der Ordner, verschachtelten Befehlen und Programmtext in der Zeile."""
    text = _PS_HERE.sub("''", _HERE.sub(r"\1\4", cmd.replace("\r\n", "\n")))
    if "<<" in text or "$(" in text or "<(" in text or ">(" in text or "`" in text:
        return []

    def away(word: str) -> bool:
        for r in roots:      # volle Pfade in die eigenen Ordner sind in Ordnung
            for form in {r, r.replace("\\", "/")}:
                if os.path.normcase(word) == os.path.normcase(form) or os.path.normcase(word).startswith(os.path.normcase(form.rstrip("\\/") + "/")):
                    word = "." + word[len(form):]
        return bool(_AWAY.search(word))

    out = []
    for words, targets in _segments(text):
        if any(t.lower() not in _NOWHERE and away(t) for t in targets):
            return []
        if not words:
            continue
        name, rest = _verb(words[:1])[0], words[1:]
        if not name or away(words[0]) or any(away(w) for w in rest) or name in _ANY or name in SKIP:
            return []
        first = rest[0] if rest else ""
        if name in _SUB or name in _SCRIPT:
            if not first or first.startswith("-") or first.lower() in _RUNS:
                return []
            kind = words[0] + " " + first
        elif name in CHDIR:
            kind = " ".join(words)
        elif name == "find" and any(w.lower().startswith(("-exec", "-ok", "-fprint", "-fls")) for w in rest):
            return []
        elif name == "sed" and any(re.match(r"-[a-z]*i|--in-place", w) for w in rest):
            kind = "sed -i"      # ändert Dateien, das ist mehr als nur anzeigen
        else:
            kind = words[0]
        if kind not in out:
            out.append(kind)
    return out
