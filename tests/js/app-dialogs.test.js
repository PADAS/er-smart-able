// tests/js/app-dialogs.test.js
// Runs web/static/app.js's own dialog code (loadDialog, uploadDialog, reuploadDialog) in a VM, with i18n.js,
// nav.js, zipstore.js and pages.js before it, as the page loads them. The document is a stand-in that answers
// from the HTML the dialog actually rendered: a lookup by id finds an element only when that id is in the
// dialog's body (or is one of the page's own fixed elements), and is null otherwise, as in a browser. So a
// handler bound to a control one kind of dataset does not render fails here as it would on the page.
// The network is a stub `api`; the file upload itself (XMLHttpRequest) is a stub `sendFile`.
const test = require('node:test'); const assert = require('node:assert/strict');
const fs = require('node:fs'); const path = require('node:path'); const vm = require('node:vm');
const STATIC = path.join(__dirname, '..', '..', 'web', 'static');
const read = f => fs.readFileSync(path.join(STATIC, f), 'utf8');

// the page's own elements (web/templates/index.html), there whatever dialog is open
const FIXED = ['modal', 'modalTitle', 'modalBody', 'modalFoot', 'modalClose', 'languages', 'help', 'helpBody', 'page', 'rail'];

function makeDom() {
  const els = new Map();
  // the dialog's body, and what the dialog has since rendered into the elements inside it (the other models' rows)
  const dom = { checked: 'backup', body: () => ((els.get('#modalBody') || {}).innerHTML || '') + [...els].filter(([k]) => k !== '#modalBody' && !FIXED.includes(k.slice(1))).map(([, e]) => e.innerHTML || '').join('') };
  // a select's value: its selected option, else its first; an option's value is its value attribute, else its text
  const optionValue = html => {
    const m = /<option([^>]*\bselected\b[^>]*)>([^<]*)/.exec(html) || /<option([^>]*)>([^<]*)/.exec(html);
    if (!m) return '';
    const v = /value="([^"]*)"/.exec(m[1]);
    return v ? v[1] : m[2];
  };
  const initialValue = id => {
    const body = dom.body();
    const sel = new RegExp('<select id="' + id + '"[^>]*>([\\s\\S]*?)</select>').exec(body);
    if (sel) return optionValue(sel[1]);
    const input = new RegExp('<input[^>]*\\bid="' + id + '"[^>]*>').exec(body);
    const v = input && /\bvalue="([^"]*)"/.exec(input[0]);
    return v ? v[1] : '';
  };
  const element = (key, init) => {
    const store = { value: '', hidden: false, disabled: false, files: [], style: { setProperty() {} }, dataset: {}, classList: { toggle() {}, add() {}, remove() {} }, attrs: {}, textContent: '', ...init };
    let inner = '';
    const el = Object.assign(store, {
      key,
      setAttribute(k, v) { store.attrs[k] = String(v); }, removeAttribute(k) { delete store.attrs[k]; },
      focus() {}, click() {}, appendChild() {}, contains: () => true, remove() {},
      getBoundingClientRect: () => ({ left: 0, right: 0, top: 0, bottom: 0, width: 0, height: 0 }),
      querySelector: s => dom.querySelector(s), querySelectorAll: s => dom.querySelectorAll(s),
    });
    // a select's options set its value, as the browser does (Object.assign would not copy an accessor)
    Object.defineProperty(el, 'innerHTML', { get: () => inner, set: h => { inner = String(h); if (/<option/.test(inner)) store.value = optionValue(inner); } });
    return el;
  };
  const get = (key, init) => { if (!els.has(key)) els.set(key, element(key, init)); return els.get(key); };
  dom.el = get;
  dom.querySelector = s => {
    let m;
    if ((m = /^#([\w-]+)$/.exec(s))) {
      const id = m[1];
      if (FIXED.includes(id)) return get(s, id === 'modal' ? { hidden: true } : id === 'languages' ? { textContent: '[{"code":"en"}]' } : {});
      if (!dom.body().includes('id="' + id + '"')) return null;
      return get(s, { value: initialValue(id) });
    }
    if (s === '#modal .dialog') return get(s);
    if (s === '[data-close]') return dom.body().includes('data-close') ? get(s) : null;
    if ((m = /^label\[for="(\w+)"\]$/.exec(s)) || (m = /^\[data-hint="(\w+)"\]$/.exec(s))) return dom.body().includes(s.startsWith('label') ? 'for="' + m[1] + '"' : 'data-hint="' + m[1] + '"') ? get(s) : null;
    if (s === 'input[name="dsKind"]:checked') return dom.body().includes('name="dsKind"') ? get('radio:' + dom.checked, { value: dom.checked }) : null;
    if ((m = /^meta\[name="([\w-]+)"\]$/.exec(s))) return get(s, { content: 'test' });
    throw new Error('the stand-in document does not know the selector ' + s);
  };
  dom.querySelectorAll = s => {
    if (s === 'input[name="dsKind"]') return dom.body().includes('name="dsKind"') ? [get('radio:backup', { value: 'backup' }), get('radio:model', { value: 'model' })] : [];
    return [];
  };
  return dom;
}

