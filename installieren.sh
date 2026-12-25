#!/bin/sh
# Legt Verknüpfungen mit Symbol an (macOS: App im Ordner „Programme“ des Benutzers und auf dem Schreibtisch,
# Linux: Eintrag im Anwendungsmenü und auf dem Schreibtisch) und startet Lacuna Agent.
# Benötigt Python 3.10 oder neuer. Es werden nur diese Verknüpfungen angelegt. Unter Linux fragt das Skript außerdem, ob es fehlende Pakete für Sandbox und Schlüsselbund installieren darf.
cd "$(dirname "$0")" || exit 1

# Meldung ins Terminal. Ohne Terminal (Doppelklick) zusätzlich als Fenster, sonst sieht man nichts.
melden() {
  echo "$1"
  [ -t 1 ] && return
  if command -v zenity >/dev/null 2>&1; then zenity --info --no-wrap --title="Lacuna Agent" --text="$1" >/dev/null 2>&1
  elif command -v kdialog >/dev/null 2>&1; then kdialog --title "Lacuna Agent" --msgbox "$1" >/dev/null 2>&1
  elif command -v notify-send >/dev/null 2>&1; then notify-send "Lacuna Agent" "$1"
  fi
}

PY=$(command -v python3 || command -v python)
if [ -z "$PY" ] || ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
  melden "Python 3.10 oder neuer wird gebraucht (python.org oder die Paketverwaltung des Systems)."
  exit 1
fi
# Linux: Für die Sandbox (wie unter Windows: Befehle nur im Arbeitsordner) braucht es zwei Systempakete, für den Schlüsselbund (API-Schlüssel
# verschlüsselt wie unter Windows) ein drittes.
# Installiert wird nur nach Zustimmung, das Passwort fragt das System selbst ab.
zusatz_pakete() {
  [ "$(uname)" = Linux ] || return 0
  fehlt=""
  command -v bwrap >/dev/null 2>&1 || fehlt="bubblewrap"
  command -v pasta >/dev/null 2>&1 || fehlt="$fehlt passt"
  secret="libsecret-tools"
  if command -v dnf >/dev/null 2>&1 || command -v pacman >/dev/null 2>&1; then secret="libsecret"; fi
  command -v secret-tool >/dev/null 2>&1 || fehlt="$fehlt $secret"
  [ -n "$fehlt" ] || return 0
  if command -v apt-get >/dev/null 2>&1; then mgr="apt-get install -y"
  elif command -v dnf >/dev/null 2>&1; then mgr="dnf install -y"
  elif command -v zypper >/dev/null 2>&1; then mgr="zypper --non-interactive install"
  elif command -v pacman >/dev/null 2>&1; then mgr="pacman -S --needed --noconfirm"
  else melden "Für Sandbox und Schlüsselbund fehlen diese Pakete: $fehlt. Installiere sie über die Paketverwaltung."; return 0
  fi
  frage="Für Sandbox und Schlüsselbund fehlen diese Systempakete: $fehlt. Jetzt installieren? Dafür wird dein Passwort gebraucht."
  if [ -t 0 ]; then
    printf '%s [j/N] ' "$frage"; read -r antwort
    case "$antwort" in j|J|y|Y) sudo $mgr $fehlt || melden "Die Installation hat nicht geklappt. Lacuna Agent läuft trotzdem." ;; esac
  elif command -v pkexec >/dev/null 2>&1; then
    if command -v zenity >/dev/null 2>&1; then zenity --question --no-wrap --title="Lacuna Agent" --text="$frage" >/dev/null 2>&1 || return 0
    elif command -v kdialog >/dev/null 2>&1; then kdialog --title "Lacuna Agent" --yesno "$frage" >/dev/null 2>&1 || return 0
    else return 0
    fi
    pkexec $mgr $fehlt || melden "Die Installation hat nicht geklappt. Lacuna Agent läuft trotzdem."
  fi
}
zusatz_pakete

"$PY" -m lacuna --install-shortcuts || { melden "Die Verknüpfungen konnten nicht angelegt werden."; exit 1; }
nohup "$PY" -m lacuna >/dev/null 2>&1 &
melden "Fertig. Lacuna Agent startet jetzt und steht im Anwendungsmenü (macOS: im Ordner Programme des Benutzers) und auf dem Schreibtisch."
