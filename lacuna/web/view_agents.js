'use strict';
/* Lacuna Agent: Seite „Agenten“ */

/* ================= Agenten ================= */
async function delAgent(a) {
  if (!(await ask(t('Agent „{0}“ löschen? Seine Chats bleiben erhalten und erscheinen dann unter „Ohne Agent“.', a.name)))) return;
  await act(async () => {
    await api('DELETE', '/api/agents/' + a.id); await refreshState(); toast(t('Agent gelöscht'));
    if (location.hash !== '#/agents') location.hash = '#/agents'; else await render();
  });
}
const EMOJIS = ('🤖 🧑‍💼 👩‍💻 🧑‍🔬 🧑‍🏫 🧑‍🔧 🦾 🧠 💡 🔧 🛠️ 📊 📈 📁 📝 📚 🔍 🌐 📧 📅 ✅ 🎯 🚀 ⚡ 🔥 🌟 🦊 🐱 🐶 🦉 🐼 🦁 🐙 🦄 🐝 🌱 🍀 🌍 🏠 💼 🧾 🧮 🔒 🔑 🛰️ 🎨 🎵 🎮 🧩 ⚙️ 🖥️ 💬 🗂️ 🧪 🔬 🩺 ⚖️ 🏗️ ✈️ 🚗 🏆 💎 🎓 🕵️ 🧙 🥷 👨‍🍳 🦸 🧑‍🚀').split(' ');
function emojiField(value) {
  const input = h('input', { type: 'text', id: 'f-emoji', value, style: 'flex:1' });
  const pop = h('div', { class: 'emojipop', style: 'display:none' },
    EMOJIS.map((e) => h('button', { type: 'button', onclick: (ev) => { ev.preventDefault(); input.value = e; pop.style.display = 'none'; } }, e)));
  const btn = h('button', { class: 'btn', type: 'button', onclick: (ev) => { ev.preventDefault(); pop.style.display = pop.style.display === 'none' ? '' : 'none'; } }, t('Auswählen'));
  return h('div', { style: 'position:relative' }, h('div', { class: 'row', style: 'flex-wrap:nowrap;gap:6px' }, input, btn), pop);
}
/* Was darf der Agent? Eingeschaltete Fähigkeiten stehen farbig, ausgeschaltete durchgestrichen und blass (auch die, die Klasse 1 sperrt). */
function abilityBadges(a) {
  const list = a.tools === null || a.tools === undefined ? null : a.tools;
  const has = (...names) => (list === null ? !names[0].startsWith('browser_') : names.some((n) => list.includes(n)));
  const items = [
    ['web', t('Websuche'), has('web_search', 'web_fetch'), false],
    ['monitor', t('Browser'), has('browser_open'), true],
    ['terminal', t('Befehle'), has('run_command'), true],
    ['edit', t('Schreiben'), has('write_file', 'edit_file'), true]];
  return items.map(([ic, name, on, needsWrite]) => {
    const blocked = on && needsWrite && a.permission < 2;
    const state = blocked ? t('{0}: eingeschaltet, aber durch Rechteklasse 1 gesperrt', name) : on ? t('{0}: an', name) : t('{0}: aus', name);
    return h('span', { class: 'badge ab ' + (on && !blocked ? 'on' : 'off'), title: state, 'aria-label': state }, icon(ic));
  });
}
VIEWS.agents = async (main, id) => {
  const page = h('div', { class: 'page' }); main.append(page);
  page.append(...pageHead(t('Agenten'), t('Ein Agent hat einen Namen, ein Modell und eine Rechteklasse. Hier legst du fest, was er darf.')));
  const lm = (await api('GET', '/api/local/models')).models;
  const provName = (a) => (S.config.providers.find((p) => p.id === a.provider) || { name: '?' }).name;
  page.append(h('div', { class: 'grid', style: 'margin-bottom:20px' },
    S.config.agents.map((a) => h('div', { class: 'card agentcard' + (a.id === id ? ' on' : ''), style: 'margin:0', onclick: () => { location.hash = '#/agents/' + a.id; } },
      h('div', { class: 'em' }, a.emoji), h('b', {}, a.name),
      h('span', { class: 'muted small' }, provName(a) + (a.model ? ' · ' + a.model.split(/[\\/]/).pop() : '')),
      h('button', { class: 'cardx', title: t('Agent löschen'), onclick: (ev) => { ev.stopPropagation(); delAgent(a); } }, icon('trash')),
      h('div', { class: 'row', style: 'gap:6px' }, h('span', { class: 'badge p' + a.permission, title: (S.perm_classes.find((p) => p.id === a.permission) || {}).text || '' }, t('Klasse {0}', a.permission)),
        ...abilityBadges(a)))),
    h('div', { class: 'card agentcard', style: 'margin:0;place-content:center;text-align:center', onclick: () => act(async () => {
      const a = await api('POST', '/api/agents', { name: t('Neuer Agent'), provider: 'lokal' }); await refreshState(); location.hash = '#/agents/' + a.id; }) }, h('b', {}, t('+ Neuer Agent')))));
  const a = S.config.agents.find((x) => x.id === id);
  if (!a) return;

  const provSel = h('select', { value: a.provider }, S.config.providers.map((p) => h('option', { value: p.id }, (p.online ? '☁ ' : '') + p.name)));
  const modelBox = h('div'), warnBox = h('div'), visHint = h('span', { class: 'muted small', style: 'display:block' });
  // ----- Bildverständnis: Haken und Meldung richten sich danach, ob beim gewählten Modell die Bild-Datei liegt
  const visCb = h('input', { type: 'checkbox', id: 'f-vision', checked: !!a.vision });
  const mmBox = h('div', { class: 'mmbox', style: 'display:none' });
  let mmRun = 0;
  const checkVision = async (model, changed) => {
    const run = ++mmRun;
    mmBox.style.display = 'none'; mmBox.replaceChildren(); visCb.disabled = false; visHint.style.display = 'block';
    if (!model) return;
    const r = await api('GET', '/api/local/mmproj?model=' + encodeURIComponent(model)).catch(() => null);
    if (!r || run !== mmRun) return;
    const show = (text, ...buttons) => {
      mmBox.replaceChildren(h('span', {}, text), buttons.length ? h('div', { class: 'row', style: 'margin-top:8px' }, buttons) : '');
      mmBox.style.display = ''; visHint.style.display = 'none';      // die Meldung sagt es genauer
    };
    const later = h('button', { class: 'btn small', onclick: () => { mmBox.style.display = 'none'; } }, t('Nicht jetzt'));
    const linkBtn = (url) => h('button', { class: 'btn small', onclick: () => show(t('Adresse zum Kopieren:') + ' ' + url) }, t('Link anzeigen'));
    if (r.state === 'present') { if (changed) visCb.checked = true; return; }
    if (r.state === 'none') { visCb.checked = false; visCb.disabled = true; show(t('Dieses Modell sieht keine Bilder.')); return; }
    if (!S.local) return;
    if (r.state === 'download') {
      show(t('Dieses Modell könnte Bilder verstehen, die Bild-Datei fehlt.'),
        h('button', { class: 'btn small primary', onclick: () => act(async () => { await api('POST', '/api/local/mmproj/get', { model }); show(t('Die Bild-Datei wird geladen. Den Fortschritt zeigt die Karte unten rechts.')); }) }, t('Herunterladen ({0})', gb(r.size))),
        linkBtn(r.url), later);
    } else if (r.state === 'maybe') {
      show(t('Dieses Modell könnte Bilder verstehen, die Bild-Datei fehlt. Welche passt, ist nicht eindeutig.'), r.url ? linkBtn(r.url) : null, later);
    } else if (r.url) {
      show(t('Ob dieses Modell Bilder versteht, ist nicht bekannt.'), linkBtn(r.url), later);
    }
  };
  const drawModel = () => {
    const p = S.config.providers.find((x) => x.id === provSel.value);
    modelBox.replaceChildren(); warnBox.replaceChildren();
    if (p.online) warnBox.append(h('div', { class: 'warnbox' }, t('⚠ Dieser Agent sendet alle Nachrichten, Dateiinhalte und Werkzeugergebnisse an „{0}“ (Internet). Dort können Kosten entstehen, und die Daten verlassen deinen Rechner.', p.name)));
    const lmSel = p.type === 'llama' ? lm.find((m) => m.id === a.model) : null;
    visHint.textContent = p.type === 'llama'
      ? (lmSel ? (lmSel.mmproj ? t('Lokal braucht das Modell eine mmproj-Datei (Bild-Projektor) im selben Ordner: gefunden, sie wird dann automatisch mitgeladen.') : t('Lokal braucht das Modell eine mmproj-Datei (Bild-Projektor) im selben Ordner: bei diesem Modell wurde keine gefunden.')) : t('Lokal braucht das Modell eine mmproj-Datei (Bild-Projektor) im selben Ordner.'))
      : t('Nur einschalten, wenn das gewählte Modell Bilder versteht (zum Beispiel GPT-4o, Claude, Gemini). Sonst meldet der Anbieter einen Fehler.');
    if (p.type === 'llama') modelBox.append(field(t('Modell (lokal)'), h('select', { id: 'f-model', value: a.model }, h('option', { value: '' }, t('– bitte wählen –')),
      lm.map((m) => h('option', { value: m.id }, m.name + ' (' + gb(m.size) + ')'))), lm.length ? t('Wird beim ersten Gebrauch automatisch gestartet.') : t('Noch kein Modell gefunden. Unter „Modelle“ eines herunterladen.')));
    else modelBox.append(field(t('Modell'), h('input', { type: 'text', id: 'f-model', list: 'dl-models', value: a.model }), t('Die Liste lässt sich unter „Modelle → Online“ laden.')),
      h('datalist', { id: 'dl-models' }, p.models.map((m) => h('option', { value: m }))));
    const pickModel = p.type === 'llama' ? modelBox.querySelector('select') : null;
    if (pickModel) pickModel.addEventListener('change', () => checkVision(pickModel.value, true));
    checkVision(p.type === 'llama' ? a.model : '', false);
  };
  provSel.addEventListener('change', () => { a.model = ''; drawModel(); });
  drawModel();
  const v = (n, val, type = 'text', extra = {}) => h('input', { type, id: 'f-' + n, value: val ?? '', ...extra });
  const permBox = h('div', { class: 'perm' }, S.perm_classes.map((c) => h('label', { class: 'p' + c.id, title: c.text },
    h('input', { type: 'radio', name: 'perm', value: c.id, checked: c.id === a.permission }), h('b', {}, c.id + ' · ' + c.name), h('span', { class: 'muted small' }, c.text))));
  const toolBoxes = [];
  const riskBox = h('div', { class: 'warnbox', style: 'display:none' }, t('⚠ Dieser Agent kann ohne Rückfrage Befehle ausführen und ins Internet. Er könnte Daten nach außen senden.'));
  const TOOLTIP = {
    read_file: t('Liest Textdateien aus den freigegebenen Ordnern.'), list_dir: t('Zeigt, welche Dateien und Ordner in einem Ordner liegen.'),
    search_files: t('Durchsucht Textdateien nach einem Suchbegriff.'), show_file: t('Zeigt Bilder und Dokumente direkt im Chat an.'), view_file: t('Der Agent sieht sein Ergebnis als Bild (HTML, PDF, Bild). Braucht Bildverständnis.'),
    use_skill: t('Lädt gespeicherte Skills (Arbeitsabläufe), wenn einer zur Aufgabe passt.'), search_history: t('Durchsucht den ganzen Chatverlauf, auch bereits zusammengefasste Runden.'),
    write_file: t('Legt Dateien an oder überschreibt sie.'), edit_file: t('Ändert gezielt eine Stelle in einer vorhandenen Datei.'),
    save_skill: t('Speichert einen Ablauf als wiederverwendbaren Skill.'),
    run_command: t('Führt Befehle in der Konsole des Rechners aus. Das mächtigste Werkzeug: In Klasse 2 braucht jeder Befehl deine Freigabe.') };
  const kinds = { read: t('Lesen'), write: t('Schreiben'), exec: t('Befehle') };
  const NETHINT = { web_search: t('Darf im Internet suchen. Die Suchbegriffe gehen an den Suchanbieter (siehe „Websuche“).'), web_fetch: t('Darf einzelne Webseiten abrufen und lesen.') };
  const netBox = h('div', { style: 'display:grid;gap:10px;border:1px solid var(--line);border-radius:12px;padding:12px 14px' },
    S.tools.filter((tl) => tl.kind === 'net').map((tl) => {
      const cb = h('input', { type: 'checkbox', checked: a.tools === null || a.tools.includes(tl.name) }); toolBoxes.push([tl.name, cb]);
      return h('label', { class: 'chk', style: 'align-items:flex-start', title: NETHINT[tl.name] || '' }, cb, h('span', {}, h('b', {}, tl.label), h('span', { class: 'muted small', style: 'display:block' }, NETHINT[tl.name] || '')));
    }));
  const toolsBox = h('div', {}, Object.entries(kinds).map(([k, lab]) => h('div', { style: 'margin-bottom:8px' }, h('div', { class: 'small muted', style: 'font-weight:600' }, lab),
    h('div', { class: 'tools' }, S.tools.filter((tl) => tl.kind === k).map((tl) => {
      const cb = h('input', { type: 'checkbox', checked: a.tools === null || a.tools.includes(tl.name) }); toolBoxes.push([tl.name, cb]);
      return h('label', { class: 'chk', title: TOOLTIP[tl.name] || '' }, cb, tl.label);
    })))));
  // ----- Schutz vor Datenabfluss: erlaubte Adressen für Chats mit privaten Daten, Schalter mit Warnung
  const netAllow = h('textarea', { id: 'f-net-allow', rows: 3, style: 'min-height:0', placeholder: t('Eine Adresse pro Zeile') }, (a.net_allow || []).join('\n'));
  const guardOn = h('input', { type: 'checkbox', id: 'f-net-guard', checked: a.net_guard !== false });
  const guardWarn = h('div', { class: 'warnbox', style: 'display:none' }, t('⚠ Der Schutz vor Datenabfluss ist abgeschaltet. Der Agent darf auch nach dem Lesen privater Dateien ohne Rückfrage beliebige Suchanfragen und Adressen ins Internet schicken. Ein manipuliertes Modell oder eine Webseite mit versteckten Anweisungen könnte so Daten nach außen geben.'));
  let guardConfirmed = false;
  const drawGuard = () => { guardWarn.style.display = guardOn.checked ? 'none' : ''; };
  guardOn.addEventListener('change', async () => {
    if (!guardOn.checked && a.net_guard !== false) {
      if (await ask(t('Ohne diesen Schutz kann dieser Agent nach dem Lesen deiner Dateien ohne Rückfrage Daten ins Internet senden, falls ein Text im Chat ihn dazu verleitet. Schalte das nur aus, wenn du dem Agenten und allen Quellen, die er liest, vollständig vertraust.'), t('Ich verstehe das Risiko, Schutz ausschalten'))) guardConfirmed = true;
      else guardOn.checked = true;
    }
    drawGuard();
  });
  drawGuard();
  netBox.append(
    h('label', { class: 'chk', style: 'align-items:flex-start' }, guardOn, h('span', {}, h('b', {}, t('Schutz vor Datenabfluss')),
      h('span', { class: 'muted small', style: 'display:block' }, t('Hat der Agent Dateien gelesen oder Befehle ausgeführt (der Chat enthält dann private Daten), fragt er bei auffälligen Suchanfragen und unbekannten Adressen nach. In reinen Recherche-Chats fragt er nie.')))),
    guardWarn,
    field(t('Erlaubte Internetadressen für Chats mit privaten Daten (eine pro Zeile)'), netAllow, t('Was hier steht, darf der Agent auch in Chats mit privaten Daten abrufen, solange die Adresse schlicht ist (ohne Abfrageparameter, kurz). In Rechteklasse 1 fragt jede Adresse außerhalb der Liste nach. Für Einsteiger leer lassen.')));
  // ----- Browser (eigenes Profil je Agent): ein Schalter für alle Browser-Werkzeuge, erlaubte Adressen, Anmelden
  const brTools = S.tools.filter((tl) => tl.kind === 'browser');
  const brOn = h('input', { type: 'checkbox', id: 'f-br-on', checked: brTools.some((tl) => a.tools && a.tools.includes(tl.name)) });
  // Warnung nur in den Einstellungen: Klasse 3 mit Befehlen und zugleich Internet oder Browser
  const drawRisk = () => {
    const on = (n) => { const b = toolBoxes.find(([k]) => k === n); return !!(b && b[1].checked); };
    const perm3 = (document.querySelector('input[name=perm]:checked') || {}).value === '3';
    riskBox.style.display = perm3 && on('run_command') && (on('web_search') || on('web_fetch') || brOn.checked) ? '' : 'none';
  };
  permBox.addEventListener('change', drawRisk);
  toolBoxes.forEach(([, c]) => c.addEventListener('change', drawRisk));
  brOn.addEventListener('change', drawRisk);
  drawRisk();
  const brAllow = h('textarea', { id: 'f-br-allow', rows: 3, style: 'min-height:0', placeholder: t('Eine Adresse pro Zeile') }, (a.browser_allow || []).join('\n'));
  const brState = h('div', { class: 'small muted' }), brBtns = h('div', { class: 'row', style: 'gap:8px;flex-wrap:wrap;margin-top:8px' });
  const drawBr = async () => {
    let st; try { st = await api('GET', '/api/browser/status'); } catch (e) { brState.textContent = e.message; return; }
    brBtns.replaceChildren();
    if (!st.installed) {
      brState.textContent = t('Playwright ist nicht installiert. Es steuert deinen vorhandenen Edge oder Chrome, ein eigener Browser wird nicht heruntergeladen.');
      brBtns.append(h('button', { class: 'btn small', onclick: () => act(async () => { toast(t('Installiere Playwright …')); await api('POST', '/api/browser/install', {}); toast(t('Playwright ist installiert.')); drawBr(); }) }, t('Playwright installieren (pip)')));
      return;
    }
    if (!st.channel) {
      brState.textContent = st.hint;
      brBtns.append(h('button', { class: 'btn small', onclick: () => drawBr() }, t('Erneut prüfen')));
      return;
    }
    brState.textContent = t('Playwright ist installiert. Browser: {0}.', st.channel === 'msedge' ? 'Microsoft Edge' : st.channel === 'chrome' ? 'Google Chrome' : st.channel);
    brBtns.append(
      h('button', { class: 'btn small', onclick: () => act(async () => { await api('POST', '/api/agents/' + a.id + '/browser/login', {}); BV.show(a.id); toast(t('Browser geöffnet. Melde dich in der Ansicht an und lass den Browser laufen.')); }) }, t('Zum Anmelden öffnen')),
      h('button', { class: 'btn small danger', onclick: async () => { if (await ask(t('Das Browserprofil dieses Agenten löschen? Alle gespeicherten Anmeldungen gehen verloren.'))) act(async () => { await api('POST', '/api/agents/' + a.id + '/browser/reset', {}); toast(t('Browserprofil gelöscht.')); }); } }, t('Profil zurücksetzen')));
  };
  drawBr();
  const brBox = h('div', { style: 'display:grid;gap:10px;border:1px solid var(--line);border-radius:12px;padding:12px 14px' },
    h('label', { class: 'chk', style: 'align-items:flex-start', title: t('Schaltet alle Browser-Werkzeuge dieses Agenten ein oder aus.') }, brOn, h('span', {}, h('b', {}, t('Browser-Werkzeuge einschalten')),
      h('span', { class: 'muted small', style: 'display:block' }, t('Der Agent bekommt einen eigenen Browser mit eigenem Profil: Seiten öffnen, lesen, klicken und eingeben. Nur in Rechteklasse 2 und 3. In Klasse 2 fragt jeder Klick und jede Eingabe nach.')))),
    field(t('Erlaubte Adressen (eine pro Zeile, ohne Rückfrage)'), brAllow, t('Rechnername ohne https://, Unteradressen sind eingeschlossen. Alles andere fragt vor dem Öffnen nach. Seitenwechsel auf nicht erlaubte Adressen werden blockiert. Für eine Anmeldung über einen anderen Server (zum Beispiel SSO) muss auch dieser Server in der Liste stehen.')),
    brState, brBtns);
  // ----- Sandbox für Befehle (standardmäßig aus)
  const sbState = S.sandbox || { ok: false, reason: '' };
  const sbOn = h('input', { type: 'checkbox', id: 'f-sandbox', checked: !!a.sandbox, disabled: !sbState.ok && !a.sandbox });
  const sbNet = h('input', { type: 'checkbox', id: 'f-sandbox-net', checked: !!a.sandbox_net });
  const sbNetRow = h('label', { class: 'chk' }, sbNet, t('Internet in der Sandbox erlauben'));
  const sbDirs = h('div', { class: 'muted small' }, t('Zugriff auf: {0}', [a.workspace || t('Standard-Arbeitsordner'), ...(a.extra_dirs || [])].join(', ')));
  const drawSb = () => { sbDirs.style.display = sbOn.checked ? '' : 'none'; sbNetRow.style.display = sbOn.checked && sbState.net ? '' : 'none'; };
  sbOn.addEventListener('change', drawSb);
  drawSb();
  // Klasse 3 ohne Sandbox: Warnung als Fenster, erst nach Bestätigung gilt die Auswahl. Abbrechen stellt den alten Stand her.
  const permRadio = (v) => permBox.querySelector('input[value="' + v + '"]');
  const warn3 = (offerSandbox, ok) => {
    const box = h('input', { type: 'checkbox', checked: true });
    return dialog((close) => [
      h('h2', {}, t('Ohne Rückfragen arbeiten?')),
      h('p', {}, t('„{0}“ führt Befehle dann selbstständig aus.', $('f-name').value)),
      h('div', { class: 'dangerbox', style: 'margin-bottom:10px' }, '⚠ ' + t('Achtung, Klasse 3: Der Agent arbeitet ohne Rückfrage. Skripte und Programme kann die Prüfung nicht durchschauen, sie können auch außerhalb des Arbeitsordners Dateien löschen oder überschreiben. Schutz bietet nur die Sandbox.')),
      offerSandbox ? h('label', { class: 'chk', style: 'align-items:flex-start' }, box, h('span', {}, h('b', {}, t('In der Sandbox ausführen (empfohlen)')),
        h('span', { class: 'muted small', style: 'display:block' }, t('Befehle und Dateizugriffe bleiben im Arbeitsordner. Befehle haben kein Internet.')))) : null,
      h('div', { class: 'row', style: 'justify-content:flex-end;gap:8px;margin-top:14px' },
        h('button', { class: 'btn', onclick: () => close(null) }, t('Abbrechen')),
        h('button', { class: 'btn primary danger', onclick: () => close({ sandbox: offerSandbox && box.checked }) }, ok))]);
  };
  let perm = a.permission;
  permBox.addEventListener('change', async () => {
    const next = +permBox.querySelector('input:checked').value;
    if (next === 3 && perm !== 3 && !sbOn.checked) {
      const go = await warn3(sbState.ok, t('Klasse 3 einschalten'));
      if (!go) { permRadio(perm).checked = true; drawRisk(); return; }
      if (go.sandbox) { sbOn.checked = true; drawSb(); }
    }
    perm = next;
  });
  sbOn.addEventListener('change', async () => {
    if (sbOn.checked || perm !== 3) return;
    if (!await warn3(false, t('Sandbox ausschalten'))) { sbOn.checked = true; drawSb(); }
  });
  const sbBox = h('div', { id: 'sandbox-box', style: 'display:grid;gap:8px;border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin-top:12px' },
    h('label', { class: 'chk', style: 'align-items:flex-start' }, sbOn, h('span', {}, h('b', {}, t('Sandbox')),
      h('span', { class: 'muted small', style: 'display:block' }, t('Befehle und Datei-Werkzeuge sehen nur den Arbeitsordner und die zusätzlichen Ordner. Befehle haben ohne Freigabe kein Internet. Braucht der Agent mehr, fragt er jedes Mal nach.')))),
    sbNetRow, sbDirs,
    sbState.ok && !sbState.net ? h('div', { class: 'muted small' }, sbState.net_reason) : null,
    sbState.ok ? null : h('div', { class: 'warnbox', style: 'margin-top:0' }, sbState.reason + ' ' + (a.sandbox ? t('Solange die Sandbox eingeschaltet ist, führt der Agent hier keine Befehle aus.') : t('Befehle laufen auf diesem Rechner ohne Sandbox.'))));
  const save = () => act(async () => {
    const names = toolBoxes.filter(([, c]) => c.checked).map(([n]) => n);
    if (brOn.checked) names.push(...brTools.map((tl) => tl.name));
    const tRaw = $('f-temp').value.trim().replace(',', '.');
    if (tRaw !== '' && !(Number(tRaw) >= 0 && Number(tRaw) <= 2)) throw new Error(t('Die Temperatur muss zwischen 0 und 2 liegen (zum Beispiel 0,7) oder leer sein.'));
    const saved = await api('PUT', '/api/agents/' + a.id, {
      name: $('f-name').value, emoji: $('f-emoji').value, provider: provSel.value, model: $('f-model').value,
      permission: +document.querySelector('input[name=perm]:checked').value, thinking: $('f-thinking').value,
      temperature: tRaw, vision: $('f-vision').checked, context: $('f-context').value, max_steps: $('f-steps').value,
      auto_summary: document.getElementById('f-auto') ? document.getElementById('f-auto').checked : true,
      workspace: $('f-ws').value, extra_dirs: $('f-extra').value.split('\n'), tools: names, browser_allow: brAllow.value.split('\n'),
      sandbox: sbOn.checked, sandbox_net: sbNet.checked,
      net_allow: netAllow.value.split('\n'), net_guard: guardOn.checked, net_guard_confirm: guardConfirmed || undefined,
      system_prompt: $('f-prompt').value });
    if ((saved.temperature ?? '') !== (tRaw === '' ? '' : Number(tRaw))) throw new Error(t('Die Temperatur wurde nicht gespeichert (Server meldet {0}).', saved.temperature ?? t('leer')));
    toast(saved.temperature != null ? t('Gespeichert (Temperatur {0})', num(saved.temperature)) : t('Gespeichert')); await reload();
  });
  // Gliederung in aufklappbare Teile: oben steht die Zusammenfassung, Details erst nach dem Aufklappen
  const permName = ((S.perm_classes.find((x) => x.id === a.permission) || {}).name) || '';
  const behSum = t('Max. Schritte je Auftrag') + ': ' + (a.max_steps || '');
  const netSum = S.tools.filter((tl) => tl.kind === 'net' && (a.tools === null || a.tools.includes(tl.name))).map((tl) => tl.label).join(', ') || t('aus');
  const netSumWarn = a.net_guard === false ? ' · ⚠ ' + t('Schutz vor Datenabfluss aus') : '';
  const plain = S.tools.filter((tl) => ['read', 'write', 'exec'].includes(tl.kind));
  const toolSum = plain.filter((tl) => a.tools === null || a.tools.includes(tl.name)).length + ' / ' + plain.length;
  const sec = (key, icon, title, desc, summary, ...kids) => asec(key, icon, title, desc, summary, kids);
  page.append(h('div', { class: 'card' },
    h('div', { class: 'row sp' }, h('h2', {}, a.emoji + ' ' + t('{0} bearbeiten', a.name)),
      h('button', { class: 'btn small', title: t('Schließen'), onclick: () => { location.hash = '#/agents'; } }, t('✕ Schließen'))),
    h('div', { class: 'grid2' }, field(t('Name'), v('name', a.name)), field(t('Symbol'), emojiField(a.emoji)), field(t('Anbieter'), provSel), modelBox), warnBox,
    notebookBox(a),
    sec('perm', 'shield', t('Rechteklasse'), t('Legt fest, was der Agent ohne Rückfrage tun darf.'), permName, permBox,
      riskBox, sbBox,
      h('p', { class: 'muted small' }, t('Bei Fernzugriff wird Klasse 3 wie Klasse 2 behandelt, solange das in den Einstellungen so gewählt ist.'))),
    sec('beh', 'gauge', t('Verhalten'), t('Denktiefe, Temperatur, Kontextgröße und Schrittgrenze.'), behSum,
    h('div', { class: 'grid2' },
      field(t('Denken'), h('select', { id: 'f-thinking', value: a.thinking }, [['off', t('Aus (schnell)')], ['low', t('Wenig')], ['default', t('Normal')], ['high', t('Viel')]].map(([k, lab]) => h('option', { value: k }, lab)))),
      field(t('Temperatur'), v('temp', a.temperature, 'number', { step: '0.05', min: '0', max: '2', placeholder: t('Standard des Modells (bei lokalen Modellen 0,7)') })),
      field(t('Kontextgröße (Token)'), v('context', a.context, 'number', { min: '2048' }), t('Bei lokalen Modellen gilt der Wert aus den Modell-Einstellungen.')),
      field(t('Max. Schritte je Auftrag'), v('steps', a.max_steps, 'number', { min: '1', max: '200' }))),
    h('label', { class: 'chk', title: t('Nur einschalten, wenn das Modell Bilder versteht.'), style: 'margin-top:12px;align-items:flex-start' }, visCb,
      h('span', {}, h('b', {}, t('Bildverständnis')), h('span', { class: 'muted small', style: 'display:block' }, t('Angehängte Bilder und eingefügte Screenshots werden an das Modell gesendet.')), visHint)), mmBox,
    h('label', { class: 'chk', title: t('Spart Platz im Kontext: Ältere Runden werden kurz zusammengefasst und bleiben im Chat durchsuchbar.'), style: 'margin-top:12px' }, h('input', { type: 'checkbox', id: 'f-auto', checked: a.auto_summary !== false }),
      t('Bei vollem Kontext ältere Runden automatisch zusammenfassen und auslagern (bleiben im Chat durchsuchbar)'))),
    sec('files', 'folder', t('Dateizugriff'), t('Auf welche Ordner und Dateien der Agent zugreifen darf.'), a.workspace || t('Standard-Arbeitsordner'),
    h('div', { class: 'grid2' }, field(t('Arbeitsordner'), v('ws', a.workspace, 'text', { placeholder: t('Standard: Benutzerordner\\LacunaAgent\\Arbeitsordner') })),
      field(t('Weitere freigegebene Ordner und Dateien (einer pro Zeile)'), h('textarea', { id: 'f-extra', rows: 3, style: 'min-height:0' }, a.extra_dirs.join('\n')), t('Hier erscheinen auch Dateien, die du im Chat mit der Büroklammer anhängst. Zeile löschen, um die Freigabe zu entziehen.'))),
    h('p', { class: 'muted small' }, t('In Klasse 1 und 2 sind Dateizugriffe auf diese Ordner begrenzt. Klasse 3 darf ohne Sandbox überall lesen, Schreiben außerhalb und Systempfade fragen nach.'))),
    sec('net', 'web', t('Internet'), t('Ob der Agent im Web suchen und Seiten abrufen darf.'), netSum + netSumWarn, netBox),
    sec('br', 'monitor', t('Browser'), t('Eigener Browser mit eigenem Profil für Seiten, auf denen man klicken und sich anmelden muss.'), brOn.checked ? t('an') : t('aus'), brBox),
    sec('tools', 'toolbox', t('Weitere Werkzeuge'), t('Einzelne Werkzeuge zum Lesen, Schreiben und für Befehle ein- oder ausschalten.'), toolSum, toolsBox),
    sec('prompt', 'prompt', t('Systemprompt'), t('Die Grundanweisung, die der Agent in jedem Chat bekommt.'), (a.system_prompt || '').replace(/\s+/g, ' ').slice(0, 70),
      h('textarea', { id: 'f-prompt', rows: 6 }, a.system_prompt)),
    h('div', { class: 'row', style: 'margin-top:16px' },
      h('button', { class: 'btn primary', onclick: save }, t('Speichern')),
      h('button', { class: 'btn', onclick: () => act(() => newChat(a.id)) }, t('Chat starten')),
      h('button', { class: 'btn', onclick: () => { location.hash = '#/agents'; } }, t('Schließen')),
      h('span', { class: 'grow', style: 'flex:1' }),
      h('button', { class: 'btn danger', onclick: () => delAgent(a) }, t('Agent löschen')))));
};