function boot() {
  const dom = makeDom(), calls = [], alerts = [], navigated = [];
  const doc = { querySelector: dom.querySelector, querySelectorAll: dom.querySelectorAll, createElement: () => dom.el('created:' + Math.random()),
    addEventListener() {}, contains: () => true, activeElement: null, documentElement: { dataset: {} } };
  class File { constructor(parts, name, opts) { this.parts = parts; this.name = name; this.size = parts.reduce((n, p) => n + p.length, 0); this.type = (opts || {}).type || ''; } }
  const ctx = { console, document: doc, window: { addEventListener() {}, innerWidth: 1200 }, location: { hash: '#/sites', pathname: '/', search: '' },
    history: { state: null, pushState() {}, replaceState() {} }, navigator: { languages: ['en'] }, setTimeout, clearTimeout, File,
    alert: m => alerts.push(m), confirm: () => true };
  ctx.globalThis = ctx;
  vm.createContext(ctx);
  vm.runInContext(read('i18n.js'), ctx, { filename: 'i18n.js' });
  ctx.setMessages('en', JSON.parse(read('locales/en.json')));
  for (const f of ['nav.js', 'zipstore.js', 'pages.js']) vm.runInContext(read(f), ctx, { filename: f });
  const app = read('app.js');
  assert.match(app, /\nboot\(\);\s*$/, 'app.js ends by booting, which the test leaves out');
  vm.runInContext(app.replace(/\nboot\(\);\s*$/, '\n'), ctx, { filename: 'app.js' });
  // the network and the pages the dialogs go on to: recorded, not run
  ctx.api = async (url, opts) => {
    calls.push({ url, method: (opts || {}).method || 'GET', body: opts && opts.body ? JSON.parse(opts.body) : null });
    if (url === '/api/sites') return [{ id: 's1', name: 'phinney', url: 'p.pamdas.org' }];
    if (url === '/api/datasets') return { id: 'n1', upload: { method: 'PUT', url: '/upload/n1', headers: {} } };
    if (/\/upload$/.test(url)) return { upload: { method: 'PUT', url: '/upload/x', headers: {} } };
    if (/\/loads$/.test(url)) return { id: 'l9' };
    return {};
  };
  const sent = [];
  ctx.sendFile = async (target, file) => { sent.push({ target, file }); };
  ctx.navigate = route => navigated.push(route);
  ctx.showHome = () => {}; ctx.showDataset = () => {};
  return { ctx, dom, calls, alerts, navigated, sent };
}

const md = { id: 'm1', name: 'DEMO data model', kind: 'model', ca_id: 'DEMO', status: 'ready', mine: true,
  export: [{ ca_id: 'DEMO', dir: 'DEMO', name: 'DEMO', languages: ['en', 'fr'], default_language: 'en', configurable_models: [{ uuid: 'u1', label: 'Patrol' }],
             patrols: 0, waypoints: 0, incidents: 0, observations: 0, attachments: 0, attachment_kinds: {}, timezone: null, model_only: true }] };
const bd = { id: 'a1', name: 'R5 Lawin', status: 'ready', mine: true,
  export: [{ ca_id: '050500', dir: 'ALPHA', name: 'Albay', languages: ['en'], default_language: 'en', configurable_models: [], patrols: 1527 }] };
const submitEvent = () => { const ev = { prevented: false, preventDefault() { ev.prevented = true; } }; return ev; };
const xml = (name, text) => { const b = Buffer.from(text, 'utf8'); return { name, size: b.length, type: 'text/xml', arrayBuffer: async () => b.buffer.slice(b.byteOffset, b.byteOffset + b.length) }; };

