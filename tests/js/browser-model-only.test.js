// tests/js/browser-model-only.test.js
// Runs browse/index.html's own scripts, start to finish, in a VM with a stand-in document (every element is
// a recording stub: no layout, no real DOM) and a fetch that serves a folder of JSON files. It checks what
// the page asks for, which tabs it offers and what the Data model tab says; it cannot check how it looks.
const test = require('node:test'); const assert = require('node:assert/strict');
const fs = require('node:fs'); const path = require('node:path'); const vm = require('node:vm');
const HTML = fs.readFileSync(path.join(__dirname, '..', '..', 'browse', 'index.html'), 'utf8');
const SCRIPTS = [...HTML.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);

const dmDoc = {
  ca: null, ca_id: 'LAWIN', ca_name: 'LAWIN', dir: 'LAWIN', default_language: 'en',
  languages: [{ code: 'en', default: true, missing: 0 }], files: { datamodel: 'datamodel.xml' },
  attributes: { colour: { key: 'colour', type: 'LIST', label: 'Colour', options: [] } },
  categories: [{ key: 'animals', hkey: 'animals', label: 'Animals', active: true, multiple: true, attributes: [{ key: 'colour', active: true }], children: [] }],
  configurable_models: [{ uuid: 'm1', label: 'Sightings', file: 'configurable_model_m1.xml', nodes: [] }],
};
const modelMeta = { model_only: true, data_format: 2, generated: '', db_version: null, cas: [{ u: null, id: 'LAWIN', n: 'LAWIN' }], patrols: 0, waypoints: 0, observations: 0, employees: 0 };

// an element that records what is written to it and answers any call or property with another stub
function makeDom(log) {
  const registry = new Map();
  const stub = store => new Proxy(function () {}, {
    get(t, k) {
      if (k === Symbol.toPrimitive) return () => '';
      if (k === 'then') return undefined;
      if (k === 'insertAdjacentHTML') return (pos, h) => log.html.push(String(h));
      if (k in store) return store[k];
      return (store[k] = stub({}));
    },
    set(t, k, v) { store[k] = v; if (k === 'innerHTML' || k === 'textContent') log.html.push(String(v)); return true; },
    apply() { return stub({}); },
  });
  const byKey = k => registry.get(k) || (registry.set(k, stub({})), registry.get(k));
  const doc = { querySelector: s => byKey(s), querySelectorAll: () => [], getElementById: s => byKey('#' + s), createElement: () => stub({}),
    addEventListener() {}, documentElement: stub({ getAttribute: () => 'open', setAttribute() {}, removeAttribute() {} }), body: stub({}) };
  return { doc, el: s => byKey(s) };
}

