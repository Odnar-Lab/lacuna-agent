'use strict';
/* Lacuna Agent: Seite „Skills“ */

/* ================= Skills ================= */
VIEWS.skills = async (main, slug) => {
  const page = h('div', { class: 'page' }); main.append(page);
  page.append(...pageHead(t('Skills'), t('Gespeicherte Arbeitsabläufe. Im Chat startest du sie mit /name. Agenten laden sie auch selbst, wenn eine passt.')));
  const list = (await api('GET', '/api/skills')).skills; S.skills = list;
  const cur = slug && slug !== 'neu' ? await api('GET', '/api/skills/' + slug).catch(() => null) : null;
  const skillBox = h('div', { class: slug ? '' : 'skgrid' });
  const drawSkills = (q = '') => {
    const f = q.trim().toLowerCase();
    const sel = list.filter((s) => !f || (s.name + ' ' + s.slug + ' ' + (s.description || '')).toLowerCase().includes(f));
    skillBox.replaceChildren(...(sel.length ? sel.map((s) => h('div', { class: 'chatitem sk' + (s.slug === slug ? ' on' : ''), title: s.description || '', onclick: () => { location.hash = '#/skills/' + s.slug; } },
      h('span', {}, skillIcon()), h('span', { class: 't' }, s.name, s.description ? h('span', { class: 'muted small sdesc' }, s.description) : null))) : [h('p', { class: 'muted small' }, list.length ? t('Keine Treffer.') : t('Noch keine Skills. Lege einen an oder lass einen Agenten nach getaner Arbeit „Als Skill speichern“.'))]));
  };
  drawSkills();
  const left = h('div', { style: slug ? 'min-width:220px;max-width:300px;flex:0 0 280px' : 'flex:1 1 100%' },
    h('div', { class: 'row', style: 'margin-bottom:10px' },
      h('button', { class: 'btn primary', onclick: () => { location.hash = '#/skills/neu'; } }, t('+ Neu')),
      h('label', { class: 'btn' }, t('Importieren'), h('input', { type: 'file', accept: '.md,text/markdown,text/plain', style: 'display:none', onchange: (ev) => {
        const f = ev.target.files[0]; if (!f) return;
        const rd = new FileReader(); rd.onload = () => act(async () => { const s = await api('POST', '/api/skills/import', { text: String(rd.result) }); toast(t('Importiert: {0}', s.name)); await refreshState(); location.hash = '#/skills/' + s.slug; }); rd.readAsText(f); } }))),
    list.length > 5 ? h('input', { type: 'text', class: 'skq', placeholder: t('Skills suchen …'), style: 'margin-bottom:8px', oninput: (ev) => drawSkills(ev.target.value) }) : null,
    skillBox);
  const right = h('div', { style: 'flex:1;min-width:280px' });
  if (slug) {
    right.append(h('div', { class: 'card' },
      h('div', { class: 'row', style: 'justify-content:flex-end;margin-bottom:6px' }, h('button', { class: 'btn small', onclick: () => { location.hash = '#/skills'; } }, t('✕ Schließen'))),
      field(t('Name'), h('input', { type: 'text', id: 's-name', value: cur ? cur.name : '' })),
      h('div', { style: 'height:10px' }),
      field(t('Wann nutzen? (eine Zeile, sieht der Agent immer)'), h('input', { type: 'text', id: 's-desc', value: cur ? cur.description : '' })),
      h('div', { style: 'height:10px' }),
      field(t('Anleitung (Markdown, Schritte für den Agenten)'), h('textarea', { id: 's-body', rows: 16 }, cur ? cur.body : '')),
      h('div', { class: 'row', style: 'margin-top:12px' },
        h('button', { class: 'btn primary', onclick: () => act(async () => {
          const s = await api('POST', '/api/skills', { name: $('s-name').value, description: $('s-desc').value, body: $('s-body').value, slug: cur ? cur.slug : '' });
          toast(t('Gespeichert')); await refreshState(); location.hash = '#/skills/' + s.slug; if (cur) render(); }) }, t('Speichern')),
        h('button', { class: 'btn', onclick: () => { location.hash = '#/skills'; } }, t('Schließen')),
        cur ? h('a', { class: 'btn', href: '/api/skills/' + cur.slug + '/export', download: '' }, t('Exportieren')) : null,
        cur ? h('span', { class: 'muted small' }, t('Aufruf: /{0}', cur.slug)) : null,
        h('span', { style: 'flex:1' }),
        cur ? h('button', { class: 'btn danger', onclick: async () => { if (await ask(t('Skill „{0}“ löschen?', cur.name))) act(async () => { await api('DELETE', '/api/skills/' + cur.slug); await refreshState(); location.hash = '#/skills'; }); } }, t('Löschen')) : null)));
  } else right.append(h('p', { class: 'muted small' }, t('Wähle einen Skill oder lege einen neuen an. Die Dateien liegen im offenen SKILL.md-Format und lassen sich teilen.')));
  page.append(h('div', { class: 'row', style: 'align-items:flex-start;flex-wrap:' + (slug ? 'nowrap' : 'wrap') }, left, slug ? right : null));
  if (!slug) page.append(right);
};