// ---- the load dialog
test('the load dialog of a model dataset runs to its end and its plan request carries no scope, roster or window', async () => {
  const { ctx, dom, calls, alerts, navigated } = boot();
  await ctx.loadDialog(md, 'DEMO');
  const form = dom.querySelector('#ldForm');
  assert.equal(typeof form.onsubmit, 'function', 'the form\'s submit is wired');
  assert.equal(dom.querySelector('#ldScope'), null, 'the stand-in has no "what to load" for a model dataset');
  const ev = submitEvent();
  await form.onsubmit(ev);
  assert.ok(ev.prevented);
  const posts = calls.filter(c => c.method === 'POST');
  assert.equal(posts.length, 1); assert.equal(posts[0].url, '/api/datasets/m1/loads');
  assert.deepEqual(posts[0].body, { ca_id: 'DEMO', site_id: 's1', options: { language: 'en', configurable_model: null, event_type_set: null, event_category: 'smart-demo', existing_event_types: 'keep' } });
  assert.deepEqual(alerts, []); assert.deepEqual(JSON.parse(JSON.stringify(navigated)), [{ page: 'load', id: 'm1', load: 'l9' }]);   // the route was made in the VM's realm
});
test('the load dialog of a backup dataset sends the options it always sent', async () => {
  const { ctx, dom, calls, alerts } = boot();
  await ctx.loadDialog(bd, 'ALPHA');
  const form = dom.querySelector('#ldForm');
  assert.equal(typeof form.onsubmit, 'function');
  assert.equal(typeof dom.querySelector('#ldScope').onchange, 'function', 'its "what to load" is wired');
  await form.onsubmit(submitEvent());
  const posts = calls.filter(c => c.method === 'POST');
  assert.equal(posts.length, 1); assert.equal(posts[0].url, '/api/datasets/a1/loads');
  assert.deepEqual(Object.keys(posts[0].body.options).sort(),
    ['configurable_model', 'event_category', 'event_type_set', 'existing_event_types', 'language', 'roster_group', 'scope', 'since', 'until']);
  assert.deepEqual(posts[0].body, { ca_id: 'ALPHA', site_id: 's1', options: { language: 'en', configurable_model: null, event_type_set: null, roster_group: '',
    event_category: 'smart-050500', existing_event_types: 'keep', scope: 'all', since: null, until: null } });
  assert.deepEqual(alerts, []);
});

