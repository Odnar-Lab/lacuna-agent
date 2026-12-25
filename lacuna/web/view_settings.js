'use strict';
/* Lacuna Agent: Seite „Einstellungen“ */

/* ================= Einstellungen ================= */
function qrFor(url) {
  try { return h('div', { class: 'qr' }, QR.svg(url, 200)); }
  catch (e) { return h('div', { class: 'errbox' }, t('QR-Code nicht möglich: {0}', e.message)); }
}
VIEWS.settings = async (main) => {
  const page = h('div', { class: 'page', style: 'display:none' }); main.append(page);      // bleibt unsichtbar, bis die Karten gruppiert sind (sonst erscheint kurz „Fernzugriff“ vor den zugeklappten Gruppen)
  page.append(...pageHead(t('Einstellungen'), t('Fernzugriff, Autostart, Protokoll und Datenschutz.')));
  const R = await api('GET', '/api/remote'), local = S.local;
  const auto = await api('GET', '/api/autostart');
  const urlIn = h('input', { type: 'text', readonly: true, value: R.url || '' });
  page.append(h('div', { class: 'card', 'data-card': 'fern' }, h('div', { class: 'row sp' }, h('h2', {}, t('Fernzugriff über Tailscale')),
    h('span', { class: 'pill ' + (R.listening ? 'ready' : '') }, R.listening ? t('aktiv') : t('aus'))),
    h('p', { class: 'muted small' }, t('So erreichst du deinen Agenten vom Handy aus, ohne Cloud-Dienst: Installiere Tailscale auf PC und Handy, melde beide im selben Konto an und schalte den Zugriff hier ein. Der Server lauscht dann nur auf der Tailscale-Adresse und verlangt einen Zugangsschlüssel.')),
    h('p', { class: 'small' }, R.tailscale.installed ? t('Tailscale gefunden. Adresse: {0}', (R.tailscale.ip || t('nicht angemeldet')) + (R.tailscale.dns ? ' (' + R.tailscale.dns + ')' : '')) : t('⚠ Tailscale wurde nicht gefunden (tailscale.com/download).')),
    (R.error && !(R.tailscale.installed && !R.tailscale.ip && !R.tailscale.dns)) ? h('div', { class: 'errbox' }, R.error) : null,
    (R.tailscale.installed && !R.tailscale.ip && !R.tailscale.dns) ? h('div', { class: 'hint' }, t('Tailscale läuft nicht oder ist nicht angemeldet. Solange keine Tailscale-Adresse da ist, bleiben QR-Code, Adresse und Passwortfeld ausgeblendet. Öffne Tailscale und verbinde dich (Symbol im Infobereich der Taskleiste), dann erscheinen sie hier von selbst.')) : null,
    check(t('Fernzugriff einschalten'), R.enabled, (e) => local && act(async () => { await api('PUT', '/api/remote', { enabled: e.target.checked }); await render(); })),
    check(t('Rechteklasse 3 aus der Ferne wie Klasse 2 behandeln (empfohlen: Änderungen brauchen deine Freigabe)'), R.downgrade_class3, (e) => local && act(() => api('PUT', '/api/remote', { downgrade_class3: e.target.checked }))),
    R.url ? h('div', { class: 'qrbox' }, qrFor(R.url),
      h('div', {}, h('b', {}, t('Mit dem Handy scannen')),
        h('p', { class: 'muted small', style: 'margin:4px 0 0' }, t('Kamera-App öffnen und auf den Code halten (Tailscale muss auf dem Handy verbunden sein). Der Code enthält den Zugangsschlüssel, also nicht fotografieren oder weitergeben.')))) : null,
    R.url ? h('div', { style: 'margin-top:10px' }, field(t('Eigenes Passwort festlegen (statt des zufälligen Schlüssels, mindestens 8 Zeichen, ohne Leerzeichen)'),
      h('div', { class: 'row', style: 'flex-wrap:nowrap' }, h('input', { type: 'password', id: 'r-pw', autocomplete: 'new-password', placeholder: t('Neues Passwort') }),
        h('button', { class: 'btn', onclick: () => act(async () => { await api('PUT', '/api/remote', { password: $('r-pw').value }); toast(t('Passwort gespeichert. Bisherige Geräte müssen sich neu anmelden.')); await render(); }) }, t('Speichern')))),
      h('p', { class: 'muted small', style: 'margin:4px 0 0' }, t('Am Handy erscheint dann eine Anmeldemaske. Das Passwort steht wie der Schlüssel in der Konfigurationsdatei dieses Rechners. Nach 5 falschen Eingaben ist die Adresse 5 Minuten gesperrt.'))) : null,
    R.url ? h('div', { style: 'margin-top:10px' }, field(t('Oder als Adresse (enthält den Zugangsschlüssel, nicht weitergeben)'), h('div', { class: 'row', style: 'flex-wrap:nowrap' }, urlIn,
      h('button', { class: 'btn', onclick: () => { navigator.clipboard.writeText(R.url); toast(t('Kopiert')); } }, t('Kopieren')),
      h('button', { class: 'btn', onclick: async () => { if (local && await ask(t('Neuen Schlüssel erzeugen? Bisherige Geräte müssen sich neu anmelden.'), t('Neu erzeugen'), false)) act(async () => { await api('PUT', '/api/remote', { new_token: true }); await render(); }); } }, t('Neu erzeugen'))))) : null,
    !local ? h('p', { class: 'muted small' }, t('Diese Einstellungen lassen sich nur am Rechner selbst ändern.')) : null));
  const lm = await api('GET', '/api/local/models').catch(() => ({ models: [] }));
  const preSel = h('select', { id: 'c-pre', style: 'width:auto;max-width:420px', disabled: !local, onchange: (ev) => act(async () => {
    await api('PUT', '/api/local/settings', { preload_model: ev.target.value }); S.config.llama.preload_model = ev.target.value; toast(t('Gespeichert')); }) },
    h('option', { value: '' }, t('Nein, erst wenn ein Agent es braucht')), lm.models.map((m) => h('option', { value: m.id }, m.name || m.id)));
  preSel.value = (S.config.llama && S.config.llama.preload_model) || '';
  page.append(h('div', { class: 'card', 'data-card': 'autostart' }, h('h2', {}, t('Autostart')),
    h('p', { class: 'muted small' }, t('Lacuna Agent startet dann beim Anmelden am Rechner im Hintergrund, damit der Fernzugriff immer bereit ist.')),
    check(t('Beim Anmelden starten'), auto.enabled, (e) => act(async () => { await api('POST', '/api/autostart', { enabled: e.target.checked }); toast(t('Gespeichert')); })),
    h('div', { style: 'margin-top:14px' }, field(t('Modell laden, sobald Lacuna Agent startet'), preSel,
      t('Das Modell wird geladen und aufgewärmt, sobald Lacuna Agent startet, bei eingeschaltetem Autostart also gleich nach der Anmeldung. Der erste Auftrag muss dann nicht warten. Nach der Leerlaufzeit gibt der Server es wieder frei (Modelle → Pfade und Server-Einstellungen, 0 = nie).')))));
  const sc = await api('GET', '/api/shortcuts').catch(() => ({}));
  const scBox = (key, label) => h('label', { class: 'chk' }, h('input', { type: 'checkbox', checked: !!sc[key], disabled: !local,
    onchange: (e) => act(async () => { await api('POST', '/api/shortcuts', e.target.checked ? { [key]: true } : { ['remove_' + key]: true }); toast(e.target.checked ? t('Verknüpfung angelegt') : t('Verknüpfung entfernt')); }) }), label);
  page.append(h('div', { class: 'card', 'data-card': 'programm' }, h('h2', {}, t('Als Programm nutzen')),
    h('p', { class: 'muted small' }, t('Mit einer Verknüpfung startet Lacuna Agent in einem eigenen Fenster ohne Adressleiste und mit eigenem Symbol. Wird das Fenster geschlossen, endet das Programm samt Modell (außer der Fernzugriff ist eingeschaltet).')),
    scBox('start_menu', { windows: t('Im Startmenü'), macos: t('In „Programme“ des Benutzers'), linux: t('Im Anwendungsmenü') }[S.hw.os] || t('Im Startmenü')),
    scBox('desktop', S.hw.os === 'windows' ? t('Auf dem Desktop') : t('Auf dem Schreibtisch')),
    h('p', { class: 'muted small' }, {
      windows: t('An die Taskleiste heften: Lacuna Agent über die Verknüpfung starten, dann in der Taskleiste mit der rechten Maustaste auf das Symbol klicken und „An Taskleiste anheften“ wählen. Im Startmenü geht es über „Verknüpfung → An Start anheften“.'),
      macos: t('Ins Dock legen: Lacuna Agent über das App-Symbol starten, dann im Dock mit der rechten Maustaste auf das Symbol klicken und „Optionen → Im Dock behalten“ wählen. Beim ersten Start fragt macOS eventuell nach einer Bestätigung (Rechtsklick → Öffnen).'),
      linux: t('Je nach Desktop lässt sich der Eintrag aus dem Anwendungsmenü per Rechtsklick an die Leiste oder zu den Favoriten hinzufügen. Auf dem Schreibtisch braucht die Datei eventuell per Rechtsklick „Start erlauben“.') }[S.hw.os])));
  const theme = h('select', { value: localStorage.getItem('theme') || '' }, [['', t('Wie das System')], ['light', t('Hell')], ['dark', t('Dunkel')]].map(([k, lab]) => h('option', { value: k }, lab)));
  theme.addEventListener('change', () => { if (theme.value) localStorage.setItem('theme', theme.value); else localStorage.removeItem('theme'); applyTheme(); });
  const langSel = h('select', { value: (S.config && S.config.language) || 'auto' }, [['auto', t('Automatisch (Sprache des Systems)')], ['de', 'Deutsch'], ['en', 'English']].map(([k, lab]) => h('option', { value: k }, lab)));
  langSel.addEventListener('change', () => act(async () => { await api('PUT', '/api/language', { language: langSel.value }); location.reload(); }));
  const SW = ['#00b96b', '#2f7de1', '#e8590c', '#e03131', '#c9971c'];      // Grün (Standard), Blau, Orange, Rot, Gold
  const pick = (c) => { if (c) localStorage.setItem('accent', c); else localStorage.removeItem('accent'); applyAccent(); render(); };
  const cur = localStorage.getItem('accent') || '';
  const accentRow = h('div', { class: 'row', style: 'gap:8px;align-items:center' },
    SW.map((c) => h('button', { type: 'button', class: 'swatch' + ((cur || SW[0]).toLowerCase() === c ? ' on' : ''), style: 'background:' + c, title: c === SW[0] ? t('Standard (Grün)') : c, onclick: () => pick(c === SW[0] ? '' : c) })),
    h('input', { type: 'color', class: 'swatchpick', value: cur || SW[0], title: t('Eigene Farbe wählen'), onchange: (e) => pick(e.target.value) }));
  page.append(h('div', { class: 'card', 'data-card': 'darstellung' }, h('h2', {}, t('Darstellung')), field(t('Farbschema'), theme), field(t('Akzentfarbe'), accentRow), field(t('Sprache') + ' / Language', langSel)));
  page.append(h('div', { class: 'card', 'data-card': 'notify' }, h('h2', {}, t('Benachrichtigungen')),
    h('p', { class: 'muted small' }, t('Eine Meldung des Betriebssystems, wenn ein Agent fertig ist oder eine Freigabe braucht und du gerade in einem anderen Programm arbeitest. Sie zeigt nur den Chatnamen, keine Inhalte. Der Chat muss dafür in Lacuna Agent geöffnet bleiben.')),
    check(t('Benachrichtigen'), NOTIFY.on, (ev) => act(async () => {
      const box = ev.target;
      if (!box.checked) {
        localStorage.removeItem('notify'); localStorage.removeItem('notifyNative');
        await api('POST', '/api/notify', { off: true }).catch(() => { /* Fernzugriff: nichts zu entfernen */ });
        return;
      }
      const native = await api('POST', '/api/notify', {}).then((r) => r.native, () => false);
      if (native) { localStorage.setItem('notify', '1'); localStorage.setItem('notifyNative', '1'); toast(t('Gespeichert')); return; }
      const perm = 'Notification' in window ? await Notification.requestPermission() : 'denied';
      if (perm !== 'granted') { box.checked = false; toast(t('Benachrichtigungen sind für dieses Fenster blockiert oder nicht verfügbar.'), true); return; }
      localStorage.setItem('notify', '1');
      toast(t('Gespeichert'));
    }))));
  page.append(h('div', { class: 'card', 'data-card': 'handbuch' }, h('h2', {}, t('Handbuch')),
    h('p', { class: 'muted small' }, t('Anleitung und Dokumentation mit Bildern: Einrichtung, alle Funktionen und alle Sicherheitsfunktionen. Das Handbuch gibt es auf Deutsch und Englisch, es folgt der gewählten Sprache.')),
    h('div', { class: 'row' }, h('a', { class: 'btn primary', href: '/handbuch/', target: '_blank', rel: 'noopener' }, t('Handbuch öffnen')), ' ',
      h('a', { class: 'btn', href: '/handbuch/' + (S.lang === 'en' ? 'LacunaAgent-Manual.pdf' : 'LacunaAgent-Handbuch.pdf'), download: S.lang === 'en' ? 'LacunaAgent-Manual.pdf' : 'LacunaAgent-Handbuch.pdf' }, t('Als PDF herunterladen')))));
  const log = h('pre', { class: 'log', style: 'display:none' });
  page.append(h('div', { class: 'card', 'data-card': 'protokoll' }, h('h2', {}, t('Protokoll')),
    h('p', { class: 'muted small' }, t('Jeder Werkzeugaufruf und jede Freigabe wird in audit.log festgehalten, ebenso Zugriffe aus der Ferne.')),
    h('button', { class: 'btn', onclick: (ev) => { const b = ev.currentTarget;
      if (log.style.display !== 'none') { log.style.display = 'none'; b.textContent = t('Letzte Einträge zeigen'); return; }
      act(async () => { const r = await api('GET', '/api/audit?n=120'); log.textContent = r.lines.join('\n') || t('(leer)'); log.style.display = ''; b.textContent = t('Einträge ausblenden'); }); } }, t('Letzte Einträge zeigen')), log));
  page.append(h('div', { class: 'card', 'data-card': 'daten' }, h('h2', {}, t('Datenschutz')),
    h('ul', { class: 'small' },
      h('li', {}, t('Nichts verlässt den Rechner, außer an Anbieter, Suchdienste und Downloads, die du selbst einrichtest oder anklickst.')),
      h('li', {}, t('Keine Statistik, keine Fehlerberichte, keine Cloud-Konten.')),
      h('li', {}, t('Die Update-Prüfung ist ausgeschaltet, bis du sie einschaltest. Sie fragt nur api.github.com und sendet keine Daten von dir.')),
      h('li', {}, S.hw.os === 'windows' ? t('API-Schlüssel sind mit deinem Windows-Konto verschlüsselt.') : t('API-Schlüssel liegen unter Linux im Schlüsselbund, wenn secret-tool vorhanden ist. Sonst liegen sie in der Konfigurationsdatei, die nur dein Benutzer lesen kann (Rechte 600).')),
      h('li', {}, t('Die Oberfläche lauscht nur auf 127.0.0.1, außer du schaltest den Fernzugriff ein.')))));
  let U = await api('GET', '/api/update').catch(() => null);
  let updCard = null;
  /* Nur diese Karte wird ausgetauscht (nicht die ganze Seite), damit aufgeklappte Gruppen und die Bildlaufposition bleiben. */
  const setUpd = (nu) => {
    S.update = U = nu;
    const n = updCard && updCard.isConnected ? buildUpd() : null;
    if (n) {
      const det = updCard.closest('details');
      updCard.replaceWith(n); updCard = n;
      const sm = det && det.querySelector(':scope > summary .asum');
      if (sm) sm.textContent = (U.available && !U.ignored) ? t('Update verfügbar: Version {0}', U.latest) : t('Handbuch und Version {0}', S.version);
    }
    renderRail('settings');
  };
  const buildUpd = () => {
    const shown = U.available && !U.ignored;
    const runBox = h('div', { class: 'hint', style: 'display:none;white-space:pre-wrap' });
    const manual = h('div', { style: 'display:none;margin-top:8px' },
      h('p', { class: 'muted small' }, t('So aktualisierst du: Lacuna Agent beenden, die neue Zip-Datei von der Release-Seite entpacken und den alten Programmordner ersetzen. Bei einer Installation mit Git genügt „git pull“. Deine Daten liegen im Benutzerordner und bleiben erhalten.')),
      h('a', { class: 'btn', href: U.url, target: '_blank', rel: 'noopener noreferrer' }, t('Release-Seite öffnen')));
    /* Automatisch: startet das Skript lacuna/updater.py und zeigt dessen Fortschritt. */
    const runUpd = async () => {
      if (!await ask(t('Lacuna Agent lädt Version {0} von github.com/Odnar-Lab/lacuna-agent, prüft die Prüfsumme (SHA256), sichert die alten Programmdateien und tauscht sie aus. Chats, Agenten und Einstellungen bleiben unberührt. Danach musst du Lacuna Agent neu starten.', U.latest), t('Aktualisieren'), false)) return;
      runBox.style.display = ''; runBox.textContent = t('Starte die Aktualisierung …');
      let r = await api('POST', '/api/update/run', { force: !!(U.busy && U.busy.length) });
      while (r.state === 'starting' || r.state === 'running') {
        await new Promise((ok) => setTimeout(ok, 1500));
        if (!runBox.isConnected) return;
        r = await api('GET', '/api/update/run'); runBox.textContent = r.message || '';
      }
      runBox.textContent = r.message || '';
      toast(r.state === 'done' ? t('Aktualisiert. Bitte Lacuna Agent neu starten.') : t('Die Aktualisierung ist nicht gelungen'), r.state !== 'done');
    };
    return h('div', { class: 'card', 'data-card': 'updates' }, h('div', { class: 'row sp' }, h('h2', {}, t('Nach Updates suchen')),
      h('span', { class: 'pill ' + (shown ? 'ready' : '') }, shown ? t('Update verfügbar') : (U.enabled ? t('automatisch') : t('von Hand')))),
      h('p', { class: 'muted small' }, t('Lacuna Agent kann bei GitHub nachsehen, ob es eine neuere Version gibt. Dabei geht nur eine Anfrage an api.github.com hinaus, ohne Kennung und ohne Daten von dir. Ohne deine Zustimmung wird nichts heruntergeladen oder installiert.')),
      check(t('Beim Start einmal täglich prüfen'), U.enabled, (e) => local && act(async () => { setUpd(await api('PUT', '/api/update', { check: e.target.checked })); toast(t('Gespeichert')); })),
      h('div', { class: 'row', style: 'margin-top:8px' },
        h('button', { class: 'btn', disabled: !local, onclick: () => act(async () => { const r = await api('POST', '/api/update/check', {}); setUpd(r);
          toast(r.error ? t('Die Prüfung ist nicht gelungen (kein Netz?)') : r.available ? t('Version {0} ist verfügbar', r.latest) : t('Du hast die neueste Version')); }) }, t('Jetzt prüfen')),
        h('span', { class: 'muted small' }, U.last_check ? t('Zuletzt geprüft: {0}', new Date(U.last_check * 1000).toLocaleString()) : t('Noch nicht geprüft'))),
      U.error ? h('div', { class: 'hint' }, t('Die letzte Prüfung ist nicht gelungen (kein Netz?)')) : null,
      U.available ? h('div', { style: 'margin-top:12px' },
        h('p', {}, h('b', {}, t('Version {0} ist verfügbar (du hast {1})', U.latest, U.current))),
        U.notes ? h('div', { class: 'updnotes' }, U.notes) : null,
        (U.busy && U.busy.length) ? h('div', { class: 'hint' }, t('Achtung, es laufen gerade: {0}. Ein Neustart bricht sie ab.', U.busy.join(', '))) : null,
        h('p', { class: 'muted small' }, t('Wähle, wie es weitergehen soll. Chats, Agenten und Einstellungen bleiben in jedem Fall erhalten.')),
        h('div', { class: 'row' },
          h('button', { class: 'btn primary', disabled: !local || U.git, onclick: () => act(runUpd) }, t('Automatisch aktualisieren')),
          h('button', { class: 'btn', onclick: () => { manual.style.display = manual.style.display === 'none' ? '' : 'none'; } }, t('Von Hand aktualisieren')),
          local ? h('button', { class: 'btn', onclick: () => act(async () => { setUpd(await api('PUT', '/api/update', { ignore: U.ignored ? '' : U.latest })); }) }, U.ignored ? t('Doch anzeigen') : t('Nicht aktualisieren (Version ignorieren)')) : null),
        U.git ? h('div', { class: 'hint' }, t('Dies ist eine Git-Installation. Aktualisiere dort mit „git pull“.')) : null,
        runBox, manual) : null);
  };
  if (U) { updCard = buildUpd(); page.append(updCard); }
  page.append(h('div', { class: 'card', 'data-card': 'version' }, h('div', { class: 'row sp' }, h('div', {}, h('b', {}, 'Lacuna Agent ' + S.version), h('div', { class: 'muted small' }, t('Open Source. Alle Daten bleiben lokal auf diesem Rechner. Der Ordner steht im Handbuch im Kapitel „Wo liegen die Daten?“.'))),
    local ? h('button', { class: 'btn danger', onclick: async () => { if (await ask(t('Lacuna Agent beenden? Das lokale Modell wird gestoppt.'), t('Beenden'))) api('POST', '/api/quit', {}).then(() => document.body.replaceChildren(h('p', { class: 'pad' }, t('Lacuna Agent wurde beendet. Dieses Fenster kann geschlossen werden.')))); } }, t('Beenden')) : null)));
  // Gruppen zum Auf- und Zuklappen. Die Karten werden über data-card gefunden, nicht über ihre Anzahl: Eine neue Karte
  // ohne Gruppe bleibt einfach sichtbar, statt die ganze Gruppierung abzuschalten.
  const groups = [['set1', 'settings', t('Allgemein'), t('Aussehen, Sprache und Start des Programms.'), t('Farbschema, Sprache, Programm, Autostart'), ['darstellung', 'notify', 'programm', 'autostart']],
    ['set2', 'phone', t('Fernzugriff'), t('Lacuna Agent vom Handy aus nutzen, über Tailscale und ohne Cloud.'), R.listening ? t('aktiv') : t('aus'), ['fern']],
    ['set3', 'lock', t('Sicherheit und Daten'), t('Protokoll aller Aktionen und Hinweise zum Datenschutz.'), t('Protokoll, Datenschutz'), ['protokoll', 'daten']],
    ['set4', 'help', t('Hilfe'), t('Handbuch, Updates, Version und Beenden.'), (U && U.available && !U.ignored) ? t('Update verfügbar: Version {0}', U.latest) : t('Handbuch und Version {0}', S.version), ['updates', 'handbuch', 'version']]];
  const card = (name) => page.querySelector(':scope > .card[data-card="' + name + '"]');
  groups.map(([key, ic, title, desc, sum, names]) => [key, ic, title, desc, sum, names.map(card).filter(Boolean)])
    .forEach((g) => page.append(asec(...g)));
  page.style.display = '';
};
