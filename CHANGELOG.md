# Changelog

Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionen nach [Semantic Versioning](https://semver.org/lang/de/).

## [0.6.6] - 2027-01-01

### Geändert
- Empfehlungen in drei Tempo-Gruppen (Schnell, Flüssig, Mit Wartezeit), höchstens ein Modell pro Familie. Das Tempo richtet sich nach der Grafikkarte des Rechners, gemessene Werte haben Vorrang.
- Empfehlungsliste, Grafikkarte und Tailscale werden beim Programmstart gelesen. Die Seiten warten nicht mehr darauf und auch nicht auf den Modellserver.
- Eigene Chat-Blasen folgen der Akzentfarbe.

### Behoben
- Der Fenstertitel „Freigabe nötig“ blieb stehen, obwohl nichts mehr freizugeben war.

## [0.6.5] - 2027-01-01

### Geändert
- Die Warnung zur Rechteklasse 3 erscheint als Fenster, das bestätigt werden muss, auch beim Ausschalten der Sandbox.

## [0.6.4] - 2027-01-01

### Geändert
- Neues Logo im Programm, in der Taskleiste und in den Handbüchern.

## [0.6.3] - 2026-12-31

### Neu
- Notizbücher von Lacuna Notes lassen sich auf der Seite eines Agenten mit einem Klick freigeben. Der Agent weiß dann, wie Seiten, Aufgaben und Board aufgebaut sind.

### Behoben
- Ein freigegebener Pfad in Anführungszeichen („Als Pfad kopieren“ unter Windows) wirkte nicht und meldete nichts. Jetzt werden die Zeichen entfernt, und ein Pfad, den es nicht gibt, wird beim Speichern gemeldet.
- Der Agent erfährt, welche zusätzlichen Ordner für ihn freigegeben sind.

## [0.6.2] - 2026-12-30

### Geändert
- Klasse 3 wird in den Agenten-Einstellungen und beim Einschalten mit einer roten Warnung hervorgehoben.

### Behoben
- Windows: Das Programmfenster hat in der Taskleiste das scharfe Symbol, auch wenn Lacuna Agent schon läuft.
- Die Seiten „Agenten“ und „Modelle“ öffnen ohne Wartezeit: Die Grafikkarten werden schon beim Start abgefragt, danach erscheint sofort der letzte Stand.

### Sicherheit
- Klasse 3 ohne Sandbox fragt jetzt nach, bevor außerhalb des Arbeitsordners und der freigegebenen Ordner geschrieben wird: mit den Datei-Werkzeugen und mit üblichen Befehlen, auch bei neuen Dateien, `cp -r`, Downloads (`curl -o`, `Invoke-WebRequest -OutFile`, `wget`) und Entpacken (`Expand-Archive`, `unzip`, `tar`). Der Temp-Ordner des Systems ist ausgenommen. Wer einen weiteren Ordner ausnehmen will, trägt den Ordner unter „Weitere freigegebene Ordner“ ein. Ein Programm oder Skript kann die Prüfung weiterhin umgehen, dagegen hilft die Sandbox.

## [0.6.1] - 2026-12-26

### Geändert
- „Immer erlauben“ gilt bei Befehlen für die Befehlsart, die auf dem Knopf steht (zum Beispiel `git status`, auch mit anderen Angaben), nicht mehr für alle Befehle im Chat. Eine Befehlskette läuft frei, wenn jeder Teil erlaubt ist. Pfade außerhalb des Arbeitsordners und Programmtext in der Zeile gelten nur wortgleich, Internetzugriffe fragen in Chats mit privaten Daten weiter jedes Mal. Frühere Freigaben für alle Befehle gelten nicht mehr.
- „Optimierung abbrechen“ wirkt sofort: Die laufende Messung wird beendet, statt ihr Ende abzuwarten, und der Knopf zeigt den Abbruch an.

### Sicherheit
- Befehle, die außerhalb des Arbeitsordners löschen, verschieben, umbenennen oder vorhandene Dateien ändern (auch mit `robocopy`) oder deren Ziel unklar ist, fragen nach, auch in Klasse 3. Innerhalb des Arbeitsordners bleibt der Agent frei. Erkannt werden übliche Befehle; ein Programm oder Skript kann die Prüfung umgehen, dagegen hilft die Sandbox.
- Schreibt ein Befehl auf Systempfade, Startdateien wie `.bashrc`, in den Autostart oder in `.git`, fragt er nach. Bisher galt das nur für die Datei-Werkzeuge.

## [0.6.0] - 2026-12-25

Erste Version unter dem Namen Lacuna Agent. Von Haus aus privat.

### Hinzugefügt
- Sandbox für Befehle und Datei-Werkzeuge, je Agent wählbar und standardmäßig aus. Befehle haben ohne Freigabe kein Internet (Windows: AppContainer; Linux: bubblewrap, für Internet zusätzlich pasta; macOS: noch nicht).
- Ein Knopf im Chat fasst Sandbox und Schloss zusammen.

### Geändert
- Neuer Name, neues Zeichen. Vorhandene Daten werden weiter benutzt.
- Das Programm öffnet sich immer im eigenen Fenster; einen normalen Reiter gibt es mit `--tab`.
- Alle Grafikkarten (NVIDIA, AMD, Intel, auch mehrere) und die schnellen Kerne werden erkannt. „Optimieren“ läuft auf jedem Gerät und prüft zusätzlich Kernbindung, Threads zum Einlesen, Stapelgröße und die Wahl der Karte.
- Deutlich schnellerer Start: Die Oberfläche wartet nicht mehr auf die Hardware-Erkennung.
- Überlastete oder kurz gestörte Online-Anbieter (HTTP 429, 5xx) werden automatisch erneut gefragt.
- Bricht die Verbindung zur Oberfläche ab, läuft die Antwort weiter und die Oberfläche verbindet sich neu. Eine nicht gesendete Nachricht bleibt im Eingabefeld.
- Dateien behalten beim Bearbeiten ihren Zeichensatz (UTF-8 mit und ohne Kennung, UTF-16, Windows-1252).
- Downloads prüfen die SHA256-Prüfsumme schon beim Laden.
- Linux: API-Schlüssel liegen im Schlüsselbund des Desktops, wenn `secret-tool` vorhanden ist.

### Behoben
- AMD-Grafikkarten blieben beim Start eines Modells ungenutzt.
- Modelle konnten teilweise auf die Grafikeinheit des Prozessors gelegt werden und liefen dadurch langsam.
- Linux: Flatpak- und Snap-Browser als Standardbrowser, Firefox mit den Fensterknöpfen des Systems, Rückmeldung beim Installieren per Doppelklick.
- Die automatische Optimierung überschrieb eigene Werte wie Temperatur und Zusatzparameter.
- Einstellungen und Chats werden so geschrieben, dass ein Absturz keine halben Dateien hinterlässt.
- Ein ungünstiges Suchmuster konnte das ganze Programm anhalten.
- Tailscale kommt beim Autostart nach, wenn es später bereit ist als Lacuna Agent.
- Endete ein Befehl in der Sandbox, liefen seine Hintergrundprozesse unter Windows weiter. Beim Löschen eines Agenten blieben Sandbox-Rechte an den Ordnern stehen.

### Sicherheit
Vor der Veröffentlichung wurde der gesamte Code auf Sicherheit geprüft und an vielen Stellen gehärtet. Wer noch LokalAgent benutzt, sollte umsteigen.
- Dateizugriff: strengere Prüfung von Pfaden, Netzwerkordner nur nach Freigabe, Git-Verwaltungsordner fragen nach.
- Browser der Agenten: Die Steuerung von Lacuna Agent ist gesperrt, wichtige Schaltflächen fragen in jedem Fall nach. In Chats mit privaten Daten fragt auch das Eintippen auf nicht freigegebenen Seiten nach.
- Freigaben zeigen den vollständigen Inhalt. Ist ein Text zu lang für die Anzeige, steht das da.
- Skills speichern fragt immer nach, auch in Rechteklasse 3.
- Fernzugriff: strengere Sperre nach Fehlversuchen.
- API-Schlüssel folgen keiner Weiterleitung auf einen anderen Rechner.
- Heruntergeladene Dateien tragen unter Windows die Kennung „aus dem Internet“; weitere ausführbare Dateiarten sind gesperrt.
- Kodiert übergebene Befehle fragen immer nach.
- Eine beschädigte Modelldatei legt die Seite „Modelle“ nicht mehr lahm.