// ---- the upload dialogs
test('uploading data model files: two .xml files are packed into "<name>.zip" and the dataset is created as a model dataset', async () => {
  const { ctx, dom, calls, sent, alerts } = boot();
  ctx.uploadDialog();
  dom.checked = 'model';
  dom.querySelectorAll('input[name="dsKind"]')[1].onchange();
  assert.equal(dom.querySelector('#dsCaRow').hidden, false); assert.equal(dom.querySelector('#dsCa').required, true);
  assert.equal(dom.querySelector('#dsFile').multiple, true); assert.equal(dom.querySelector('#dsFile').accept, '.xml,.zip');
  dom.querySelector('#dsName').value = 'DEMO data model';
  dom.querySelector('#dsCa').value = ' DEMO ';
  dom.querySelector('#dsFile').files = [xml('datamodel.xml', '<DataModel/>'), xml('Patrol.xml', '<ConfigurableModel/>')];
  dom.querySelector('#dsFile').onchange();
  assert.equal(dom.querySelector('#dsFileName').innerHTML, 'datamodel.xml and 1 more');
  const form = dom.querySelector('#uploadForm');
  await form.onsubmit(submitEvent());
  assert.equal(dom.querySelector('#progressText').textContent, 'Uploaded. Starting extraction…', 'no error was shown');
  const create = calls.find(c => c.url === '/api/datasets');
  assert.equal(create.method, 'POST');
  assert.equal(create.body.kind, 'model'); assert.equal(create.body.ca_id, 'DEMO'); assert.equal(create.body.filename, 'DEMO data model.zip');
  assert.equal(create.body.name, 'DEMO data model'); assert.equal(create.body.content_type, 'application/zip');
  const zip = Buffer.from(sent[0].file.parts[0]);
  assert.equal(create.body.size, zip.length); assert.equal(zip.readUInt32LE(0), 0x04034b50);
  assert.ok(zip.includes('datamodel.xml') && zip.includes('Patrol.xml') && zip.includes('<ConfigurableModel/>'));
  assert.ok(calls.some(c => c.url === '/api/datasets/n1/extract' && c.method === 'POST'));
  assert.deepEqual(alerts, []);
});
test('uploading: the code field is disabled while its row is hidden, so a code typed for model files cannot block a backup', () => {
  const { ctx, dom } = boot();
  ctx.uploadDialog();
  const radios = dom.querySelectorAll('input[name="dsKind"]');
  dom.checked = 'model'; radios[1].onchange();
  dom.querySelector('#dsCa').value = 'not a code!';
  dom.checked = 'backup'; radios[0].onchange();
  assert.equal(dom.querySelector('#dsCaRow').hidden, true);
  assert.equal(dom.querySelector('#dsCa').disabled, true, 'a disabled control is not validated');
  dom.checked = 'model'; radios[1].onchange();
  assert.equal(dom.querySelector('#dsCaRow').hidden, false);
  assert.equal(dom.querySelector('#dsCa').disabled, false); assert.equal(dom.querySelector('#dsCa').required, true);
});
test('uploading data model files: a mix of .zip and .xml is refused in the dialog, and nothing is sent', async () => {
  const { ctx, dom, calls } = boot();
  ctx.uploadDialog();
  dom.checked = 'model'; dom.querySelectorAll('input[name="dsKind"]')[1].onchange();
  dom.querySelector('#dsName').value = 'x'; dom.querySelector('#dsCa').value = 'DEMO';
  dom.querySelector('#dsFile').files = [xml('datamodel.xml', '<DataModel/>'), { name: 'more.zip', size: 3, arrayBuffer: async () => new ArrayBuffer(3) }];
  await dom.querySelector('#uploadForm').onsubmit(submitEvent());
  assert.equal(dom.querySelector('#progressText').textContent, 'Choose .xml files, or one .zip.');
  assert.deepEqual(calls, []);
});
test('uploading a backup: the create request has no kind and no code, as before', async () => {
  const { ctx, dom, calls, sent } = boot();
  ctx.uploadDialog();
  dom.querySelector('#dsName').value = 'R5';
  const bak = { name: 'r5.zip', size: 10, type: 'application/zip' };
  dom.querySelector('#dsFile').files = [bak];
  dom.querySelector('#dsFile').onchange();
  await dom.querySelector('#uploadForm').onsubmit(submitEvent());
  const create = calls.find(c => c.url === '/api/datasets');
  assert.deepEqual(create.body, { name: 'R5', filename: 'r5.zip', size: 10, content_type: 'application/zip' });
  assert.equal(sent[0].file, bak, 'the chosen file is sent as it is');
});
test('uploading again for a model dataset packs the .xml files under the dataset\'s name', async () => {
  const { ctx, dom, calls } = boot();
  ctx.reuploadDialog(md);
  dom.querySelector('#dsFile').files = [xml('datamodel.xml', '<DataModel/>')];
  await dom.querySelector('#uploadForm').onsubmit(submitEvent());
  const again = calls.find(c => c.url === '/api/datasets/m1/upload');
  assert.equal(again.body.filename, 'DEMO data model.zip');
});
test('the default category of a model load is SMART, and smart-<set name> once the set has a name of its own', async () => {
  const { ctx, dom } = boot();
  await ctx.loadDialog(md, 'DEMO');
  assert.equal(dom.querySelector('#ldModel0').checked, true, 'the base data model is ticked to begin with');
  assert.equal(dom.querySelector('#ldCategory').value, 'smart-demo');
  dom.querySelector('#ldModel0').checked = false; dom.querySelector('#ldModel0').onchange(); dom.querySelector('#ldModel1').checked = true; dom.querySelector('#ldModel1').onchange();
  assert.equal(dom.querySelector('#ldModelSet1').value, 'Patrol'); assert.equal(dom.querySelector('#ldCategory').value, 'SMART');
  dom.querySelector('#ldModelSet1').value = 'Region 5'; dom.querySelector('#ldModelSet1').oninput();
  assert.equal(dom.querySelector('#ldCategory').value, 'smart-region-5');
  dom.querySelector('#ldModelSet1').value = ' patrol '; dom.querySelector('#ldModelSet1').oninput();
  assert.equal(dom.querySelector('#ldCategory').value, 'SMART');
  // names are compared as the server compares them (findings.set_category): Straße and STRASSE are one set
  assert.equal(ctx.defaultSetCategory('STRASSE', 'Straße'), 'SMART');
  assert.equal(ctx.defaultSetCategory('Straße'), 'smart-strasse');
});
test('the model load dialog survives the add-a-site detour: what was chosen is kept, and restored', async () => {
  const { ctx, dom, calls } = boot();
  let detour = null;
  ctx.siteDialog = (onCreated, onCancel) => { detour = { onCreated, onCancel }; };
  await ctx.loadDialog(md, 'DEMO');
  dom.querySelector('#ldLang').value = 'fr'; dom.querySelector('#ldModel0').checked = false; dom.querySelector('#ldModel0').onchange(); dom.querySelector('#ldModel1').checked = true; dom.querySelector('#ldModel1').onchange();
  dom.querySelector('#ldExisting').value = 'update';
  dom.querySelector('#ldSite').value = '__add__'; dom.querySelector('#ldSite').onchange();
  assert.ok(detour, 'the add-a-site dialog opened');
  // the stand-in document starts afresh, as a new dialog's body does: the reopened form is filled from what was kept
  const fresh = boot();
  fresh.ctx.siteDialog = () => {};
  let kept = null;
  ctx.loadDialog = (d, ca, k) => { kept = k; };
  detour.onCreated({ id: 's2' });
  assert.equal(kept.site, 's2'); assert.equal(kept.ldLang, 'fr'); assert.equal(kept.ldExisting, 'update');
  assert.deepEqual(JSON.parse(JSON.stringify(kept.ldModels)), [{ uuid: 'u1', set: 'Patrol' }]);
  assert.equal(kept.ldCategory, 'SMART'); assert.ok(!('ldScope' in kept) && !('ldRoster' in kept));
  await fresh.ctx.loadDialog(md, kept.ca, JSON.parse(JSON.stringify(kept)));
  assert.equal(fresh.dom.querySelector('#ldModel0').checked, false); assert.equal(fresh.dom.querySelector('#ldModel1').checked, true);
  await fresh.dom.querySelector('#ldForm').onsubmit(submitEvent());
  const post = fresh.calls.find(c => c.method === 'POST');
  assert.deepEqual(post.body.options, { language: 'fr', configurable_model: 'u1', event_type_set: 'Patrol', event_category: 'SMART', existing_event_types: 'update' });
  assert.equal(calls.filter(c => c.method === 'POST').length, 0, 'nothing was sent before the detour');
});