async function run(files, hash, stored = {}) {
  const log = { html: [], fetched: [] };
  const { doc, el } = makeDom(log);
  const ls = new Map(Object.entries(stored));   // what localStorage held before the page opened
  const history = { state: null, replaceState(s) { history.state = s; }, pushState(s) { history.state = s; } };
  const ctx = {
    console, document: doc, history, navigator: { languages: ['en'] }, Option: function () {}, requestAnimationFrame() {},
    window: { innerWidth: 1200, addEventListener() {}, open() {} }, addEventListener() {},
    location: { pathname: '/browse/index.html', hash: hash || '' },
    localStorage: { getItem: k => (ls.has(k) ? ls.get(k) : null), setItem: (k, v) => ls.set(k, String(v)) },
    fetch: async url => {
      log.fetched.push(url);
      const name = String(url).replace(/^data\//, '').replace(/\.json$/, '');
      return name in files ? { ok: true, status: 200, json: async () => files[name] } : { ok: false, status: 404, json: async () => { throw new Error('404'); } };
    },
  };
  ctx.globalThis = ctx;
  vm.createContext(ctx);
  SCRIPTS.forEach((s, i) => vm.runInContext(s.replace(/\nboot\(\);\s*$/, '\nglobalThis.__boot = boot();\n'), ctx, { filename: 'index.html#' + i }));
  await ctx.__boot;
  return { ctx, log, history, el, tab: () => vm.runInContext('TAB', ctx), offered: () => Array.from(vm.runInContext('offeredTabs()', ctx)),
    stored: k => ls.get(k) };
}

test('a model dataset starts on the two files alone and draws the Data model tab', async () => {
  const r = await run({ meta: [modelMeta], datamodel: [dmDoc] });
  assert.deepEqual(r.log.fetched, ['data/meta.json', 'data/datamodel.json']);
  assert.deepEqual(r.offered(), ['datamodel']);
  assert.equal(r.tab(), 'datamodel');
  assert.equal(r.history.state.tab, 'datamodel');
  assert.ok(!r.log.html.some(h => h.includes('Could not load data')), 'no start-up failure');
  const drawn = r.log.html.join('\n');
  assert.match(drawn, /LAWIN <span class="tiny">1 categories · 1 attributes · 1 configurable models/);
  assert.match(drawn, /href="export\/LAWIN\/datamodel\.xml"/);
  assert.match(drawn, /href="export\/LAWIN\/configurable_model_m1\.xml"/);
});

test('a model dataset lists the Data model view alone in the sidebar', async () => {
  const r = await run({ meta: [modelMeta], datamodel: [dmDoc] });
  const rail = String(r.el('#rail').innerHTML);
  assert.deepEqual([...rail.matchAll(/data-nav="data:(\w+)"/g)].map(m => m[1]), ['datamodel']);
  assert.match(rail, /id="railFilter"/, 'the conservation area filter keeps its slot');
});

test('a hash or a stored tab that names another tab falls back to the Data model tab', async () => {
  for (const hash of ['#patrols', '#overview', '#patrols/patrol/abc', '#nonsense']) {
    const r = await run({ meta: [modelMeta], datamodel: [dmDoc] }, hash);
    assert.equal(r.tab(), 'datamodel', hash);
    assert.equal(r.history.state.tab, 'datamodel', hash);
  }
  const r = await run({ meta: [modelMeta], datamodel: [dmDoc] }, '#datamodel');
  assert.equal(r.tab(), 'datamodel');
});

test('a model dataset leaves the stored tab as it found it, so the next backup opens where the last one was left', async () => {
  const r = await run({ meta: [modelMeta], datamodel: [dmDoc] }, '', { tab: 'patrols' });
  assert.equal(r.tab(), 'datamodel');
  assert.equal(r.stored('tab'), 'patrols');
  const none = await run({ meta: [modelMeta], datamodel: [dmDoc] });
  assert.equal(none.stored('tab'), undefined, 'nothing was stored');
});

test('a model dataset whose datamodel file is missing says so, and asks for nothing else', async () => {
  const r = await run({ meta: [modelMeta] });
  assert.deepEqual(r.log.fetched, ['data/meta.json', 'data/datamodel.json']);
  assert.ok(r.log.html.some(h => h.includes('Could not load data: datamodel: HTTP 404')));
});

test('a backup dataset asks for what it asked for, offers every tab, and opens on the Summary', async () => {
  const meta = { data_format: 2, generated: 'x', db_version: '7.5', cas: [{ u: 'ca1', id: 'A', n: 'A' }], patrols: 0, waypoints: 0, observations: 0, employees: 0 };
  const files = { meta: [meta], categories: [], patrols: [], boundaries: [], employees: [], attachments: [], waypoints: [], observations: [], datamodel: [dmDoc] };
  const r = await run(files);
  assert.deepEqual(r.log.fetched.slice(0, 7), ['data/meta.json', 'data/categories.json', 'data/patrols.json', 'data/boundaries.json', 'data/employees.json', 'data/attachments.json', 'data/observation_attachments.json']);
  assert.ok(r.log.fetched.includes('data/waypoints.json') && r.log.fetched.includes('data/observations.json'));
  assert.deepEqual(r.offered(), ['overview', 'patrols', 'rangers', 'map', 'observations', 'datamodel', 'profiles', 'schema']);
  assert.equal(r.tab(), 'overview');
  const rail = String(r.el('#rail').innerHTML);
  assert.equal([...rail.matchAll(/data-nav="data:(\w+)"/g)].length, 8);
  assert.ok(!r.log.html.some(h => h.includes('Could not load data')));
});

test('a backup dataset still honours a hash for any tab', async () => {
  const meta = { data_format: 2, generated: 'x', db_version: '7.5', cas: [], patrols: 0, waypoints: 0, observations: 0, employees: 0 };
  const r = await run({ meta: [meta], categories: [], patrols: [], boundaries: [], employees: [], attachments: [], waypoints: [], observations: [] }, '#datamodel');
  assert.equal(r.tab(), 'datamodel');
});
