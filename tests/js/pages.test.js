const test = require('node:test');
const assert = require('node:assert/strict');
const { load } = require('./shim');

test('pages.js loads with no DOM and exposes its functions', () => {
  const P = load();
  assert.equal(typeof P.esc, 'function');
  assert.equal(P.esc('<a & "b">'), '&lt;a &amp; &quot;b&quot;&gt;');
});

// ---- history by model: what each ticked model would take
const HIST = { waypoint_models: true, models: [{ uuid: 'AAAA-11', categories: ['a.', 'b.'] }, { uuid: 'bbbb22', categories: ['b.', 'c.'] }],
  observations: [[null, 'a.', 5], ['aaaa11', 'a.', 7], ['aaaa11', 'b.', 3], ['bbbb22', 'b.', 2], [null, 'b.', 4], [null, 'c.', 1], [null, 'd.', 6], ['gone99', 'a.', 8]] };
test('history by model: an observation goes to its own model, else the only ticked model with its category, else the base', () => {
  const P = load();
  const all = P.historyPlan(HIST, ['', 'aaaa-11', 'BBBB22']);
  // a.: 5 unmarked + 7 its own + 8 of a model the export no longer knows (treated as unmarked); b.: its own 3
  assert.deepEqual({ ...all.models.aaaa11 }, { 'a.': 20, 'b.': 3 });
  assert.deepEqual({ ...all.models.bbbb22 }, { 'b.': 2, 'c.': 1 });
  // b. is on both ticked models: the unmarked ones go to the base data model
  assert.deepEqual({ ...all.models[''] }, { 'b.': 4, 'd.': 6 });
  assert.deepEqual({ ...all.leftOut }, {}); assert.equal(all.noType, 0);
});
test('history by model: a model that is not ticked keeps its observations out, and without the base some have no event type', () => {
  const P = load();
  const one = P.historyPlan(HIST, ['aaaa11']);
  assert.deepEqual({ ...one.models.aaaa11 }, { 'a.': 20, 'b.': 7 });   // b. is now on one ticked model only
  assert.deepEqual({ ...one.leftOut }, { bbbb22: 2 });
  assert.equal(one.noType, 7);   // c. and d.
  assert.match(P.historyNotes(HIST, one, [{ uuid: 'bbbb22', label: 'Rangers East' }, { uuid: '', label: 'Base data model' }]), /^Not loaded: Rangers East \(2 observations\)\. 7 observations have no event type/);
  assert.match(P.historyNotes({ ...HIST, waypoint_models: false }, P.historyPlan(HIST, ['', 'aaaa11', 'bbbb22']), []), /^This export does not say which model/);
});