test('the upload dialog is titled by what is being uploaded, and the code\'s hint says what the code is', () => {
  const { ctx, dom } = boot();
  ctx.uploadDialog();
  assert.equal(dom.querySelector('#modalTitle').textContent, 'Upload a backup or export');
  dom.checked = 'model';
  dom.querySelectorAll('input[name="dsKind"]')[1].onchange();
  assert.equal(dom.querySelector('#modalTitle').textContent, 'Upload data model files');
  dom.checked = 'backup';
  dom.querySelectorAll('input[name="dsKind"]')[0].onchange();
  assert.equal(dom.querySelector('#modalTitle').textContent, 'Upload a backup or export');
  // where the code is found, what to do without it, and what it is used for
  const hint = ctx.t('upload.caIdHint');
  assert.match(hint, /between SMART_ and the date/); assert.match(hint, /any short code/); assert.match(hint, /event category/);
});

// ---- several configurable models in one load
const several = { ...md, export: [{ ...md.export[0], configurable_models: [{ uuid: 'u1', label: 'Patrol' }, { uuid: 'u2', label: 'Rangers East' }, { uuid: 'u3', label: 'Research' }] }] };
test('the dialog lists the base data model and every configurable model, and sends the ticked ones with their set names', async () => {
  const { ctx, dom, calls } = boot();
  await ctx.loadDialog(several, 'DEMO');
  const rows = dom.querySelector('#ldModelList').innerHTML;
  for (const name of ['Base data model', 'Patrol', 'Rangers East', 'Research']) assert.match(rows, new RegExp(name));
  assert.doesNotMatch(rows, /id="ldModelSet0"/, 'the base data model has no event type set to name');
  assert.equal(dom.querySelector('#ldModel0').checked, true); assert.equal(dom.querySelector('#ldModel2').checked, false);
  assert.equal(dom.querySelector('#ldModelSet3').value, 'Research'); assert.equal(dom.querySelector('#ldModelSet3').hidden, true);
  dom.querySelector('#ldModel3').checked = true; dom.querySelector('#ldModel3').onchange();
  assert.equal(dom.querySelector('#ldModelSet3').hidden, false);
  dom.querySelector('#ldModelSet3').value = ' Science '; dom.querySelector('#ldModelSet3').oninput();
  dom.querySelector('#ldModel2').checked = true; dom.querySelector('#ldModel2').onchange();
  await dom.querySelector('#ldForm').onsubmit(submitEvent());
  const post = calls.find(c => c.method === 'POST');
  // a model dataset has no history: the first ticked model is the load's first, here the base data model
  assert.equal(dom.querySelector('#ldHistoryRow').hidden, true);
  assert.equal(post.body.options.configurable_model, null); assert.equal(post.body.options.event_type_set, null);
  assert.equal(post.body.options.event_category, 'smart-demo');
  assert.deepEqual(post.body.options.more_models, [{ configurable_model: 'u2', event_type_set: 'Rangers East' }, { configurable_model: 'u3', event_type_set: 'Science' }]);
});
test('with nothing ticked the dialog asks for a model and sends nothing', async () => {
  const { ctx, dom, calls, alerts } = boot();
  await ctx.loadDialog(several, 'DEMO');
  dom.querySelector('#ldModel0').checked = false; dom.querySelector('#ldModel0').onchange();
  await dom.querySelector('#ldForm').onsubmit(submitEvent());
  assert.deepEqual(alerts, ['Tick at least one model to load.']);
  assert.equal(calls.filter(c => c.method === 'POST').length, 0);
});
test('one ticked model is a load of one model, as before', async () => {
  const { ctx, dom, calls } = boot();
  await ctx.loadDialog(several, 'DEMO');
  await dom.querySelector('#ldForm').onsubmit(submitEvent());
  const o = calls.find(c => c.method === 'POST').body.options;
  assert.equal(o.configurable_model, null); assert.ok(!('more_models' in o));
});
// a backup dataset has patrols: several ticked models need one to record them against
const backup = { id: 'b1', name: 'Backup', status: 'ready', export: [{ dir: 'ALPHA', ca_id: 'ALPHA', name: 'Alpha', patrols: 12, incidents: 0, languages: ['en'], default_language: 'en',
  configurable_models: [{ uuid: 'u1', label: 'Patrol' }, { uuid: 'u2', label: 'Rangers East' }] }] };
