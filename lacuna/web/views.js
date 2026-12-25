'use strict';
/* Lacuna Agent: Bausteine, die mehrere Seiten benutzen. Die Seiten selbst stehen in view_*.js. */

const OPEN_PANELS = {};          // welche Bereiche aufgeklappt sind, bleibt beim Neuzeichnen erhalten
/* Aufklappbarer Teil: Symbol, Titel mit Beschreibung, rechts die aktuelle Einstellung in Kurzform */
function asec(key, ic, title, desc, summary, kids) {
  const d = h('details', { class: 'asec', open: !!OPEN_PANELS['ag:' + key] },
    h('summary', { title: desc }, h('span', { class: 'aic' }, icon(ic)), h('span', { class: 'atx' }, h('b', {}, title), h('span', { class: 'adesc' }, desc)),
      summary ? h('span', { class: 'asum' }, summary) : null), h('div', { class: 'abody' }, kids));
  d.addEventListener('toggle', () => { OPEN_PANELS['ag:' + key] = d.open; });
  return d;
}
const pageHead = (title, sub) => [h('h1', {}, title), h('p', { class: 'sub' }, sub)];
const reload = async () => { await refreshState(); await render(); };