/* Lacuna-Notes-Notizbücher mit einem Klick freigeben. Wirkt sofort, ohne „Speichern“. */
function notebookBox(a) {
  const box = h('div', { id: 'notebook-box', style: 'display:none;gap:10px;border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin-top:12px' });
  const same = (x, y) => x.replace(/^["']|["']$/g, '').replace(/[\\/]+$/, '').toLowerCase() === y.replace(/[\\/]+$/, '').toLowerCase();
  const draw = (st) => {
    const rows = st.notebooks.map((nb) => {
      const on = (a.extra_dirs || []).some((d) => same(d, nb.path));
      const toggle = () => act(async () => {
        const dirs = (a.extra_dirs || []).filter((d) => !same(d, nb.path));
        if (!on) dirs.push(nb.path);
        const saved = await api('PUT', '/api/agents/' + a.id, { extra_dirs: dirs });
        a.extra_dirs = saved.extra_dirs;
        const area = $('f-extra'); if (area) area.value = a.extra_dirs.join('\n');
        toast(on ? t('Freigabe von „{0}“ beendet', nb.name) : t('„{0}“ ist freigegeben', nb.name));
        draw(st);
      });
      return h('div', { class: 'row sp', style: 'gap:12px;align-items:flex-start' },
        h('span', {}, h('b', {}, nb.name), h('span', { class: 'muted small', style: 'display:block;word-break:break-all' }, nb.path),
          nb.cloud ? h('span', { class: 'muted small', style: 'display:block' }, t('Liegt in „{0}“: Änderungen werden auf deine anderen Geräte übertragen.', nb.cloud)) : null),
        h('button', { class: on ? 'btn small' : 'btn small primary', onclick: toggle }, on ? t('Freigabe beenden') : t('Freigeben')));
    });
    box.replaceChildren(...[h('b', {}, t('Notizbücher von Lacuna Notes')),
      h('span', { class: 'muted small' }, t('Ein freigegebenes Notizbuch kann der Agent lesen und beschreiben. Schreib ihm danach einfach, was er darin tun soll.')),
      ...rows,
      rows.length ? null : h('span', { class: 'muted small' }, t('Noch kein Notizbuch gefunden. Öffne es einmal in Lacuna Notes und komm dann hierher zurück.')),
      a.permission === 1 ? h('span', { class: 'muted small' }, t('Dieser Agent darf nur lesen (Rechteklasse 1). Zum Schreiben wähle unter „Rechteklasse“ eine höhere.'))
        : a.permission === 2 ? h('span', { class: 'muted small' }, t('Vor jeder Änderung fragt der Agent. Mit „Immer erlauben“ läuft der Rest des Chats ohne Rückfrage durch.')) : null].filter(Boolean));
    box.style.display = 'grid';
  };
  api('GET', '/api/notebooks').then((st) => { if (st.installed) draw(st); }).catch(() => {});
  return box;
}