test('several ticked models of a load with patrols: the dialog asks which one the patrols are recorded against', async () => {
  const { ctx, dom, calls } = boot();
  await ctx.loadDialog(backup, 'ALPHA');
  assert.equal(dom.querySelector('#ldHistoryRow').hidden, true, 'one model: nothing to choose');
  dom.querySelector('#ldModel2').checked = true; dom.querySelector('#ldModel2').onchange();
  assert.equal(dom.querySelector('#ldHistoryRow').hidden, false);
  assert.match(dom.querySelector('#ldHistory').innerHTML, /<option value="" selected>Base data model<\/option><option value="u2">Rangers East<\/option>/);
  assert.equal(dom.querySelector('#ldCategory').value, 'smart-alpha');
  dom.querySelector('#ldHistory').value = 'u2'; dom.querySelector('#ldHistory').onchange();
  assert.equal(dom.querySelector('#ldCategory').value, 'SMART', 'the category is the chosen model\'s');
  // a data-model-only load has no patrols to record: the choice goes, and the first ticked model leads again
  dom.querySelector('#ldScope').value = 'datamodel'; dom.querySelector('#ldScope').onchange();
  assert.equal(dom.querySelector('#ldHistoryRow').hidden, true); assert.equal(dom.querySelector('#ldCategory').value, 'smart-alpha');
  dom.querySelector('#ldScope').value = 'all'; dom.querySelector('#ldScope').onchange();
  assert.equal(dom.querySelector('#ldHistoryRow').hidden, false); assert.equal(dom.querySelector('#ldCategory').value, 'SMART');
  await dom.querySelector('#ldForm').onsubmit(submitEvent());
  const o = calls.find(c => c.method === 'POST').body.options;
  assert.equal(o.configurable_model, 'u2'); assert.equal(o.event_type_set, 'Rangers East'); assert.equal(o.event_category, 'SMART');
  assert.deepEqual(o.more_models, [{ configurable_model: null }]);
});
test('unticking the model chosen for the patrols hands them to the first ticked one', async () => {
  const { ctx, dom, calls } = boot();
  await ctx.loadDialog(backup, 'ALPHA');
  dom.querySelector('#ldModel1').checked = true; dom.querySelector('#ldModel1').onchange(); dom.querySelector('#ldModel2').checked = true; dom.querySelector('#ldModel2').onchange();
  dom.querySelector('#ldHistory').value = 'u2'; dom.querySelector('#ldHistory').onchange();
  dom.querySelector('#ldModel2').checked = false; dom.querySelector('#ldModel2').onchange();
  assert.match(dom.querySelector('#ldHistory').innerHTML, /<option value="" selected>/);
  await dom.querySelector('#ldForm').onsubmit(submitEvent());
  const o = calls.find(c => c.method === 'POST').body.options;
  assert.equal(o.configurable_model, null);
  assert.deepEqual(o.more_models, [{ configurable_model: 'u1', event_type_set: 'Patrol' }]);
});
test('the ticked models and the one chosen for the patrols survive the add-a-site detour', async () => {
  const { ctx, dom } = boot();
  let detour = null, kept = null;
  ctx.siteDialog = (onCreated, onCancel) => { detour = { onCreated, onCancel }; };
  await ctx.loadDialog(backup, 'ALPHA');
  dom.querySelector('#ldModel1').checked = true; dom.querySelector('#ldModel1').onchange(); dom.querySelector('#ldModel2').checked = true; dom.querySelector('#ldModel2').onchange();
  dom.querySelector('#ldModelSet2').value = 'East'; dom.querySelector('#ldModelSet2').oninput();
  dom.querySelector('#ldHistory').value = 'u1'; dom.querySelector('#ldHistory').onchange();
  dom.querySelector('#ldSite').value = '__add__'; dom.querySelector('#ldSite').onchange();
  ctx.loadDialog = (d, ca, k) => { kept = k; };
  detour.onCreated({ id: 's2' });
  assert.deepEqual(JSON.parse(JSON.stringify(kept.ldModels)), [{ uuid: '', set: '' }, { uuid: 'u1', set: 'Patrol' }, { uuid: 'u2', set: 'East' }]);
  assert.equal(kept.ldHistory, 'u1');
  const fresh = boot();
  fresh.ctx.siteDialog = () => {};
  await fresh.ctx.loadDialog(backup, kept.ca, JSON.parse(JSON.stringify(kept)));
  assert.equal(fresh.dom.querySelector('#ldModelSet2').value, 'East');
  await fresh.dom.querySelector('#ldForm').onsubmit(submitEvent());
  const o = fresh.calls.find(c => c.method === 'POST').body.options;
  assert.equal(o.configurable_model, 'u1'); assert.equal(o.event_category, 'SMART');
  assert.deepEqual(o.more_models, [{ configurable_model: null }, { configurable_model: 'u2', event_type_set: 'East' }]);
});

