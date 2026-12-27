# Architektur von Lacuna Agent

Stand: Version 0.6.1. Diese Seite ist für Menschen gedacht, die den Code lesen oder ändern wollen. Alle Pfade gelten ab dem Stammordner des Projekts.

## Welche Datei macht was

Alles liegt im Paket `lacuna/` und braucht nur die Python-Standardbibliothek.

| Datei | Aufgabe |
|---|---|
| `app.py` | Webserver (`127.0.0.1:8765`), Anmeldung, Fernzugriff und Start |
| `api/` | JSON-Schnittstelle nach Themen: `agents` (mit Prüfung der Einstellungen, `_clean_agent`), `chats`, `models`, `extras` (Websuche, Skills), `state`, `system` |
| `agent.py` | Agenten-Schleife: Modellaufruf, Werkzeugaufrufe, Freigaben, Kontextverwaltung |
| `tools.py` | Werkzeuge und die drei Rechteklassen (`classify`, `Ctx`, `DANGEROUS`, `PROTECTED`) |
| `netguard.py` | Schutz vor Datenabfluss über das Internet (`web_search`, `web_fetch`, `browser_open`) |
| `privmark.py` | Was einen Chat privat macht; dauerhaft gemerkte und freigegebene Stücke (`private.json`) |
| `sandbox.py`, `appcontainer.py` | Sandbox für Befehle: AppContainer (Windows) und bubblewrap (Linux) |
| `websearch.py` | Suchanbieter, Seitenabruf mit Schutz gegen lokale Adressen |
| `browser.py`, `browser_worker.py` | Browser-Werkzeug: Steuerung und getrennter Prozess mit Playwright |
| `store.py` | Konfiguration, verschlüsselte Schlüssel, Chats, Protokoll (`audit.log`); `write_json()` und `JsonFile` schreiben sicher |
| `llama.py`, `download.py`, `hw.py`, `recommend.py`, `optimize.py` | lokale Modelle: llama.cpp, Downloads, Hardware, Empfehlungen, Optimierung |
| `plat.py`, `window.py`, `shortcuts.py` | Unterschiede je Betriebssystem, Programmfenster, Verknüpfungen und Autostart |
| `skills.py`, `docs.py`, `i18n.py`, `updates.py` | Skills, Text aus Dokumenten, Sprachen, Update-Anzeige |
| `backups.py` | Sicherungen für „Rückgängig“: Stand vor dem Auftrag, begrenzt nach Größe und Alter |
| `grep.py` | Suche in Dateien; Muster mit Wiederholungen laufen in einem eigenen Prozess |
| `render.py` | Macht aus HTML und PDF ein Bild (Werkzeug `view_file`), Browser ohne Netz |
| `toast.py`, `focuswin.py` | Windows-Meldung unter eigenem Namen; ein Klick holt das Fenster nach vorn |
| `updater.py` | Aktualisierungsskript (auch `Aktualisieren.cmd`, `aktualisieren.sh`): Download, SHA256, sicheres Entpacken, Austausch mit Sicherung; gestartet auf Klick als eigener Prozess |
| `web/` | Oberfläche (`app.js` mit Router und Chat, `views.js` mit gemeinsamen Bausteinen, je Seite eine `view_*.js`, `browserview.js`, Übersetzungen in `web/lang/`) |
| `lang/` | englische Texte für die Python-Dateien |

Dazu `tests/` (Tests je Thema, Gemeinsames in `support.py`; `test_ui.py` und `test_browser.py` brauchen Playwright und werden sonst übersprungen), `tests/check_i18n.py` (Übersetzungsprüfung), `docs/` (Handbuch) und `tools/build_release.py` (Release-Paket).

## Der Weg einer Nachricht

1. Die Oberfläche schickt die Nachricht an `POST /api/chats/<id>/send` (`api/chats.py`). `agent.start()` legt einen `Run` an und startet einen Arbeitsfaden.
2. `agent._loop()` baut für jeden Schritt den Kontext (`prepare_messages`, bei Bedarf mit Zusammenfassung) und ruft das Modell mit Streaming auf (`stream_completion`). Das Modell ist ein lokaler llama.cpp-Server oder ein Online-Anbieter.
3. Antwortet das Modell mit Werkzeugaufrufen, geht jeder durch `agent._run_tool()`. Dort wird zuerst geprüft, ob das Werkzeug für diesen Agenten überhaupt angeboten wird (`allowed_names`).
4. `_run_tool()` ruft `tools.classify()`. Das Ergebnis ist `deny`, `ask` oder `auto`, bei `ask` mit einem Grund.
5. Bei `ask` wartet die Schleife auf die Freigabe des Nutzers (`agent.approve()`). „Immer erlauben“ gilt nur, wenn der Grund leer ist.
6. Bei `auto` oder nach Freigabe läuft `tools.execute()`. Das Ergebnis wird als Werkzeug-Nachricht in den Chat geschrieben (`_tool_message`), jeder Aufruf und jede Freigabe in `audit.log` (`store.audit`).
7. Die Schleife ruft das Modell erneut, bis es ohne Werkzeugaufruf antwortet, der Nutzer stoppt oder die Schrittzahl erreicht ist.

