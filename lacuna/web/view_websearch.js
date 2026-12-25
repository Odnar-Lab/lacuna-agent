'use strict';
/* Lacuna Agent: Seite „Websuche“ */

/* ================= Websuche ================= */
VIEWS.web = async (main) => {
  const page = h('div', { class: 'page' }); main.append(page);
  page.append(...pageHead(t('Websuche'), t('Mit diesen Einstellungen suchen Agenten im Internet. Dabei verlassen Suchbegriffe deinen Rechner.')));
  const w = S.config.websearch, P = S.websearch_providers;
  const prov = h('select', { id: 'w-prov', value: w.provider }, Object.entries(P).map(([k, v]) => h('option', { value: k }, v.label)));
  const box = h('div');
  const draw = () => {
    const d = P[prov.value]; box.replaceChildren();
    if (d.url) box.append(field(t('SearXNG-Adresse'), h('input', { type: 'text', id: 'w-url', value: w.searxng_url, placeholder: 'http://localhost:8888' }), t('Eine eigene Instanz schützt deine Suchanfragen am besten.')));
    if (d.key) box.append(field(t('API-Schlüssel'), h('input', { type: 'password', id: 'w-key', placeholder: w.has_key ? t('•••••• (gespeichert)') : t('Schlüssel'), autocomplete: 'off' })));
    if (d.cx) box.append(field(t('Suchmaschinen-ID (cx)'), h('input', { type: 'text', id: 'w-cx', value: w.google_cx || '' }),
      t('Beides legst du bei Google in der „Programmable Search Engine“ an (programmablesearchengine.google.com). Kostenlos sind etwa 100 Anfragen pro Tag. Ob Google die Schnittstelle für neue Konten noch freigibt, bitte dort prüfen.')));
    if (prov.value === 'brave') box.append(h('p', { class: 'muted small' }, h('span', {}, t('Schlüssel erstellen: ')), h('a', { href: 'https://brave.com/search/api/', target: '_blank', rel: 'noopener noreferrer' }, 'brave.com/search/api'),
      t(' (kostenpflichtiger Tarif, eine Kreditkarte ist nötig). Bis ein Schlüssel eingetragen ist, nutzt Lacuna Agent ersatzweise die kostenlose Suche.')));
    if (prov.value === 'duckduckgo') box.append(h('p', { class: 'muted small' }, t('Ohne Schlüssel und ohne Kosten: Lacuna Agent probiert DuckDuckGo, dann Bing und zuletzt Wikipedia. Ausgefallene Quellen werden 5 Minuten übersprungen. Für zuverlässigere Treffer gibt es Tavily mit kostenlosem Tarif (1.000 Anfragen im Monat, keine Kreditkarte nötig).')));
  };
  prov.addEventListener('change', draw); draw();
  const out = h('pre', { class: 'log', style: 'display:none' });
  page.append(h('div', { class: 'card' },
    h('div', { class: 'grid2' }, field(t('Suchanbieter'), prov), box,
      field(t('Treffer pro Suche'), h('input', { type: 'number', id: 'w-max', value: w.max_results, min: '1', max: '15' })),
      field(t('Zeichen pro abgerufener Seite'), h('input', { type: 'number', id: 'w-chars', value: w.fetch_chars, min: '1000', max: '50000', step: '1000' }), t('Weniger spart Kontext bei kleinen Modellen.'))),
    h('div', { style: 'height:10px' }),
    field(t('Gesperrte Seiten (eine Domain pro Zeile)'), h('textarea', { id: 'w-block', rows: 3, style: 'min-height:0' }, w.blocklist.join('\n'))),
    h('div', { style: 'margin-top:10px' }, check(t('Heutiges Datum in die Ergebnisse schreiben (hilft bei aktuellen Fragen)'), w.add_date, null)),
    h('div', { class: 'row', style: 'margin-top:12px' },
      h('button', { class: 'btn primary', onclick: () => act(async () => {
        await api('PUT', '/api/websearch', { provider: prov.value, searxng_url: $('w-url') ? $('w-url').value : undefined, google_cx: $('w-cx') ? $('w-cx').value : undefined,api_key: $('w-key') ? $('w-key').value : undefined,
          max_results: $('w-max').value, fetch_chars: $('w-chars').value, blocklist: $('w-block').value, add_date: main.querySelector('.chk input').checked });
        toast(t('Gespeichert')); await reload(); }) }, t('Speichern')),
      h('button', { class: 'btn', onclick: () => act(async () => { out.style.display = ''; out.textContent = t('Suche läuft …'); const r = await api('POST', '/api/websearch/test', { query: 'Python Dokumentation' }); out.textContent = r.ok ? r.text : t('Fehler: {0}', r.text); }) }, t('Testsuche (Speichern zuerst)'))), out));
};
