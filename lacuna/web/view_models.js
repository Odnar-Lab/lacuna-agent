'use strict';
/* Lacuna Agent: Seite „Modelle“ (lokal, online, Optimierung) */

/* ================= Modelle ================= */
VIEWS.models = async (main, tab) => {
  const page = h('div', { class: 'page' }); main.append(page);
  page.append(...pageHead(t('Modelle'), t('Lokale Modelle über llama.cpp und Online-Anbieter an einem Ort.')),
    h('div', { class: 'tabs' }, [['', t('Lokal')], ['online', t('Online')]].map(([k, lab]) => h('a', { class: (tab || '') === k ? 'on' : '', onclick: () => { location.hash = '#/models' + (k ? '/' + k : ''); } }, lab))));
  if (tab === 'online') return onlineTab(page);
  return localTab(page);
};

const kfmt = (n) => (n >= 1024 ? Math.round(n / 1024) + 'k' : String(n));

/* Eignung des Geräts für brauchbare Agenten-Modelle (Richtwerte, keine Messung) */
function hwRating(hw) {
  const G = 2 ** 30, ram = hw.ram.total / G, vram = hw.gpu ? hw.gpu.total / G : 0, apple = !!hw.apple;
  let key;
  if (ram < 14) key = 'weak';
  else if (apple) key = ram >= 56 ? 'top' : ram >= 28 ? 'good' : 'basic';
  else if (ram >= 28 && vram >= 7) key = (vram >= 15 || ram >= 56) ? 'top' : 'good';
  else if (ram >= 28) key = 'ok';
  else key = 'basic';
  const T = {
    weak: [t('Sehr schwache Hardware'), 'bad', t('Mit weniger als 16 GB Arbeitsspeicher laufen nur sehr kleine Modelle (bis etwa 4 Milliarden Parameter). Sie antworten schwach und machen bei Agentenaufgaben viele Fehler. Für sinnvolle Arbeit mit einem Agenten reicht das Gerät nicht. Nutze besser einen Online-Anbieter oder rüste auf.')],
    basic: [t('Einfache Hardware'), 'warn', t('Es laufen kleine Modelle (bis etwa 8 Milliarden Parameter) mit etwa 5 bis 10 Token/s. Für einfache Aufgaben reicht das, bei schwierigeren Abläufen sind die Ergebnisse oft unzuverlässig. Plane Aufträge zum Laufenlassen über Nacht ein.')],
    ok: [t('Brauchbar, aber langsam'), 'warn', t('Viel Arbeitsspeicher, aber keine passende Grafikkarte. Sparsame Modelle mit vielen Experten (30 Milliarden Parameter, davon wenige aktiv) laufen auf dem Prozessor meist mit 5 bis 12 Token/s. Die Qualität ist gut, das Tempo eher für Aufträge im Hintergrund.')],
    good: [t('Gut geeignet'), 'ok', t('Modelle der Klasse „30 Milliarden Parameter mit wenigen aktiven Experten“ laufen mit 15 bis 30 Token/s und liefern für Agentenaufgaben brauchbare Qualität.')],
    top: [t('Sehr gut geeignet'), 'ok', t('Auch große Modelle laufen flüssig. Du kannst Qualität vor Tempo wählen und trotzdem im Dialog arbeiten.')],
  }[key];
  return { key, label: T[0], cls: T[1], text: T[2], alert: key === 'weak' || key === 'basic' };
}
async function localTab(page) {
  optPrev = null; for (const k of Object.keys(OPT_UI)) delete OPT_UI[k];
  const data = await api('GET', '/api/local/models');
  S.hw = await api('GET', '/api/hw');
  S.devices = data.devices || [];
  const { gpu, ram, cpu, power, apple } = S.hw;
  const OS = S.hw.os;
  const rating = hwRating(S.hw);
  const devSum = (gpu ? gpu.name : apple ? apple : t('Keine Grafikkarte erkannt')) + ' · ' + t('{0} Arbeitsspeicher', gb(ram.total)) + ' · ' + t('{0} frei für Modelle', gb(Math.max(0, data.disk.models)));
  const devCard = h('details', { class: 'card', open: OPEN_PANELS.dev ?? rating.alert }, h('summary', { class: 'sum' }, h('b', { style: 'font-size:16px' }, t('Dieses Gerät')), h('span', { class: 'badge ' + (rating.cls === 'ok' ? 'good' : rating.cls === 'bad' ? 'bad' : 'warn'), style: 'margin-left:10px' }, rating.label), h('span', { class: 'muted small', style: 'margin-left:10px' }, devSum)),
    h('div', { class: 'hwbox ' + rating.cls }, h('b', {}, t('Eignung für Agenten: {0}', rating.label)), h('div', {}, rating.text),
      h('div', { class: 'small muted', style: 'margin-top:6px' }, t('Richtwert für 15 bis 20 Token/s mit einem brauchbaren Modell: mindestens 32 GB Arbeitsspeicher und eine Grafikkarte mit 8 GB Videospeicher oder ein Mac mit Apple-Chip und 32 GB. Das sind Schätzwerte, genaue Zahlen liefert „Automatisch optimieren“ am Modell.'))),
    h('details', { class: 'hwtempo' }, h('summary', {}, t('Was bedeutet das Tempo? Qualität geht vor')),
      h('div', { class: 'small' },
        h('ul', {},
          h('li', {}, h('b', {}, t('Ab 15 Token/s:')), ' ', t('flüssig wie Lesetempo, gut für den Dialog.')),
          h('li', {}, h('b', {}, t('8 bis 15 Token/s:')), ' ', t('gut nutzbar, bei langen Antworten wartest du etwas.')),
          h('li', {}, h('b', {}, t('Unter 8 Token/s:')), ' ', t('für Aufträge im Hintergrund. Starte sie und mach etwas anderes.')),
          h('li', {}, h('b', {}, t('Unter 3 Token/s:')), ' ', t('nur sinnvoll für Nachtläufe.'))),
        h('p', {}, t('Ein größeres, langsameres Modell macht bei Agentenaufgaben deutlich weniger Fehler als ein kleines schnelles. Es lohnt sich, auf Qualität zu setzen und dafür zu warten.')),
        h('p', {}, t('Aufgaben mit vielen Schritten wie Belege auslesen, Dateien vergleichen oder recherchieren eignen sich gut für die Nacht. Schon bei 5 Token/s schafft ein Agent in 8 Stunden rund 140 000 Token, das sind einige hundert Arbeitsschritte. Lass den Rechner dafür am Netzteil und stelle den Ruhezustand ab.')))),
    h('div', { class: 'grid2', style: 'margin-top:12px' },
      h('div', {}, h('b', {}, t('Grafikkarte')),
        gpu ? (gpu.cards || [gpu]).map((c) => h('div', {}, c.name, h('span', { class: 'muted small' }, ' · ' + gb(c.total)))) : h('div', {}, apple ? t('{0} (GPU mit Metal)', apple) : t('Keine Grafikkarte erkannt')),
        gpu ? null
          : apple ? h('div', { class: 'muted small' }, t('Teilt sich den Arbeitsspeicher mit dem Prozessor. Die Voreinstellung nutzt die GPU voll.'))
          : h('div', { class: 'muted small' }, t('Betrieb nur mit dem Prozessor'))),
      h('div', {}, h('b', {}, t('Arbeitsspeicher')), h('div', {}, t('{0} frei von {1}', gb(ram.free), gb(ram.total)))),
      h('div', {}, h('b', {}, t('Prozessor')), h('div', {}, cpu.name), h('div', { class: 'muted small' }, cpu.physical > cpu.perf ? t('{0} schnelle und {1} weitere Kerne, {2} Threads', cpu.perf, cpu.physical - cpu.perf, cpu.logical) : t('{0} Kerne, {1} Threads', cpu.physical, cpu.logical))),
      h('div', {}, h('b', {}, t('Strom')), h('div', {}, power.ac === false ? t('⚠ Akkubetrieb') : power.battery == null ? t('✓ Stromnetz (kein Akku)') : t('✓ Netzteil')),
        power.battery == null ? null : h('div', { class: 'muted small' }, t('Messungen nur am Original-Netzteil, nicht am USB-C-Dock'))),
      h('div', {}, h('b', {}, t('Speicherplatz')),
        h('div', { class: data.disk.models >= 0 && data.disk.models < 5e9 ? 'err' : '' }, t('{0} frei für Modelle', gb(Math.max(0, data.disk.models)))),
        h('div', { class: 'muted small' }, data.download_dir),
        data.disk.app !== data.disk.models ? h('div', { class: 'muted small' }, t('{0} frei für llama.cpp ({1})', gb(Math.max(0, data.disk.app)), data.disk.app_dir)) : null)));
  devCard.addEventListener('toggle', () => { OPEN_PANELS.dev = devCard.open; });

  // Empfehlungen passend zur Hardware (Download nur auf Klick)
  let recCard = null;
  const rec = await api('GET', '/api/recommend').catch(() => null);
  if (rec) {
    const GROUPS = [
      ['schnell', 'ready', t('Schnell'), t('Antwortet fast sofort.')],
      ['gut', 'loading', t('Flüssig'), t('Die Antwort lässt sich flüssig mitlesen.')],
      ['gruendlich', 'error', t('Mit Wartezeit'), t('Die Antwort braucht etwas Geduld.')]];
    const getModel = (e) => act(async () => {
      const r = await api('POST', '/api/recommend/get', { repo: e.repo });
      toast(t('Download gestartet: {0} ({1})', r.file, fmtBytes(r.size))); pollJobs();
    });
    const first = !data.models.length;
    if (OPEN_PANELS.rec === undefined) OPEN_PANELS.rec = first;       // beim ersten Start offen, sonst eingeklappt
    const recBody = h('div', { style: 'margin-top:10px' },
      h('p', { class: 'muted small' }, [
        first ? t('Es ist noch kein lokales Modell vorhanden, ohne eines kann kein Agent denken.') : '',
        rec.mode === 'gpu' ? t('Die Auswahl richtet sich nach dem Grafikspeicher und dem Arbeitsspeicher.') : rec.mode === 'apple' ? t('Die Auswahl richtet sich nach dem gemeinsamen Speicher deines Macs.') : t('Die Auswahl richtet sich nach dem Arbeitsspeicher (keine Grafikkarte erkannt, es rechnet der Prozessor).'),
        rec.live ? t('Die Liste stammt von den aktuell beliebten Modellen auf Hugging Face.') : t('Die Liste von Hugging Face liegt noch nicht vor, vorerst gilt eine feste Ersatzliste.'),
        t('Gezeigt wird nur, was auf diesem Gerät läuft. Token pro Sekunde sagen, wie schnell die Antwort erscheint.'),
        t('Mit „Herunterladen“ wird bei Bedarf auch llama.cpp installiert. Es wird nichts ohne deinen Klick geladen.')].filter(Boolean).join(' ')),
      rec.have_best_match ? h('div', { class: 'okbox' }, t('Du nutzt bereits das stärkste Modell, das auf diesem Rechner brauchbar läuft.')) : null,
      !rec.have_best_match && rec.items.some((e) => e.recommended) ? h('div', { class: 'okbox' }, t('Dein Rechner kann KI-Modelle selbst ausführen. Zum Einstieg passt: {0}.', rec.items.find((e) => e.recommended).name)) : null,
      rec.low_ram ? h('div', { class: 'muted small' }, t('Bei wenig Arbeitsspeicher passen kleine Modelle am besten. Für anspruchsvolle Aufgaben kannst du zusätzlich einen Online-Anbieter verbinden.')) : null,
      GROUPS.filter(([g]) => rec.items.some((e) => e.group === g)).map(([g, color, title, hint]) => h('div', { style: 'margin-top:16px' },
        h('div', {}, h('span', { class: 'pill ' + color }, title), h('span', { class: 'muted small', style: 'margin-left:8px' }, hint)),
        h('table', {}, rec.items.filter((e) => e.group === g).map((e) => h('tr', {},
          h('td', {}, h('b', {}, e.name), e.recommended ? h('span', { class: 'badge', style: 'margin-left:6px' }, t('Empfehlung')) : null, e.installed ? h('span', { class: 'badge', style: 'margin-left:6px' }, t('✓ installiert')) : null, e.vision ? h('span', { class: 'badge', style: 'margin-left:6px' }, t('Bilder')) : null,
            h('div', { class: 'muted small' }, e.text)),
          h('td', { class: 'muted nw' }, e.measured ? t('{0} Token/s gemessen', Math.round(e.tps)) : t('≈ {0} Token/s geschätzt', Math.round(e.tps))),
          h('td', { class: 'muted nw' }, '≈ ' + gb(e.size)),
          h('td', {}, h('button', { class: 'btn small recbtn' + (e.recommended ? ' primary' : ''), 'data-repo': e.repo, 'data-label': e.installed ? t('Erneut laden') : t('Herunterladen'), onclick: () => getModel(e) }, e.installed ? t('Erneut laden') : t('Herunterladen')))))))));
    recCard = h('details', { class: 'card' + (first ? ' firstrun' : ''), open: OPEN_PANELS.rec },
      h('summary', { class: 'sum' }, h('b', { style: 'font-size:16px' }, first ? t('Erste Einrichtung: ein Modell auswählen') : t('Empfohlene Modelle für dieses Gerät')),
        h('span', { class: 'muted small', style: 'margin-left:10px' }, t('passend zu Grafikspeicher und Arbeitsspeicher'))), recBody);
    recCard.addEventListener('toggle', () => { OPEN_PANELS.rec = recCard.open; });
  }

  // llama.cpp
  const L = data.status;
  const inp = (id, val, ph) => h('input', { type: 'text', id, value: val, placeholder: ph || '' });
  const llamaBody = h('div', { style: 'margin-top:20px;padding-top:16px;border-top:1px solid var(--line)' },
    h('div', { class: 'row', style: 'margin-bottom:6px' }, h('b', {}, t('Installation von llama.cpp')), h('span', { class: 'pill ' + (L.exe ? 'ready' : 'error') }, L.exe ? t('gefunden') : t('fehlt'))),
    h('p', { class: 'muted small' }, L.exe || t('llama-server wurde nicht gefunden. Mit „Installieren“ lädt Lacuna Agent das passende Paket von github.com/ggml-org/llama.cpp (Prüfsumme wird kontrolliert).')),
    h('div', { class: 'row' },
      h('select', { id: 'bk', style: 'width:auto' }, (OS === 'macos' ? [['auto', t('Automatisch (Metal)')]]
        : [['auto', t('Automatisch (passend zur Grafikkarte)')], [OS === 'linux' ? 'cuda-12.8' : 'cuda-12.4', t('NVIDIA CUDA')], ['vulkan', t('Vulkan (AMD, Intel, NVIDIA)')], ['cpu', t('Nur Prozessor')]]).map(([k, lab]) => h('option', { value: k }, lab))),
      h('button', { class: 'btn', onclick: () => act(async () => { await api('POST', '/api/llama/install', { backend: $('bk').value }); toast(t('Download gestartet')); pollJobs(); }) }, L.exe ? t('Neu installieren') : t('Installieren'))),
    h('details', { style: 'margin-top:12px' }, h('summary', { class: 'small muted', style: 'cursor:pointer' }, t('Pfade und Server-Einstellungen')),
      h('div', { class: 'grid2', style: 'margin-top:10px' },
        field(t('Pfad zu llama-server{0} (leer = automatisch)', OS === 'windows' ? '.exe' : ''), inp('c-exe', store_exe())), field(t('Port des lokalen Servers'), h('input', { type: 'number', id: 'c-port', value: L.port })),
        field(t('Modell nach Leerlauf freigeben (Sekunden, 0 = nie)'), h('input', { type: 'number', id: 'c-idle', value: S.config.llama.idle_seconds })),
        field(t('Download-Ordner für Modelle'), inp('c-dl', S.config.llama.download_dir, data.download_dir)),
        field(t('Weitere Modellordner (einer pro Zeile)'), h('textarea', { id: 'c-dirs', rows: 3, style: 'min-height:0' }, S.config.llama.models_dirs.join('\n')), t('Modelle aus LM Studio werden automatisch gefunden.'))),
      h('button', { class: 'btn', style: 'margin-top:10px', onclick: () => act(async () => {
        await api('PUT', '/api/local/settings', { server_exe: $('c-exe').value, port: $('c-port').value, idle_seconds: $('c-idle').value, download_dir: $('c-dl').value, models_dirs: $('c-dirs').value.split('\n') });
        toast(t('Gespeichert')); await reload(); }) }, t('Speichern'))));

  // Server
  const srvInfo = h('span', { id: 'srv-info', class: 'muted small' });
  const srvLog = h('pre', { class: 'log', id: 'srv-log', style: 'display:none' });
  const srvCard = h('details', { class: 'card' + (L.exe ? '' : ' firstrun'), open: !L.exe || OPEN_PANELS.srv || (S.llama && S.llama.state === 'error') },
    h('summary', { class: 'sum' }, h('b', { style: 'font-size:16px' }, t('Lokaler Modellserver')), h('span', { id: 'srv-pill', class: 'pill', style: 'margin-left:10px' }),
      h('span', { class: 'pill ' + (L.exe ? 'ready' : 'error'), style: 'margin-left:6px' }, L.exe ? t('llama.cpp gefunden') : t('llama.cpp fehlt')),
      h('span', { class: 'muted small', style: 'margin-left:10px' }, t('Programm, das die Modelle ausführt'))),
    h('div', { style: 'margin-top:12px' }, srvInfo,
    h('div', { class: 'row', style: 'margin-top:8px' },
      h('button', { class: 'btn', id: 'srv-stop', onclick: () => act(async () => { await api('POST', '/api/local/stop', {}); pollStatus(); }) }, t('Stoppen')),
      h('button', { class: 'btn', id: 'srv-logbtn', onclick: (ev) => { const b = ev.currentTarget; act(async () => {
        if (srvLog.style.display !== 'none') { srvLog.style.display = 'none'; b.textContent = t('Protokoll zeigen'); return; }     // zweiter Klick blendet es wieder aus
        const r = await api('GET', '/api/local/log'); srvLog.textContent = r.log || t('(leer)'); srvLog.style.display = ''; b.textContent = t('Protokoll ausblenden');
        srvLog.scrollTop = srvLog.scrollHeight;
      }); } }, t('Protokoll zeigen'))), srvLog), llamaBody);
  srvCard.addEventListener('toggle', () => { OPEN_PANELS.srv = srvCard.open; });

  // Modelle
  const mine = [h('h2', {}, t('Meine Modelle'))];
  if (!data.models.length) mine.push(h('div', { class: 'card muted' }, t('Noch keine Modelle gefunden. Lade unten eines herunter oder gib in den Pfad-Einstellungen einen Ordner an.')));
  data.models.forEach((m) => mine.push(modelCard(m, gpu)));

  // Download
  const results = h('div'), files = h('div');
  const q = h('input', { type: 'text', id: 'hf-q', placeholder: t('Suchbegriff, Nutzer/Repository (auch mit :Quantisierung), Hugging-Face-Adresse oder llama-cli-Befehl') });
  // Eingaben verstehen: „owner/name“, „owner/name:QUANT“, Adresse einer Hugging-Face-Seite oder ein kopierter Befehl wie „llama-cli -hf owner/name:QUANT“.
  const parseHF = (text) => {
    let s = text.trim();
    const cmd = s.match(/(?:^|\s)(?:-hf|--hf-repo)\s+([^\s"']+)/);
    if (cmd) s = cmd[1];
    const url = s.match(/huggingface\.co\/([\w.-]+\/[\w.-]+)/i);
    if (url) return { repo: url[1], quant: '' };
    const m = s.match(/^([\w.-]+\/[\w.-]+)(?::([\w.-]+))?$/);
    return m ? { repo: m[1], quant: m[2] || '' } : null;
  };
  const norm = (s) => s.toLowerCase().replace(/[^a-z0-9]/g, '');
  const showFiles = (repo, quant = '') => act(async () => {
    const r = await api('GET', '/api/hf/files?repo=' + encodeURIComponent(repo));
    const q = norm(quant), hit = (f) => q && norm(f.file).includes(q);
    const list = r.files.slice().sort((a, b) => (hit(b) ? 1 : 0) - (hit(a) ? 1 : 0));
    files.replaceChildren(h('div', { class: 'row sp', style: 'margin-top:12px' }, h('h2', { style: 'margin:0' }, repo),
      h('button', { class: 'btn small', onclick: () => { files.replaceChildren(); if (pickRow) { pickRow(null); } } }, t('✕ Schließen'))), ...(quant && !list.some(hit) ? [h('p', { class: 'muted small' }, t('Keine Datei zu „{0}“ gefunden. Hier sind alle Dateien des Repositories.', quant))] : []), h('table', {}, list.map((f) => h('tr', {}, h('td', {}, f.file, f.mmproj ? h('span', { class: 'badge', style: 'margin-left:6px' }, t('Bildteil')) : null, /^ple-/i.test(f.file) ? h('span', { class: 'badge', style: 'margin-left:6px' }, t('Zusatzdatei, wird automatisch mitgeladen')) : null, hit(f) ? h('span', { class: 'badge', style: 'margin-left:6px' }, t('passt zu deiner Eingabe')) : null, uncBadge(f.file)),
      h('td', { class: 'nw' }, fmtBytes(f.size) + (f.total && f.total > f.size * 1.05 ? ' (' + t('gesamt {0}', fmtBytes(f.total)) + ')' : '')),
      h('td', { class: 'nw', title: t('Grobe Schätzung aus Dateigröße und diesem Rechner') }, f.fit && fitLabels()[f.fit] ? [h('span', { class: 'pill ' + fitLabels()[f.fit][0] }, fitLabels()[f.fit][1]), f.tps ? h('span', { class: 'muted small', style: 'margin-left:6px' }, '≈ ' + Math.round(f.tps) + ' ' + t('Token/s')) : null] : null), h('td', {}, h('button', { class: 'btn small', onclick: () => act(async () => {
        await api('POST', '/api/hf/download', { repo, file: f.file });
        const comp = f.mmproj ? null : r.files.find((x) => x.file === 'ple-' + f.file.replace(/-\d{5}-of-\d{5}\.gguf$/i, '.gguf'));
        if (comp) await api('POST', '/api/hf/download', { repo, file: comp.file });      // gehört zum Modell, ohne sie startet es nicht
        toast(comp ? t('Download gestartet (mit Zusatzdatei {0})', comp.file) : t('Download gestartet')); pollJobs(); }) }, t('Herunterladen')))))),
      h('p', { class: 'muted small' }, t('Ziel: {0}. Faustregel: Q4-Varianten (z. B. Q4_K_M, IQ4_XS) sind ein guter Kompromiss aus Größe und Qualität.', data.download_dir)));
  });
  // Trefferliste: Auswahl wird hervorgehoben, danach klappt die Liste zu (Kopfzeile zum Auf- und Zuklappen und Schließen).
  let pickRow = null;
  const search = () => act(async () => {
    const text = q.value.trim(); if (!text) return;
    const ref = parseHF(text);
    if (ref) { results.replaceChildren(); pickRow = null; return showFiles(ref.repo, ref.quant); }
    const r = await api('GET', '/api/hf/search?q=' + encodeURIComponent(text));
    files.replaceChildren();
    if (!r.results.length) { results.replaceChildren(h('p', { class: 'muted small' }, t('Keine Treffer.')), h('p', { class: 'muted small' }, t('Tipp: Suche nach dem Modellnamen ohne Quantisierung, zum Beispiel „Qwen3.5 35B“. Die Quantisierung (Q4_K_M und so weiter) wählst du danach in der Dateiliste.'))); pickRow = null; return; }
    const loc = I18N.lang === 'en' ? 'en-US' : 'de-DE';
    let chosen = null;
    const info = h('span', { class: 'small' }), toggle = h('button', { class: 'btn small' });
    const rows = r.results.map((x) => {
      const tr = h('tr', { class: 'hfrow', onclick: () => { pick(x.id); showFiles(x.id); } }, h('td', {}, x.id, uncBadge(x.id)), h('td', { class: 'muted' }, t('{0} Downloads', x.downloads.toLocaleString(loc))));
      tr.dataset.repo = x.id; return tr;
    });
    const table = h('table', { class: 'hftable' }, rows);
    const setOpen = (open) => {
      table.style.display = open ? '' : 'none';
      toggle.textContent = open ? t('Liste einklappen') : t('Alle {0} Treffer zeigen', rows.length);
      info.replaceChildren(chosen && !open ? h('span', {}, t('Ausgewählt: '), h('b', {}, chosen)) : h('span', { class: 'muted' }, t('{0} Treffer für „{1}“', rows.length, text)));
    };
    const pick = (id) => {
      chosen = id;
      rows.forEach((tr) => tr.classList.toggle('sel', tr.dataset.repo === id));
      setOpen(!id);
    };
    pickRow = pick;
    toggle.onclick = () => setOpen(table.style.display === 'none');
    const close = h('button', { class: 'btn small', onclick: () => { results.replaceChildren(); files.replaceChildren(); pickRow = null; } }, t('✕ Schließen'));
    results.replaceChildren(h('div', { class: 'row sp', style: 'margin-top:10px' }, info, h('div', { class: 'row' }, toggle, close)), table);
    setOpen(true);
  });
  q.addEventListener('keydown', (e) => { if (e.key === 'Enter') search(); });
  const hfCard = h('div', { class: 'card' }, h('h2', {}, t('Modelle herunterladen (Hugging Face)')), h('div', { class: 'row' }, q, h('button', { class: 'btn', onclick: search }, t('Suchen'))), results, files);

  // Downloads: eigene Karte ganz oben, nur sichtbar wenn es Downloads gibt
  const dlCard = h('div', { id: 'dl-card', class: 'card', style: 'display:none' },
    h('div', { class: 'row sp' }, h('h2', { style: 'margin:0' }, t('Downloads')), h('div', { class: 'row' }, h('span', { id: 'dl-sum', class: 'muted small' }),
      h('button', { class: 'btn small', id: 'dl-clear', onclick: () => act(async () => { for (const j of JOBS.list.filter((x) => x.state !== 'running')) await api('POST', '/api/jobs/' + j.id + '/remove', {}); pollJobs(); }) }, t('Beendete entfernen')))),
    h('div', { id: 'jobs-llama' }));
  // Reihenfolge: normal zuerst die eigenen Modelle; fehlt llama.cpp oder ein Modell, steht die Einrichtung vorn
  const setup = !L.exe || !data.models.length;
  page.append(dlCard, ...(setup ? [srvCard, recCard, ...mine, devCard, hfCard] : [devCard, ...mine, recCard, srvCard, hfCard]).filter(Boolean));

  // Abfragen im Hintergrund
  const pill = { ready: t('Modell bereit'), loading: t('lädt …'), error: t('Fehler'), extern: t('läuft extern'), stopped: t('aus') };
  async function pollStatus() {
    const st = await api('GET', '/api/local/status'); S.llama = st;
    updateRunButtons();
    const p = $('srv-pill'); if (!p) return;
    p.className = 'pill ' + st.state; p.textContent = pill[st.state] || st.state;
    if (st.state === 'error' && !window.__srvOpened) { const dd = p.closest('details'); if (dd) dd.open = true; window.__srvOpened = true; }
    if (st.state !== 'error') window.__srvOpened = false;
    const stp = $('srv-stop'); if (stp) { const live = ['ready', 'loading'].includes(st.state); stp.disabled = !live; stp.title = live ? '' : t('Der Server läuft gerade nicht. Er startet von selbst, sobald ein Agent ihn braucht.'); }
    const lb = $('srv-logbtn'); if (lb) lb.classList.toggle('primary', st.state === 'error');
    $('srv-info').className = st.state === 'error' ? 'errbox' : 'muted small'; $('srv-info').style.display = st.state === 'error' ? 'block' : '';
    $('srv-info').textContent = st.state === 'extern' ? t('Auf Port {0} läuft ein Server, den Lacuna Agent nicht gestartet hat.', st.port)
      : st.model_id ? t('Modell: {0} · Port {1}', st.model_id.split(/[\\/]/).pop(), st.port)       : st.state === 'error' ? st.error + ' ' + t('Die genauen Meldungen von llama-server stehen im Protokoll.') : t('Kein Modell geladen. Es startet automatisch, sobald ein Agent es braucht.');
  }
  async function pollJobs() {
    const { jobs: js } = await api('GET', '/api/jobs'); const el = $('jobs-llama'); if (!el) return;      // eine Liste, in der Karte „Downloads“
    JOBS.record(js);
    const jtxt = (j) => j.state === 'error' ? j.error : j.state === 'done' ? t('fertig') : fmtBytes(j.done) + (j.total ? ' / ' + fmtBytes(j.total) : '') + jobRate(j);
    $('dl-card').style.display = js.length ? '' : 'none';
    const sm = JOBS.summary();
    $('dl-sum').textContent = sm.n ? (sm.total ? fmtBytes(sm.done) + ' / ' + fmtBytes(sm.total) + ' · ' + sm.pct + ' %' : '') + (sm.speed ? ' · ' + fmtBytes(sm.speed) + '/s' : '') + (sm.eta ? ' · ' + t('noch ca. {0}', fmtEta(sm.eta)) : '') : '';
    $('dl-clear').style.display = js.some((j) => j.state !== 'running') ? '' : 'none';
    const row = (j) => {
      const st = jtxt(j);
      const w = (j.state === 'done' ? 100 : j.total ? Math.round(100 * j.done / j.total) : 3) + '%';
      const d = h('div', { style: 'margin-top:10px', 'data-job': j.id },
        h('div', { class: 'row sp small' }, h('span', {}, j.title), h('span', { class: 'jst' + (j.state === 'error' ? ' muted' : '') }, st)),
        h('div', { class: 'bar' }, h('i', { style: 'width:' + w })),
        j.state === 'running' ? h('button', { class: 'btn small jcancel', style: 'margin-top:4px', onclick: () => act(() => api('POST', '/api/jobs/' + j.id + '/cancel', {})).then(pollJobs) }, t('Abbrechen'))
          : h('button', { class: 'btn small', style: 'margin-top:4px', onclick: () => act(() => api('POST', '/api/jobs/' + j.id + '/remove', {})).then(pollJobs) }, t('Entfernen')));
      d.dataset.state = j.state; return d;
    };
    // Bestehende Zeilen nur aktualisieren, damit der Knopf beim Klicken nicht ausgetauscht wird.
    const draw = (target) => {
      const want = js.slice(-12);
      if (Array.from(target.children).map((c) => c.dataset.job + c.dataset.state).join() !== want.map((j) => j.id + j.state).join()) {
        target.replaceChildren(...want.map(row)); return;
      }
      want.forEach((j, i) => {
        const c = target.children[i];
        c.querySelector('.jst').textContent = jtxt(j);
        c.querySelector('.bar i').style.width = (j.state === 'done' ? 100 : j.total ? Math.round(100 * j.done / j.total) : 3) + '%';
      });
    };
    // Knopf der Empfehlungszeile zeigt den Fortschritt des zugehörigen Downloads
    document.querySelectorAll('.recbtn').forEach((b) => {
      const mine = js.filter((j) => j.state === 'running' && j.title.startsWith(b.dataset.repo + ':'));
      if (!mine.length) { if (b.disabled) { b.disabled = false; b.textContent = b.dataset.label; } return; }
      const done = mine.reduce((s, j) => s + j.done, 0), total = mine.reduce((s, j) => s + j.total, 0);
      b.disabled = true; b.textContent = total ? t('Lädt … {0} %', Math.floor(100 * done / total)) : t('Lädt …');
    });
    draw(el);
    if (js.some((j) => j.state === 'done' && !j.seen)) js.forEach((j) => { j.seen = true; });
  }
  window.pollJobs = pollJobs;
  pollStatus(); pollJobs();
  every(2000, () => { pollStatus(); pollJobs(); pollOpt(); });
}
function store_exe() { return S.config.llama.server_exe || ''; }

let optPrev = null;
const OPT_UI = {};            // Protokollfeld je Modellkarte: nur die Karte des optimierten Modells zeigt Protokoll und Abbrechen
// Abbrechen: sofort sichtbar reagieren und in kurzen Abständen nachfragen, statt auf die nächste regelmäßige Abfrage zu warten.
async function cancelOpt(btn) {
  btn.disabled = true; btn.textContent = t('Wird abgebrochen …');
  await act(async () => {
    await api('POST', '/api/optimize/cancel', {});
    for (let i = 0; i < 50 && optPrev === 'running'; i++) { await new Promise((r) => setTimeout(r, 150)); await pollOpt(); }
  });
  await pollOpt().catch(() => {});      // Schlug der Aufruf fehl, ist der Knopf danach wieder benutzbar
}

async function pollOpt() {
  const st = await api('GET', '/api/optimize/status');
  const was = optPrev; optPrev = st.state;
  for (const [id, log] of Object.entries(OPT_UI)) {
    if (!log.isConnected) { delete OPT_UI[id]; continue; }
    const mine = st.model === id, run = st.state === 'running';
    if (mine) {
      log.textContent = st.log.map((l) => l.t + '  ' + l.text).join('\n');
      log.scrollTop = log.scrollHeight;
    }
    log.style.display = mine && st.log.length ? '' : 'none';
    const b = document.querySelector('[data-optbtn="' + id + '"]'), c = document.querySelector('[data-optcancel="' + id + '"]');
    if (b) { b.disabled = run; b.textContent = run && mine ? t('⚡ Optimierung läuft …') : t('⚡ Automatisch optimieren'); }
    if (c) { c.style.display = run && mine ? '' : 'none'; c.disabled = !!st.cancelling; c.textContent = st.cancelling ? t('Wird abgebrochen …') : t('Optimierung abbrechen'); }
  }
  // Nur beim Übergang "läuft" → "fertig" einmal neu zeichnen, damit das Ergebnis in der Karte steht.
  if (was === 'running' && st.state !== 'running') {
    toast(st.state === 'done' ? t('Optimierung abgeschlossen') : st.state === 'cancelled' ? t('Optimierung abgebrochen') : t('Optimierung fehlgeschlagen'), st.state === 'error');
    setTimeout(() => { if (location.hash.startsWith('#/models') && !(location.hash.split('/')[2])) render(); }, 600);
  }
}

// Start/Stopp auf den Modellkarten: folgt immer dem aktuellen Serverstatus (auch wenn der Server sich selbst beendet).
const isRunning = (id) => S.llama && S.llama.model_id === id && ['ready', 'loading'].includes(S.llama.state);
function updateRunButtons() {
  document.querySelectorAll('[data-run]').forEach(setRunButton);
  document.querySelectorAll('[data-del]').forEach((b) => {
    const on = isRunning(b.dataset.del);
    b.disabled = on; b.title = on ? t('Läuft gerade, erst stoppen') : t('Modell von der Festplatte löschen');
  });
}
function setRunButton(b) {
    const id = b.dataset.run, on = isRunning(id);
    b.className = 'btn small' + (on ? '' : ' primary');
    b.textContent = on ? (S.llama.state === 'loading' ? t('Stoppen (lädt …)') : t('Stoppen')) : t('Starten');
    b.onclick = () => act(async () => {
      if (on) { await api('POST', '/api/local/stop', {}); toast(t('Modell gestoppt')); }
      else { await api('POST', '/api/local/start', { model: id }); toast(t('Modell wird gestartet')); }
      S.llama = await api('GET', '/api/local/status'); updateRunButtons();
    });
}

/* Eignung und Geschwindigkeit: gemessen (nach der Optimierung) oder geschätzt aus Dateigröße und Gerät */
const fitLabels = () => ({ gut: ['ready', t('schnell')], geht: ['loading', t('flüssig')], langsam: ['error', t('mit Wartezeit')], zu_gross: ['stopped', t('zu groß')] });
function fitLine(m, o) {
  const g = o && o.gen ? Number(o.gen) : 0;      // gemessener Wert hat Vorrang vor der Schätzung
  const lab = g ? (g >= 30 ? fitLabels().gut : g >= 15 ? fitLabels().geht : fitLabels().langsam) : m.est_tps ? fitLabels()[m.est_tps >= 30 ? 'gut' : m.est_tps >= 15 ? 'geht' : 'langsam'] : fitLabels()[m.est_fit];
  if (!lab) return null;
  const txt = o && o.gen ? t('{0} Token/s gemessen', num(o.gen)) : m.est_tps ? t('≈ {0} Token/s geschätzt', Math.round(m.est_tps)) : '';
  return h('div', { class: 'small', style: 'margin-top:6px', title: t('Die Schätzung stammt aus Dateigröße und Gerät. Nach „Automatisch optimieren“ steht hier der gemessene Wert.') },
    h('span', { class: 'pill ' + lab[0] }, lab[1]), txt ? h('span', { class: 'muted', style: 'margin-left:8px' }, txt) : null);
}
const UNCENSORED = /heretic|uncensor|abliterat|unfilter|jailbreak|no[-_ ]?refusal/i;
const uncBadge = (name) => (UNCENSORED.test(name) ? h('span', { class: 'badge warn', style: 'margin-left:6px', title: t('Dieses Modell wurde so verändert, dass es kaum noch ablehnt. Verantwortung und Prüfung der Antworten liegen bei dir.') }, t('unzensiert')) : null);
function modelCard(m, gpu) {
  const devices = S.devices || [];
  const p = m.profile, o = m.optimized;
  const tags = [m.arch, gb(m.size)];
  if (m.experts) tags.push(t('MoE · {0} Experts', m.experts)); if (m.mmproj) tags.push(t('Bilder')); if (m.nextn) tags.push('MTP');
  const summary = t('Kontext {0}', kfmt(p.ctx)) + ' · ' + (m.experts ? t('Experts im RAM: {0} von {1} Schichten', p.ncmoe, m.blocks) : p.ngl >= 99 ? t('alle Schichten auf der GPU') : t('{0} Schichten auf der GPU', p.ngl)) + ' · ' + t('{0} Threads', p.threads);
  const panel = h('div', { style: 'display:none;margin-top:12px' });
  const log = h('pre', { class: 'log', style: 'display:none' });
  const running = isRunning(m.id);
  const runBtn = h('button', { class: 'btn small', 'data-run': m.id }); setRunButton(runBtn);
  const numIn = (id, val, extra = {}) => h('input', { type: 'number', id: 'p-' + id + m.path.length, value: val, ...extra });
  const pid = (k) => $('p-' + k + m.path.length);
  const profileForm = () => {
    OPT_UI[m.id] = log;
    const sel = h('select', { id: 'p-ctxsel' + m.path.length }, [4096, 8192, 16384, 32768, 65536, 131072, 262144].filter((x) => !m.ctx_train || x <= m.ctx_train).map((x) => h('option', { value: x }, kfmt(x))));
    sel.value = String(p.ctx); sel.addEventListener('change', () => { pid('ctx').value = sel.value; });
    panel.replaceChildren(...[h('div', { class: 'grid2' },
      field(t('Kontext (Token)'), h('div', { class: 'row', style: 'flex-wrap:nowrap' }, numIn('ctx', p.ctx, { min: '512', step: '1024' }), sel), t('Mehr Kontext braucht mehr Speicher.')),
      m.experts ? field(t('Experts im RAM (Schichten)'), numIn('ncmoe', p.ncmoe, { min: '0', max: String(m.blocks) }), t('Höher spart VRAM, niedriger ist schneller, bis der VRAM überläuft.')) : field(t('Schichten auf der GPU'), numIn('ngl', p.ngl, { min: '0' }), t('99 = alle')),
      field(t('CPU-Threads'), numIn('threads', p.threads, { min: '1' }), t('Bei Hybrid-CPUs am besten die Zahl der schnellen Kerne.')),
      field(t('Threads zum Einlesen (0 = wie oben)'), numIn('threads_batch', p.threads_batch, { min: '0' }), t('Beim Einlesen helfen oft auch die langsameren Kerne.')),
      devices.length > 1 ? field(t('Grafikkarte'), h('select', { id: 'p-device' + m.path.length, value: p.device || '' }, [h('option', { value: '' }, t('Alle'))].concat(devices.map((d) => h('option', { value: d.id }, d.name)), p.device.includes(',') ? [h('option', { value: p.device }, t('Alle mit eigenem Speicher'))] : []))) : null,
      field(t('Gleichzeitige Gespräche'), numIn('np', p.np, { min: '1' })),
      field(t('Temperatur'), h('input', { type: 'number', id: 'p-temp' + m.path.length, value: p.temp ?? '', step: '0.05', min: '0', max: '2' })),
      field(t('KV-Cache'), h('select', { id: 'p-kv' + m.path.length, value: p.kv }, ['f16', 'q8_0', 'q4_0'].map((k) => h('option', { value: k }, k))), t('q8_0 spart Speicher, kostet aber meist Tempo.')),
      field(t('Batch / Ubatch (0 = Standard)'), h('div', { class: 'row', style: 'flex-wrap:nowrap' }, numIn('batch', p.batch, { min: '0' }), numIn('ubatch', p.ubatch, { min: '0' }))),
      field(t('Weitere Argumente für llama-server'), h('input', { type: 'text', id: 'p-extra' + m.path.length, value: p.extra }))),
      h('div', { class: 'row', style: 'margin-top:10px' },
        h('label', { class: 'chk' }, h('input', { type: 'checkbox', id: 'p-flash' + m.path.length, checked: p.flash }), t('Flash Attention')),
        h('label', { class: 'chk' }, h('input', { type: 'checkbox', id: 'p-pin' + m.path.length, checked: p.pin }), t('An schnelle Kerne binden')),
        m.nextn ? h('label', { class: 'chk' }, h('input', { type: 'checkbox', id: 'p-mtp' + m.path.length, checked: p.mtp }), t('MTP (schnelleres Schreiben)')) : null,
        m.mmproj ? h('label', { class: 'chk' }, h('input', { type: 'checkbox', id: 'p-mm' + m.path.length, checked: p.mmproj }), t('Bildverständnis (braucht mehr RAM)')) : null),
      // Automatische Optimierung: Grenzen hier, Start mit dem Knopf unten, Fortschritt im Protokoll darunter
      h('div', { class: 'grid2', style: 'margin-top:12px' },
        field(t('Höchster Kontext beim Optimieren (leer = automatisch)'), h('input', { type: 'number', id: 'o-ctx', value: '', placeholder: t('Automatisch'), min: '2048', step: '1024' }), t('Automatisch geht bis 128k, begrenzt durch das Modell.')),
        field(t('VRAM-Reserve für das System (MB)'), h('input', { type: 'number', id: 'o-res', value: 900, min: '0', step: '100' }), t('Bleibt für Desktop und Browser frei.'))),
      m.nextn ? h('label', { class: 'chk', style: 'margin-top:8px' }, h('input', { type: 'checkbox', id: 'o-mtp' }), t('MTP beim Optimieren ebenfalls testen')) : null,
      h('div', { class: 'row', style: 'margin-top:12px' }, h('button', { class: 'btn primary', onclick: () => act(async () => {
        const g = (k) => pid(k).value;
        await api('PUT', '/api/local/profile', { model: m.id, profile: {
          ctx: g('ctx'), ncmoe: m.experts ? g('ncmoe') : p.ncmoe, ngl: m.experts ? p.ngl : g('ngl'), threads: g('threads'), np: g('np'), temp: g('temp'),
          kv: g('kv'), threads_batch: g('threads_batch'), device: devices.length > 1 ? g('device') : p.device, pin: pid('pin').checked, batch: g('batch'), ubatch: g('ubatch'), extra: g('extra'), flash: pid('flash').checked,
          mtp: m.nextn ? pid('mtp').checked : false, mmproj: m.mmproj ? pid('mm').checked : false } });
        toast(t('Gespeichert. Gilt beim nächsten Start des Modells.')); await reload(); }) }, t('Speichern')),
        h('button', { class: 'btn', 'data-optbtn': m.id, title: t('Testet mit dem echten Modell die besten Werte für diesen Rechner. Dauert 10 bis 30 Minuten, den Rechner in der Zeit möglichst in Ruhe lassen.'),
          onclick: () => act(async () => { log.dataset.done = ''; await api('POST', '/api/optimize/start', { model: m.id, ctx: $('o-ctx').value, reserve_mb: $('o-res').value, try_mtp: m.nextn ? $('o-mtp').checked : false }); pollOpt(); }) }, t('⚡ Automatisch optimieren')),
        h('button', { class: 'btn danger', 'data-optcancel': m.id, style: 'display:none', onclick: (ev) => cancelOpt(ev.currentTarget) }, t('Optimierung abbrechen')),
        h('button', { class: 'btn', onclick: () => togglePanel() }, t('Schließen'))),
      log].filter((x) => x != null));
    pollOpt();
  };
  const togglePanel = () => {
    const open = panel.style.display === 'none';
    if (open) profileForm();
    panel.style.display = open ? '' : 'none';
    OPEN_PANELS[m.id + ':cfg'] = open;
  };
  const card = h('div', { class: 'card' },
    h('div', { class: 'row sp' }, h('div', {}, h('b', {}, m.name), h('div', { class: 'muted small' }, m.repo + ' · ' + tags.join(' · '))),
      h('div', { class: 'row' },
        h('button', { class: 'btn small', onclick: () => togglePanel() }, t('Einstellungen')),
        h('button', { class: 'btn small', 'data-del': m.id, title: running ? t('Läuft gerade, erst stoppen') : t('Modell von der Festplatte löschen'), disabled: running, onclick: async () => {
          const users = S.config.agents.filter((a) => a.model === m.id).map((a) => a.name);
          const msg = (m.path.toLowerCase().includes('.lmstudio')
            ? t('Modell „{0}“ ({1}) endgültig von der Festplatte löschen?\n\n{2}\n\nDas geht nicht rückgängig und betrifft auch LM Studio, das diese Datei ebenfalls nutzt.', m.name, gb(m.size), m.path)
            : t('Modell „{0}“ ({1}) endgültig von der Festplatte löschen?\n\n{2}\n\nDas geht nicht rückgängig.', m.name, gb(m.size), m.path))
            + (users.length ? '\n\n' + t('Diese Agenten nutzen es und brauchen danach ein anderes Modell: {0}.', users.join(', ')) : '');
          if (await ask(msg, t('Löschen'))) act(async () => { const r = await api('POST', '/api/local/delete', { model: m.id }); toast(t('{0} freigegeben', gb(r.freed))); await reload(); });
        } }, icon('trash')),
        runBtn)),
    h('div', { class: 'small', style: 'margin-top:6px' }, summary),
    fitLine(m, o),
    o ? h('div', { class: 'small', style: 'color:var(--ok)' }, t('✓ Optimiert am {0}: {1} Token/s beim Schreiben, {2} beim Einlesen, VRAM {3}', o.date, num(o.gen), o.pp, gb(o.vram)) + (o.baseline_gen ? ' ' + t('(Basis {0})', num(o.baseline_gen)) : '')) : h('div', { class: 'small muted' }, t('Noch nicht optimiert. Die Werte oben sind ein Vorschlag aus Modell- und Gerätegröße.')),
    panel);
  if (OPEN_PANELS[m.id + ':cfg'] || OPEN_PANELS[m.id + ':opt']) { OPEN_PANELS[m.id + ':opt'] = false; togglePanel(); }
  return card;
}

/* Online-Konto in zwei Schritten: Anbieter wählen, Schlüssel einfügen, „Verbinden“. Modelle werden automatisch geladen. */
function connectCard(page) {
  const box = h('div', { class: 'card', style: 'order:-1' });
  const cloud = S.presets.filter((x) => !x.local);
  const step1 = () => {
    box.replaceChildren(h('h2', {}, t('Online-Konto verbinden')),
      h('p', { class: 'muted small' }, t('Wähle deinen Anbieter. Mit deinem eigenen API-Schlüssel sendet dieser Agent Nachrichten, Dateien und Bilder an den Anbieter. Kosten und Datenschutz liegen bei dir. Prüfe dort die Bedingungen und lege am besten ein Ausgabenlimit fest.')),
      h('div', { class: 'tiles' }, cloud.map((x) => h('button', { class: 'tile', onclick: () => step2(x) }, h('b', {}, x.name)))));
  };
  const step2 = (x) => {
    const key = h('input', { type: 'password', placeholder: t('API-Schlüssel hier einfügen'), autocomplete: 'off', style: 'flex:1' });
    box.replaceChildren(h('div', { class: 'row sp' }, h('h2', {}, t('{0} verbinden', x.name)), h('button', { class: 'btn small', onclick: step1 }, t('← Zurück'))),
      h('ol', { class: 'small', style: 'line-height:1.7' },
        h('li', {}, t('Schlüssel erstellen: '), h('a', { href: x.keys_url, target: '_blank', rel: 'noopener noreferrer' }, x.keys_url.replace('https://', ''))),
        h('li', {}, t('Schlüssel kopieren und hier einfügen.')),
        h('li', {}, t('Auf „Verbinden“ klicken. Lacuna Agent lädt die Modelle selbst.'))),
      x.hint ? h('p', { class: 'muted small' }, x.hint) : null,
      h('div', { class: 'row' }, key, h('button', { class: 'btn primary', onclick: () => act(async () => {
        if (!key.value.trim()) throw new Error(t('Bitte zuerst den Schlüssel einfügen.'));
        const { id } = await api('POST', '/api/providers', { name: x.name, base_url: x.base_url, api_key: key.value.trim() });
        key.value = '';
        try { const r = await api('POST', '/api/providers/' + id + '/models', {}); await refreshState(); step3(id, x.name, r.models); }
        catch (e) { await refreshState(); toast(t('Gespeichert, aber die Verbindung klappt nicht: {0}', e.message), true); await reload(); }
      }) }, t('Verbinden'))),
      h('p', { class: 'muted small' }, t('Der Schlüssel wird nur auf diesem Rechner gespeichert und nie in der Oberfläche angezeigt. Du kannst ihn jederzeit löschen.')));
  };
  const step3 = (pid, name, models) => {
    const sel = h('select', {}, models.map((m) => h('option', { value: m }, m)));
    box.replaceChildren(h('h2', {}, t('✓ {0} ist verbunden', name)), h('p', { class: 'small' }, t('{0} Modelle gefunden. Wähle eines und lege direkt einen Agenten an:', models.length)),
      h('div', { class: 'row' }, sel, h('button', { class: 'btn primary', onclick: () => act(async () => {
        const a = await api('POST', '/api/agents', { name: name.split(' ')[0], provider: pid, model: sel.value });
        await refreshState(); location.hash = '#/agents/' + a.id; }) }, t('Agent anlegen')),
        h('button', { class: 'btn', onclick: () => act(reload) }, t('Fertig'))));
  };
  step1();
  page.append(box);
}

async function onlineTab(page) {
  const provs = S.config.providers.filter((p) => p.type !== 'llama');
  page.append(h('p', { class: 'muted' }, t('Jeder Anbieter mit OpenAI-kompatibler Schnittstelle funktioniert.') + ' ' + (S.hw && S.hw.os === 'windows' ? t('Schlüssel werden mit Windows verschlüsselt (DPAPI) gespeichert und erscheinen nie in der Oberfläche.') : t('Schlüssel liegen im Schlüsselbund (Linux) oder in der Konfigurationsdatei, die nur dein Benutzer lesen kann. Sie erscheinen nie in der Oberfläche.'))));
  provs.forEach((p) => {
    const key = h('input', { type: 'password', placeholder: p.has_key ? t('•••••• (gespeichert, leer lassen zum Behalten)') : t('API-Schlüssel'), autocomplete: 'off' });
    const name = h('input', { type: 'text', value: p.name }), url = h('input', { type: 'text', value: p.base_url });
    const mods = h('div', { class: 'muted small', style: 'margin-top:8px' }, p.models.length ? t('{0} Modelle: {1}', p.models.length, p.models.slice(0, 12).join(', ') + (p.models.length > 12 ? ' …' : '')) : t('Modelle noch nicht geladen.'));
    page.append(h('div', { class: 'card' }, h('div', { class: 'grid2' }, field(t('Name'), name), field(t('Adresse'), url), field(t('API-Schlüssel'), key)),
      h('div', { class: 'row', style: 'margin-top:10px' },
        h('button', { class: 'btn primary', onclick: () => act(async () => { await api('PUT', '/api/providers/' + p.id, { name: name.value, base_url: url.value, api_key: key.value }); toast(t('Gespeichert')); await reload(); }) }, t('Speichern')),
        h('button', { class: 'btn', onclick: () => act(async () => { if (key.value) await api('PUT', '/api/providers/' + p.id, { name: name.value, base_url: url.value, api_key: key.value }); const r = await api('POST', '/api/providers/' + p.id + '/models', {}); toast(t('{0} Modelle geladen', r.models.length)); await reload(); }) }, t('Verbindung testen / Modelle laden')),
        p.has_key ? h('button', { class: 'btn', onclick: () => act(async () => { await api('PUT', '/api/providers/' + p.id, { clear_key: true }); await reload(); }) }, t('Schlüssel löschen')) : null,
        h('span', { style: 'flex:1' }),
        h('button', { class: 'btn danger', onclick: async () => { if (await ask(t('Anbieter „{0}“ entfernen?', p.name), t('Entfernen'))) act(async () => { await api('DELETE', '/api/providers/' + p.id); await reload(); }); } }, t('Entfernen'))), mods));
  });
  connectCard(page);
  const preset = h('select', {}, h('option', { value: '' }, t('– Vorlage wählen –')), S.presets.map((x) => h('option', { value: x.base_url }, x.name)));
  const n = h('input', { type: 'text', placeholder: t('Name') }), u = h('input', { type: 'text', placeholder: 'https://…/v1' }), k = h('input', { type: 'password', placeholder: t('API-Schlüssel'), autocomplete: 'off' });
  preset.addEventListener('change', () => { u.value = preset.value; n.value = preset.selectedOptions[0].text; });
  page.append(h('details', { class: 'card' }, h('summary', { style: 'cursor:pointer;font-weight:600' }, t('Eigener Anbieter (Adresse selbst eintragen)')), h('div', { class: 'grid2', style: 'margin-top:10px' }, field(t('Vorlage'), preset), field(t('Name'), n), field(t('Adresse'), u), field(t('API-Schlüssel'), k)),
    h('button', { class: 'btn primary', style: 'margin-top:10px', onclick: () => act(async () => { await api('POST', '/api/providers', { name: n.value, base_url: u.value, api_key: k.value }); toast(t('Hinzugefügt')); await reload(); }) }, t('Hinzufügen')),
    h('p', { class: 'muted small' }, t('Anthropic (Claude) wird über die OpenAI-kompatible Schnittstelle angebunden. Einige Sonderfunktionen stehen dort nicht zur Verfügung.'))));
}