## Wo die Sicherheitsprüfungen sitzen

| Prüfung | Ort |
|---|---|
| Rechteklassen, Entscheidung `deny`/`ask`/`auto` | `tools.classify()`; Klasse 1 verbietet Schreiben, Befehle und Browser |
| Löschen und Überschreiben außerhalb der Ordner, Systempfade in Befehlen | `cmdcheck.check()`, aufgerufen von `tools.classify()` |
| Reichweite von „Immer erlauben“ | `tools.always_keys()`, `cmdcheck.kinds()` |
| Gefährliche Befehle und Upload-Muster | `tools.DANGEROUS`, geprüft in `tools.classify()` bei `run_command` |
| Sandbox für Befehle | `tools.t_run_command()` startet über `sandbox.start()`; geht sie nicht, läuft nichts. `outside=true` fragt immer nach (`tools.wants_outside()`). Datei-Werkzeuge: `Ctx.resolve()` |
| Systempfade und Startdateien beim Schreiben | `tools.PROTECTED`, `tools.AUTOSTART_FILES`, geprüft in `tools.classify()` |
| Arbeitsordner und gesperrter Datenordner | `Ctx.resolve()` in `tools.py`; der Datenordner (`store.APPDIR`) ist auch in Klasse 3 gesperrt. `tools._full_path()` weist Geräte- und Netzwerkpfade ab, bevor Windows sie anspricht |
| Steuerung im Agentenbrowser gesperrt | `browser.url_host()`, `browser_worker._own()` |
| Eintippen im Browser bei privaten Daten | `netguard.typing_reason()` |
| Zugangsschlüssel folgen keiner Weiterleitung auf einen anderen Rechner | `plat._NoLeak` (gilt für jedes `urlopen()`) |
| Sperre nach Fehlversuchen im Fernzugriff | `app._login()` |
| Formulare im Browser, heikle Schaltflächen | `tools._classify_browser()` |
| „Immer erlauben“ nur ohne Grund | `agent._run_tool()` (`if allowed and pend["always"] and not why`) |
| Chat mit privaten Daten (`tainted`) | `netguard.is_tainted()`; wird bei jedem Aufruf aus dem Verlauf abgeleitet (`netguard.private_data()`). Gespeichert wird in `privmark.py` nur, was sich dort nicht ablesen lässt |
| Websuche im Chat mit privaten Daten | `netguard.query_reason()` |
| Adressen für `web_fetch` und `browser_open` | `netguard.fetch_reason()`, `netguard.browser_reason()`, `netguard.url_problem()` |
| Entscheidung für alle Internet-Werkzeuge | `netguard.classify()`, aufgerufen von `tools.classify()` |
| Liste `net_allow`, Schalter `net_guard` | gespeichert in `store.py`, geprüft in `api/agents._clean_agent()`; Ausschalten braucht `net_guard_confirm` |
| Browser-Seite mit Anmeldung gilt als privat | `browser_worker._authed()`, `Ctx.private_read` in `browser.py`, Merker `private` an der Werkzeug-Nachricht |
| Schutz gegen lokale und private Adressen (SSRF) | `websearch.check_url()`, `websearch._check_ip()`, `websearch._safe_connect()` (jede Verbindung prüft ihre Zieladresse selbst, auch bei Weiterleitungen) |
| Sperrliste für Suchtreffer | `websearch.search()` |
| Regel für Suchanfragen im Systemprompt | `agent.web_rule()` |
| Zugriff von außen, Fernzugriff | `app.py` (Host- und Origin-Prüfung, Passwort, Sperre nach Fehlversuchen) |

Eine Anmerkung zu `tainted`: Es gibt kein gespeichertes Feld dieses Namens. Ob ein Chat private Daten enthält, folgt jedes Mal aus dem Verlauf. Das verhindert, dass ein Merker veraltet oder manipuliert wird.

## Wo man bei Änderungen anfängt

- Neues Werkzeug: Eintrag in `tools.SPECS`, Funktion in `tools.py`, Regel in `tools.classify()`, Übersetzung in `lang/`.
- Neuer deutscher Text: `tr("…")` (Python) oder `t('…')` (JavaScript) und der englische Eintrag in `lang/*.py` beziehungsweise `web/lang/*.js`. `tests/check_i18n.py` meldet Lücken.
- Jede Änderung an Sicherheitsprüfungen bekommt einen Test in `tests/test_security.py`.
- Neue Schnittstelle der Oberfläche: in der passenden Datei unter `api/` mit `@route(…)`. `app.py` enthält nur Server, Anmeldung, Fernzugriff und Start.