// ---- history by model: an export that counts its history lets the reader route it and choose what to load
const routed = { ...backup, export: [{ ...backup.export[0], history: { waypoint_models: true,
  models: [{ uuid: 'u1', categories: ['a.', 'b.'] }, { uuid: 'u2', categories: ['b.', 'c.'] }], labels: { 'a.': 'Animals', 'b.': 'Bomas', 'c.': 'Camps', 'd.': 'Dams' },
  observations: [{ model: null, category: 'a.', n: 5 }, { model: 'u1', category: 'a.', n: 7 }, { model: 'u1', category: 'b.', n: 3 }, { model: 'u2', category: 'b.', n: 2 }, { model: null, category: 'b.', n: 4 }, { model: null, category: 'c.', n: 1 }, { model: null, category: 'd.', n: 6 }],
  patrols: { total: 12, without_observations: 3 } } }] };
const tick = (dom, id, on) => { dom.querySelector(id).checked = on; dom.querySelector(id).onchange(); };
test('with a configurable model ticked, history goes by model: each model lists its categories, and the load sends what was unticked', async () => {
  const { ctx, dom, calls } = boot();
  await ctx.loadDialog(routed, 'ALPHA');
  assert.equal(dom.querySelector('#ldHistoryRow').hidden, true); assert.equal(dom.querySelector('#ldChoice').hidden, true);
  tick(dom, '#ldModel1', true);
  assert.equal(dom.querySelector('#ldHistoryRow').hidden, false); assert.equal(dom.querySelector('#ldChoice').hidden, false);
  assert.match(dom.querySelector('#ldHistory').innerHTML, /^<option value="__by_model__" selected>The model each observation belongs to<\/option><option value="">Base data model/);
  assert.equal(dom.querySelector('#ldChoiceSum0').textContent, 'Base data model: 2 of 2 categories, 7 observations');
  assert.equal(dom.querySelector('#ldChoiceSum1').textContent, 'Patrol: 2 of 2 categories, 19 observations');
  assert.match(dom.querySelector('#ldChoiceList').innerHTML, /Animals <span class="tiny">12<\/span>/);
  assert.equal(dom.querySelector('#ldCat1_0').checked, true);
  assert.equal(dom.querySelector('#ldChoiceLeftOut').textContent, 'Not loaded: Rangers East (2 observations).');
  assert.equal(dom.querySelector('#ldEmptyPatrolsLabel').textContent, 'Load patrols that have no observations (3)');
  assert.equal(dom.querySelector('#ldEmptyPatrols').checked, true);
  tick(dom, '#ldCat1_0', false);
  assert.equal(dom.querySelector('#ldChoiceSum1').textContent, 'Patrol: 1 of 2 categories, 7 observations');
  dom.querySelector('#ldChoiceNone0').onclick();
  assert.equal(dom.querySelector('#ldChoiceSum0').textContent, 'Base data model: 0 of 2 categories, 0 observations');
  dom.querySelector('#ldChoiceAll0').onclick(); tick(dom, '#ldCat0_1', false);   // Dams
  tick(dom, '#ldEmptyPatrols', false);
  await dom.querySelector('#ldForm').onsubmit(submitEvent());
  const o = calls.find(c => c.method === 'POST').body.options;
  assert.equal(o.history, 'by_model'); assert.equal(o.configurable_model, null);
  assert.deepEqual(o.skip_categories, ['d.']);
  assert.deepEqual(o.more_models, [{ configurable_model: 'u1', event_type_set: 'Patrol', skip_categories: ['a.'] }]);
  assert.equal(o.patrols_without_observations, false);
});
test('ticking another model moves the history it would take, and what was unticked stays unticked', async () => {
  const { ctx, dom } = boot();
  await ctx.loadDialog(routed, 'ALPHA');
  tick(dom, '#ldModel1', true); tick(dom, '#ldCat1_1', false);   // Bomas, under Patrol
  tick(dom, '#ldModel2', true);
  assert.equal(dom.querySelector('#ldHistory').value, '__by_model__');
  // Bomas is now on two ticked models: the unmarked ones go to the base data model
  assert.equal(dom.querySelector('#ldChoiceSum1').textContent, 'Patrol: 1 of 2 categories, 12 observations');
  assert.equal(dom.querySelector('#ldCat1_1').checked, false);
  assert.equal(dom.querySelector('#ldChoiceSum2').textContent, 'Rangers East: 2 of 2 categories, 3 observations');
  assert.equal(dom.querySelector('#ldChoiceLeftOut').textContent, '');
});
test('history can still be recorded against one model: nothing is routed and no choice is sent', async () => {
  const { ctx, dom, calls } = boot();
  await ctx.loadDialog(routed, 'ALPHA');
  tick(dom, '#ldModel1', true);
  dom.querySelector('#ldHistory').value = 'u1'; dom.querySelector('#ldHistory').onchange();
  assert.equal(dom.querySelector('#ldChoice').hidden, true);
  await dom.querySelector('#ldForm').onsubmit(submitEvent());
  const o = calls.find(c => c.method === 'POST').body.options;
  assert.ok(!('history' in o)); assert.ok(!('skip_categories' in o)); assert.ok(!('patrols_without_observations' in o));
  assert.equal(o.configurable_model, 'u1'); assert.deepEqual(o.more_models, [{ configurable_model: null }]);
});
test('the history choice survives the add-a-site detour', async () => {
  const { ctx, dom } = boot();
  let detour = null, kept = null;
  ctx.siteDialog = (onCreated, onCancel) => { detour = { onCreated, onCancel }; };
  await ctx.loadDialog(routed, 'ALPHA');
  tick(dom, '#ldModel1', true); tick(dom, '#ldCat1_0', false); tick(dom, '#ldEmptyPatrols', false);
  dom.querySelector('#ldSite').value = '__add__'; dom.querySelector('#ldSite').onchange();
  ctx.loadDialog = (d, ca, k) => { kept = k; };
  detour.onCreated({ id: 's2' });
  const fresh = boot();
  fresh.ctx.siteDialog = () => {};
  await fresh.ctx.loadDialog(routed, kept.ca, JSON.parse(JSON.stringify(kept)));
  assert.equal(fresh.dom.querySelector('#ldHistory').value, '__by_model__');
  assert.equal(fresh.dom.querySelector('#ldCat1_0').checked, false); assert.equal(fresh.dom.querySelector('#ldEmptyPatrols').checked, false);
  await fresh.dom.querySelector('#ldForm').onsubmit(submitEvent());
  const o = fresh.calls.find(c => c.method === 'POST').body.options;
  assert.deepEqual(o.more_models, [{ configurable_model: 'u1', event_type_set: 'Patrol', skip_categories: ['a.'] }]);
  assert.equal(o.patrols_without_observations, false);
});
test('history by model always loads the base data model: its box is ticked and locked, and choosing one model frees it', async () => {
  const { ctx, dom, calls } = boot();
  await ctx.loadDialog(routed, 'ALPHA');
  assert.equal(dom.querySelector('#ldModel0').disabled, false); assert.equal(dom.querySelector('#ldBaseNote').hidden, true);
  tick(dom, '#ldModel1', true);
  assert.equal(dom.querySelector('#ldModel0').checked, true); assert.equal(dom.querySelector('#ldModel0').disabled, true);
  assert.equal(dom.querySelector('#ldBaseNote').hidden, false);
  assert.match(dom.querySelector('#ldBaseNote').textContent, /always loads the base data model/);
  // recorded against one model: the base data model is the reader's to untick again
  dom.querySelector('#ldHistory').value = 'u1'; dom.querySelector('#ldHistory').onchange();
  assert.equal(dom.querySelector('#ldModel0').disabled, false); assert.equal(dom.querySelector('#ldBaseNote').hidden, true);
  tick(dom, '#ldModel0', false);
  assert.equal(dom.querySelector('#ldHistoryRow').hidden, false, 'by model is still on offer');
  // back to by model: the base data model comes back, first of the load
  dom.querySelector('#ldHistory').value = '__by_model__'; dom.querySelector('#ldHistory').onchange();
  assert.equal(dom.querySelector('#ldModel0').checked, true); assert.equal(dom.querySelector('#ldModel0').disabled, true);
  assert.equal(dom.querySelector('#ldChoiceSum0').textContent, 'Base data model: 2 of 2 categories, 7 observations');
  await dom.querySelector('#ldForm').onsubmit(submitEvent());
  const o = calls.find(c => c.method === 'POST').body.options;
  assert.equal(o.history, 'by_model'); assert.equal(o.configurable_model, null);
  assert.deepEqual(o.more_models.map(x => x.configurable_model), ['u1']);
});
