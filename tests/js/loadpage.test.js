// tests/js/loadpage.test.js
const test = require('node:test'); const assert = require('node:assert/strict'); const { load } = require('./shim');
const P = load();
const base = { id: 'ld1', ca_id: '050500', status: 'planned', held: false, site: { name: 'phinney', url: 'p.pamdas.org' }, options: { language: 'en', event_category: 'lawin050500', scope: 'all' },
               owner_email: 'ops@earthranger.com', created_at: '2026-11-13T10:00:00+00:00', mode: 'plan', stages: {}, findings: [], plan: null, rangers: [], progress: null };
test('the title block shows status, options, and the right actions', () => {
  const h = P.renderLoadTitle({ ...base, findings: [{ code: 'team', severity: 'blocking', stage: 'patrol_datamodel', title: 't' }] });
  assert.match(h, /050500 → phinney/); assert.match(h, /st-ready/); assert.match(h, /lawin050500/); assert.match(h, /data-run[^>]*>(?:<span class="mi"[^>]*>play_arrow<\/span>)?Confirm and load \(stops at 1 blocking\)/);
  assert.match(h, /data-replan/); assert.match(h, /data-del/); assert.match(h, /data-help="help-statuses"/);
  assert.doesNotMatch(P.renderLoadTitle({ ...base, status: 'running', held: true }), /data-run|data-del/);
  assert.match(P.renderLoadTitle({ ...base, status: 'needs_attention' }), /Continue/);
});
test('the rangers section renders for a plan and for a data-model-only load', () => {
  const rows = [{ name: 'Ana Cruz', smart_employee_id: 'E1', smart_member_id: 'm1', active: true, patrols: 0, patrols_total: 2, deleted: false, subject_id: null }];
  const plan = P.renderRangersSection({ ...base, rangers: rows, rangers_total: 1 });
  assert.match(plan, /Ana Cruz/); assert.match(plan, /not created yet/); assert.match(plan, /0 <span class="tiny">\/ 2<\/span>/);
  const dm = P.renderRangersSection({ ...base, options: { scope: 'datamodel' }, rangers: rows, rangers_total: 1 });
  assert.match(dm, /Patrols \(all\)/); assert.doesNotMatch(dm, /Patrols \(this load \/ all\)/);
});
test('the page composes its sections in order', () => {
  // mode 'run': a plan-mode load shows no progress bar, so the import summary would not appear
  const h = P.renderLoadPage({ ...base, mode: 'run', status: 'done', log_tail: 'load ld1: done', progress: { done: 2, patrols_total: 2, failed: 0, skipped: 0 },
    stages: { import: { status: 'done', started_at: '2026-11-13T10:00:00+00:00', finished_at: '2026-11-13T10:05:00+00:00', metrics: { imported: 2, failed: 0, skipped: 0, events_written: 9, events_reported_by: 9, events_reported_by_backfilled: 0 } } },
    findings: [{ code: 'patrol_type_icons', severity: 'warning', stage: 'patrol_datamodel', title: 'Pick icons', fix: 'x', values: [] }],
    rangers: [{ name: 'Ana Cruz', patrols: 2, patrols_total: 2 }], rangers_total: 1 }, false);
  const i = s => h.indexOf(s);
  assert.ok(i('class="stagetable"') < i('Findings') && i('Findings') < i('Rangers') && i('Rangers') < i('Progress') && i('Progress') < i('load ld1: done'));
  assert.match(h, /this execution wrote 9 events; 9 of the events it handled report who made them/);
});
test('the title block names the host, options, window and who started it', () => {
  const h = P.renderLoadTitle({ ...base, options: { ...base.options, since: '2024-01-01', configurable_model: 'cm-uuid' } });
  assert.match(h, /p\.pamdas\.org/); assert.match(h, /language en/); assert.match(h, /Patrols and incidents from 2024-01-01/); assert.match(h, /configurable model cm-uuid/);
  assert.match(h, /started by ops@earthranger\.com, 2026-11-13 10:00/);
  assert.doesNotMatch(h, /event type set/);
  const shared = P.renderLoadTitle({ ...base, options: { ...base.options, configurable_model: 'cm-uuid', event_type_set: 'Region <5>' } });
  assert.match(shared, /event type set Region &lt;5&gt;/);
  // what the job found on the site replaces what was asked for
  const found = P.renderLoadTitle({ ...base, options: { ...base.options, configurable_model: 'cm-uuid', event_type_set: 'Region 5' }, event_type_set: { name: 'Region 5', prefix: 'p', old: false, category: 'smart_r5' } });
  assert.match(found, /event types in category smart_r5/); assert.match(found, /event type set Region 5/); assert.doesNotMatch(found, /event category/);
  const before = P.renderLoadTitle({ ...base, options: { ...base.options, configurable_model: 'cm-uuid' }, event_type_set: { name: 'Mobile', prefix: 'p', old: false, category: 'smart_x' } });
  assert.match(before, /event type set Mobile/);   // a load made before set names: the name the job gave it
  const old = P.renderLoadTitle({ ...base, options: { ...base.options, configurable_model: 'cm-uuid', event_type_set: 'Region 5' }, event_type_set: { name: null, prefix: 'p', old: true, category: 'smart_050500' } });
  assert.match(old, /its own event types, from a load made before/); assert.doesNotMatch(old, /event type set Region 5/);
  assert.match(P.renderLoadTitle({ ...base, site: null }), /050500 → removed site/);
  assert.doesNotMatch(P.renderLoadTitle({ ...base, site: null }), /data-run|data-replan/);
});
test('findings sort blocking first, keep their copy and help buttons, and say when there are none', () => {
  const h = P.renderFindings([{ code: 'w', severity: 'warning', stage: 'preflight', title: 'Warn' },
    { code: 'team', severity: 'blocking', stage: 'patrol_datamodel', title: 'Block', values: [{ label: 'id', value: 'a"b' }] }], 'planned');
  assert.ok(h.indexOf('Block') < h.indexOf('Warn')); assert.match(h, /data-help="finding-team"/); assert.match(h, /data-copy="a&quot;b"/); assert.match(h, /Patrol setup/);
  assert.match(P.renderFindings([], 'done'), /No findings\./); assert.equal(P.renderFindings([], 'running'), '');
});
test('blocking findings are a numbered box of steps, each with its remedy, ahead of the other findings', () => {
  const block = { code: 'team', severity: 'blocking', stage: 'patrol_datamodel', title: 'Block', fix: 'Add the team' }, warn = { code: 'w', severity: 'warning', stage: 'preflight', title: 'Warn', fix: 'Later' };
  const h = P.renderFindings([warn, block, { ...block, title: 'Block 2' }], 'planned');
  assert.match(h, /<div class="todo"><h3>.*2 steps need you/); assert.match(h, /then press Plan again/);
  assert.equal(h.match(/<li class="finding blocking">/g).length, 2);
  assert.match(h, /<div class="remedy">.*<b>What to do<\/b><p>Add the team<\/p>/);
  assert.ok(h.indexOf('</ol></div>') < h.indexOf('<h3>Other findings</h3>')); assert.match(h, /<div class="finding warning">.*<b>Fix:<\/b> Later/);
  const stopped = P.renderFindings([block], 'needs_attention');
  assert.match(stopped, /1 step needs you/); assert.match(stopped, /The load has stopped\..*press Continue/); assert.doesNotMatch(stopped, /Other findings|<h3>Findings/);
  assert.doesNotMatch(P.renderFindings([block], 'running'), /Plan again|Continue/);
  const only = P.renderFindings([warn], 'planned');
  assert.match(only, /<h3>Findings<\/h3>/); assert.doesNotMatch(only, /class="todo"|class="remedy"/);
});
test('time is read through now(), so a test can pin it', () => {
  const at = Date.parse('2026-11-13T10:05:00+00:00');
  const real = P.now; P.now = () => at;
  const l = { ...base, mode: 'run', status: 'running', held: true, started_at: '2026-11-13T10:00:00+00:00', updated_at: '2026-11-13T10:04:30+00:00',
              stages: { datamodel: { status: 'running', started_at: '2026-11-13T10:03:00+00:00' } } };
  let h; try { h = P.renderStages(l, true); } finally { P.now = real; }
  assert.match(h, /2 min 0 s…/); assert.match(h, /Running for 5 min 0 s · the job last reported 30 s ago/);
});
test('a load that cannot be opened says so in the load\'s words', () => {
  assert.match(P.renderNotFound('load'), /Not found or not shared with you[\s\S]*This load does not exist[\s\S]*href="#\/"/);
  assert.match(P.renderNotFound(), /This dataset does not exist/);
});
test('run and plan-again are disabled, with the reason, while the dataset is being extracted', () => {
  const h = P.renderLoadTitle({ ...base, dataset_extracting: true });
  assert.match(h, /data-run disabled/); assert.match(h, /data-replan disabled/); assert.match(h, /being extracted; the load can go on when that finishes/);
  assert.doesNotMatch(h, /data-del[^>]*disabled/);
  assert.doesNotMatch(P.renderLoadTitle(base), /disabled|being extracted/);
});
test('a finding\'s frame is translated and its own words are shown as stored', () => {
  const P = load({ lang: 'xx', messages: { findings: { title: 'CONSTATS', fix: 'CORRIGER', whatToDo: 'À FAIRE', severity: { blocking: 'BLOQUANT', warning: 'ALERTE' } }, stages: { patrol_datamodel: 'ÉTAPE2' } } });
  const h = P.renderFindings([{ stage: 'patrol_datamodel', code: 'team', severity: 'blocking', title: 'Create a patrol team <x>', fix: 'Add it', values: [] }], 'needs_attention');
  assert.match(h, /BLOQUANT · ÉTAPE2/); assert.match(h, /<b>À FAIRE<\/b><p>Add it<\/p>/);
  const w = P.renderFindings([{ stage: 'patrol_datamodel', code: 'x', severity: 'warning', title: 'W', fix: 'Do it' }], 'done');
  assert.match(w, /<h3>CONSTATS<\/h3>/); assert.match(w, /<b>CORRIGER<\/b> Do it/);
  assert.match(h, /Create a patrol team &lt;x&gt;/);
});
test('durations use the language\'s units', () => {
  const P = load({ lang: 'xx', messages: { units: { hoursMinutes: '{{h}} HEURES {{m}} MINUTES' } } });
  assert.equal(P.fmtDur(3 * 3600 + 5 * 60), '3 HEURES 5 MINUTES');
});

test('the kept rangers table is rebuilt when the language changes, and only then', () => {
  const l = { id: 'l1', rangers_total: 2, rangers: [{ name: 'A B', active: true }, { name: 'C D', active: false }] };
  const en = load(), fr = load({ lang: 'fr', messages: {} });
  assert.equal(en.rangersKey(l), en.rangersKey({ ...l, rangers: l.rangers.map(r => ({ ...r })) }), 'the same rows in the same language keep the table');
  assert.notEqual(en.rangersKey(l), fr.rangersKey(l), 'another language does not reuse the table');
  assert.notEqual(en.rangersKey(l), en.rangersKey({ ...l, rangers: l.rangers.slice(1) }));
  assert.equal(en.rangersKey({ id: 'l1' }), '', 'no rows: nothing to keep');
});
test('the load page takes its rangers key from rangersKey', () => {
  const src = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', '..', 'web', 'static', 'app.js'), 'utf8');
  assert.match(src, /const key = rangersKey\(l\);/);
});

// ---- part 3: findings in the reader's language
const TEAM = { stage: 'patrol_datamodel', code: 'team', severity: 'blocking', title: 'Create the patrol team Alpha <Team>', detail: '',
  fix: 'Django admin > Patrol configuration > Teams > add a team with display `Alpha <Team>`.\nMembers (from SMART): A B, C D.\nReferenced by 12 patrols in the bundle.',
  key: 'checklist.team', params: { name: 'Alpha <Team>' }, values: [{ label: 'Team name', value: 'Alpha <Team>', label_key: 'team_name' }], affected: { count: 0, patrols: [] } };
const XX = { findingText: { checklist: { team: { title: 'ÉQUIPE {{name}}', fix: 'CRÉEZ-LA' } }, preflight: { patrol_types: { title_one: '{{count}} TYPE', title_other: '{{count}} TYPES', fix: 'CONTINUEZ' } } },
  findings: { original: 'ORIGINAL', createdByRun: 'SERA CRÉÉ : {{title}}', valueLabel: { team_name: 'NOM' } } };

test('a finding is shown in the reader\'s language, with the stored text under it', () => {
  const h = load({ lang: 'xx', messages: XX }).renderFindings([TEAM], 'needs_attention');
  assert.match(h, /<b>ÉQUIPE Alpha &lt;Team&gt;<\/b>/); assert.match(h, /CRÉEZ-LA/); assert.match(h, /<span class="tiny">NOM<\/span>/);
  const orig = h.slice(h.indexOf('<details class="original" lang="en">'));
  assert.match(orig, /<summary>ORIGINAL<\/summary>/); assert.match(orig, /Create the patrol team Alpha &lt;Team&gt;/);
  assert.match(orig, /Members \(from SMART\): A B, C D\./); assert.match(orig, /Referenced by 12 patrols/);
});
test('an English reader sees the stored text, as before, and no second copy', () => {
  const h = load().renderFindings([TEAM], 'needs_attention');
  assert.match(h, /<b>Create the patrol team Alpha &lt;Team&gt;<\/b>/); assert.match(h, /Members \(from SMART\)/);
  assert.doesNotMatch(h, /class="original"/); assert.match(h, /<span class="tiny">Team name<\/span>/);
});
test('a finding with no key, no message, or a missing value is shown as stored, whole', () => {
  const P = load({ lang: 'xx', messages: XX });
  for (const f of [{ ...TEAM, key: undefined }, { ...TEAM, key: 'checklist.unheard_of' }, { ...TEAM, params: {} }, { ...TEAM, key: null, params: undefined }]) {
    const h = P.renderFindings([f], 'needs_attention');
    assert.match(h, /<b>Create the patrol team Alpha &lt;Team&gt;<\/b>/); assert.doesNotMatch(h, /ÉQUIPE|\{\{|class="original"/);
  }
});
test('a counted title follows the language\'s plural, and a plan marks what the run creates', () => {
  const P = load({ lang: 'xx', messages: XX });
  const f = n => ({ stage: 'preflight', code: 'patrol_types', severity: 'blocking', title: n + ' patrol type(s) the legs need are missing or inactive', fix: 'Run patrol-datamodel', key: 'preflight.patrol_types', params: { count: n }, values: [] });
  assert.equal(P.findingText(f(1)).title, '1 TYPE'); assert.equal(P.findingText(f(3)).title, '3 TYPES'); assert.equal(P.findingText(f(3)).fix, 'CONTINUEZ');
  const made = { ...f(2), severity: 'info', created_by_run: true, title: 'Will be created by this load: 2 patrol type(s) the legs need are missing or inactive' };
  assert.equal(P.findingText(made).title, 'SERA CRÉÉ : 2 TYPES');
  assert.equal(load().findingText(made).title, made.title);
});

test('the translated path is the one taken for a named finding in another language', () => {
  const h = load({ lang: 'fr', messages: {} }).renderFindings([TEAM], 'needs_attention');   // the real French messages are not loaded here: English is the fallback text
  assert.match(h, /class="original"/, 'a named finding with its message and values is shown from the message file');
});
// ---- support view
test('a load in support view says so and has no run, plan-again or delete', () => {
  const stale = { ...base, status: 'running', held: false };
  for (const l of [base, { ...base, status: 'needs_attention' }, { ...base, status: 'failed' }, { ...base, status: 'done' }, stale, { ...base, site: null, status: 'failed', error: 'Site was removed' }, { ...base, dataset_extracting: true }]) {
    const h = P.renderLoadPage({ ...l, access: 'support' }, false);
    assert.match(h, /class="support-line">.*Owned by ops@earthranger\.com\./, l.status);
    assert.doesNotMatch(h, /data-run|data-replan|data-del/, l.status);
    assert.match(P.renderLoadPage({ ...l, access: 'shared' }, false), /data-del/, l.status);
    assert.doesNotMatch(P.renderLoadPage({ ...l, access: 'shared' }, false), /support-line/);
  }
  assert.match(P.renderLoadPage({ ...base, site: null, status: 'failed', error: 'Site was removed', access: 'support' }, false), /Site was removed/);
  const h = P.renderLoadPage({ ...stale, access: 'support' }, false);   // told what happened, not what to press
  assert.match(h, /The job stopped without reporting\.</); assert.doesNotMatch(h, /continue to resume/);
  assert.match(P.renderLoadPage({ ...stale, access: 'shared' }, false), /continue to resume/);
});
test('the title block says what the load does with event types the site already has', () => {
  assert.match(P.renderLoadTitle({ ...base, options: { ...base.options, existing_event_types: 'keep' } }), /existing event types kept/);
  assert.match(P.renderLoadTitle({ ...base, options: { ...base.options, existing_event_types: 'update' } }), /existing event types updated from SMART/);
  assert.doesNotMatch(P.renderLoadTitle(base), /existing event types/);
});
test('the plan lists the event types that differ from SMART, under the load\'s choice', () => {
  const differ = [{ label: 'Fire', value: 'smart_fire', name: true, active: false, site_only: ['site_note', '<b>x</b>'], smart_only: [], changed: ['cause'], other: false }];
  const kept = P.renderPlan({ existing_event_types: 'keep', event_types: { create: [], update: [], differ, more: { differ: 3 } } });
  assert.match(kept, /left as they are: 1\+/); assert.match(kept, /Fire <span class="tiny">smart_fire<\/span>/);
  assert.match(kept, /name; only on the site: site_note, &lt;b&gt;x&lt;\/b&gt;; changed: cause/); assert.match(kept, /and 3 more/);
  assert.doesNotMatch(kept, /only in SMART|active or not|layout/);
  const updated = P.renderPlan({ existing_event_types: 'update', event_types: { create: [], update: [], differ } });
  assert.match(updated, /get SMART&#39;s name and fields: 1</);
  assert.doesNotMatch(P.renderPlan({ event_types: { create: [], update: [] } }), /Differ from SMART/);   // a plan made before the list
});

// ---- independent incidents: a phase of their own while they are written, and counted beside the patrols after
const imp = { import: { status: 'running', started_at: '2026-11-13T10:00:00+00:00' } };
test('while incidents are written the bar and the line count incidents', () => {
  const P2 = load(); P2.now = () => Date.parse('2026-11-13T10:10:00+00:00');
  const l = { ...base, mode: 'run', status: 'running', held: true, stages: imp,
    progress: { done: 500, failed: 2, patrols_total: 5, skipped: 0, incidents_total: 2507, phase: 'incidents', phase_total: 2507, phase_started_at: '2026-11-13T10:00:00+00:00', phase_skipped: 0 } };
  const h = P2.renderLoadPage(l, true);
  assert.match(h, /Incidents: 500 of 2,507 incidents, 2 failed/);
  assert.match(h, /width:19\.9%/, 'of the incidents, not of the 5 patrols');
  assert.match(h, /50\.0 per minute/); assert.match(h, /left in this phase, then the rest/, 'the tracks follow');
  assert.doesNotMatch(h, /500 of 5 patrols/);
});
test('the time left in the tracks phase goes by track points, not patrols', () => {
  // 50 of 1,000 patrols in 10 minutes reads as over 3 hours left; they held half the points, so it is 10 minutes
  const P2 = load(); P2.now = () => Date.parse('2026-11-13T10:10:00+00:00');
  const progress = { done: 50, failed: 0, patrols_total: 1000, skipped: 0, phase: 'tracks', phase_started_at: '2026-11-13T10:00:00+00:00', phase_skipped: 0 };
  const l = { ...base, mode: 'run', status: 'running', held: true, stages: imp, progress: { ...progress, points_total: 1000000, points_done: 500000 } };
  const h = P2.renderLoadPage(l, true);
  assert.match(h, /Tracks: 50 of 1,000 patrols/); assert.match(h, /about 10 min 0 s left/); assert.doesNotMatch(h, /about 3 h/);
  assert.match(P2.renderLoadPage({ ...l, progress }, true), /about 3 h 10 min left/, 'a load whose library reports no points keeps the patrol estimate');
  // no point written yet (the first patrols had no track): nothing to work a rate out from, so the patrols again
  assert.match(P2.renderLoadPage({ ...l, progress: { ...progress, points_total: 1000000, points_done: 0 } }, true), /about 3 h 10 min left/);
});
test('a finished load says its incidents beside its patrols', () => {
  const l = { ...base, mode: 'run', status: 'done', progress: { done: 5, patrols_total: 5, failed: 0, skipped: 0, incidents_total: 2507, incidents_done: 2507, incidents_failed: 3 },
    stages: { import: { status: 'done', started_at: '2026-11-13T10:00:00+00:00', finished_at: '2026-11-13T11:00:00+00:00', metrics: { imported: 5, failed: 0, skipped: 0, events_written: 2732 } } } };
  const h = P.renderLoadPage(l, false);
  assert.match(h, /5 of 5 patrols, 2,507 of 2,507 incidents, 3 failed/); assert.match(h, /width:100\.0%/);
});
test('an area of incidents alone still shows its progress', () => {
  const done = { ...base, mode: 'run', status: 'done', progress: { done: 0, patrols_total: 0, failed: 0, skipped: 0, incidents_total: 40, incidents_done: 10, incidents_failed: 0 }, stages: { import: { status: 'done' } } };
  const h = P.renderLoadPage(done, false);
  assert.match(h, /Progress/); assert.match(h, /10 of 40 incidents/); assert.match(h, /width:25\.0%/); assert.doesNotMatch(h, /of 0 patrols/);
  const P2 = load(); P2.now = () => Date.parse('2026-11-13T10:10:00+00:00');
  const live = P2.renderLoadPage({ ...base, mode: 'run', status: 'running', held: true, stages: imp,
    progress: { done: 10, failed: 0, patrols_total: 0, skipped: 0, incidents_total: 40, phase: 'incidents', phase_total: 40, phase_started_at: '2026-11-13T10:00:00+00:00' } }, true);
  assert.match(live, /about .* left/); assert.doesNotMatch(live, /then the rest/, 'nothing follows: there are no patrols to have tracks');
});
test('a load with no incidents reads as it did', () => {
  const h = P.renderLoadPage({ ...base, mode: 'run', status: 'done', progress: { done: 2, patrols_total: 2, failed: 0, skipped: 0 }, stages: { import: { status: 'done' } } }, false);
  assert.match(h, /2 of 2 patrols/); assert.doesNotMatch(h, /\d incidents?|Incidents:/, 'the stage is named for both; no count of incidents is given');
  assert.match(h, />Patrols and incidents</);
});

// ---- a plan says the incidents the run would write, before anyone presses Run
test('a plan shows its incidents, also where the window holds no patrol', () => {
  const plan = { patrols: { total: 0, events: 0, track_points: 0, already_done: 0 }, roster: {}, incidents: { total: 2507, already_done: 0, events: 2635 } };
  const h = P.renderPlan(plan);
  assert.match(h, /<b>Incidents<\/b> 2,507 · 2,635 observations/);
  assert.match(P.renderPlan({ ...plan, incidents: { total: 2507, already_done: 40, events: 2635 } }), /<b>Incidents<\/b> 2,507, 40 already imported · 2,635 observations/);
  assert.doesNotMatch(P.renderPlan({ patrols: plan.patrols, roster: {} }), /Incidents/, 'an area with none reads as it did');
  const row = l => P.renderLoadPage({ ...base, mode: 'plan', status: 'planned', plan, stages: { import: { status: 'done', metrics: l } } }, false);
  assert.match(row({ planned: 0, already_done: 0, incidents_planned: 2507, incidents_already_done: 0 }), /0 patrols to load · 2,507 incidents to load/);
  assert.match(row({ planned: 5, already_done: 0, incidents_planned: 2507, incidents_already_done: 40 }), /5 patrols to load · 2,507 incidents to load, 40 already done/);
  assert.doesNotMatch(row({ planned: 5, already_done: 0 }), /incidents to load/);
});

// ---- a load of a model dataset (options.model_only): the data model stage alone, and no patrol sections
// what the plan builder gives from empty patrol inputs: some patrol sections are there all the same
const MODEL_PLAN = { event_categories: { create: [{ label: 'Animals', value: 'animals' }], update: [] }, event_types: { create: [{ label: 'Elephant', value: 'patrol_elephant' }], update: [], differ: [] },
  existing_event_types: 'keep', patrol_types: { create: [], update: [] }, universal_patrol_fields: 'merge', choices: { create: [], update: [] }, subjects: { create: [], update: [] }, roster: { group: null, add: 0 } };
const modelLoad = { ...base, options: { language: 'en', event_category: 'smart-demo', scope: 'datamodel', model_only: true, roster_group: null }, mode: 'plan', status: 'planned',
  stages: { datamodel: { status: 'done', metrics: { categories_created: 1, event_types_created: 1 } } }, plan: MODEL_PLAN };
test('a model-only load draws one stage row, the data model\'s', () => {
  const h = P.renderStages(modelLoad, false);
  assert.equal((h.match(/<tr class=/g) || []).length, 1); assert.match(h, /Event types/);
  assert.doesNotMatch(h, /Patrol setup|Preflight/);
  assert.deepEqual(Array.from(P.stagesOf(modelLoad)), ['datamodel']);
  assert.deepEqual(Array.from(P.stagesOf({ options: { scope: 'datamodel' } })), ['datamodel', 'patrol_datamodel']);
  assert.deepEqual(Array.from(P.stagesOf({ options: { scope: 'all' } })), ['datamodel', 'patrol_datamodel', 'preflight', 'import']);
  assert.deepEqual(Array.from(P.stagesOf({})), ['datamodel', 'patrol_datamodel', 'preflight', 'import']);
});
test('a model-only load\'s plan shows the event categories and types, and none of the patrol sections', () => {
  const h = P.renderLoadPage(modelLoad, false);
  assert.match(h, /<b>Event categories<\/b>/); assert.match(h, /<b>Event types<\/b>/); assert.match(h, /Elephant/);
  for (const key of ['plan.patrolTypes', 'plan.universalFields', 'plan.choices', 'plan.subjects', 'plan.roster', 'plan.patrols', 'plan.incidents'])
    assert.ok(!h.includes('<b>' + P.T(key) + '</b>'), key);
  assert.doesNotMatch(h, /merge/, 'the universal patrol fields value is not shown either');
});
test('a load without model_only keeps its stages and its plan\'s patrol sections, as before', () => {
  const dm = { ...modelLoad, options: { language: 'en', event_category: 'x', scope: 'datamodel' } };
  assert.equal((P.renderStages(dm, false).match(/<tr class=/g) || []).length, 2);
  assert.equal((P.renderStages({ ...base }, false).match(/<tr class=/g) || []).length, 4);
  const plan = P.renderPlan(MODEL_PLAN);
  assert.equal(P.renderPlan(MODEL_PLAN, false), plan);
  for (const key of ['plan.patrolTypes', 'plan.universalFields', 'plan.choices', 'plan.subjects', 'plan.roster', 'plan.patrols']) assert.ok(plan.includes('<b>' + P.T(key) + '</b>'), key);
});

test('a plan of several configurable models shows each model\'s event types under the name of its set', () => {
  const part = (name, value) => ({ event_type_set: { name }, event_categories: { create: [], update: [] }, event_types: { create: [{ value, label: 'Snare' }], update: [] } });
  const h = P.renderPlan({ ...part('Mobile', 'a_snare'), existing_event_types: 'keep',
    more_models: [{ ...part('Science <b>', 'b_snare'), label: 'Research', configurable_model: 'u2',
      event_types: { create: [], update: [], differ: [{ value: 'b_trap', label: 'Trap', smart_only: ['notes'] }] } }] }, true);
  assert.match(h, /Event type set Mobile[\s\S]*a_snare[\s\S]*Event type set Science &lt;b&gt;[\s\S]*b_trap/);
  assert.match(h, /left as they are: 1/);   // the other model's differences read as the load's own do
  assert.doesNotMatch(P.renderPlan(part('Mobile', 'a_snare'), true), /Event type set Mobile/);   // one model: no heading, as before
});
test('a load of several models names its other sets, and a finding names the model it is about', () => {
  const facts = P.loadFacts({ options: { configurable_model: 'u1', event_type_set: 'Mobile', more_models: [{ configurable_model: 'u2', event_type_set: 'Science' }, { configurable_model: 'u3', event_type_set: 'East' }] } });
  assert.ok(facts.includes('and event type sets Science, East'), facts.join(' | '));
  const f = { code: 'event_types_overwritten', severity: 'warning', stage: 'datamodel', title: 'W' };
  assert.match(P.renderFinding({ ...f, model: 'Research <i>' }), /Research &lt;i&gt;/);
  assert.doesNotMatch(P.renderFinding(f), /undefined/);
});
test('the base data model beside configurable models is named in the plan, the load\'s facts and its findings', () => {
  const part = (name, value) => ({ event_type_set: { name }, event_categories: { create: [], update: [] }, event_types: { create: [{ value, label: 'Snare' }], update: [] } });
  // first in the load, and as one of its other models
  assert.match(P.renderPlan({ ...part(null, 'a_snare'), more_models: [part('Mobile', 'b_snare')] }, true), /<b>Base data model<\/b>[\s\S]*a_snare[\s\S]*Event type set Mobile[\s\S]*b_snare/);
  assert.match(P.renderPlan({ ...part('Mobile', 'a_snare'), more_models: [{ ...part(null, 'b_snare'), label: null, configurable_model: null }] }, true), /Event type set Mobile[\s\S]*<b>Base data model<\/b>[\s\S]*b_snare/);
  const first = P.loadFacts({ options: { configurable_model: null, event_type_set: null, more_models: [{ configurable_model: 'u2', event_type_set: 'Science' }] } });
  assert.ok(first.includes('the base data model') && first.includes('and event type sets Science'), first.join(' | '));
  const other = P.loadFacts({ options: { configurable_model: 'u1', event_type_set: 'Mobile', more_models: [{ configurable_model: null, event_type_set: null }] } });
  assert.ok(other.includes('and the base data model') && !other.some(x => /and event type sets/.test(x)), other.join(' | '));
  assert.ok(!P.loadFacts({ options: { configurable_model: null } }).includes('the base data model'), 'a load of the base data model alone reads as before');
  const f = { code: 'event_types_overwritten', severity: 'warning', stage: 'datamodel', title: 'W' };
  assert.match(P.renderFinding({ ...f, whole_model: true }), / · Base data model/);
});

// ---- history routed by model: the plan says where the observations go, and what the choice leaves out
const ROUTING = { sets: [{ model: null, label: null, prefix: 'alpha', waypoint_model: 0, category: 0, base: 1200, left_out: 6 },
  { model: 'u1', label: 'Herders', prefix: 'herders', waypoint_model: 2720, category: 310, base: 0, left_out: 793 }],
  without_route: 0, left_out: 2501, left_out_models: [{ model: 'u2', label: 'Research', observations: 1702 }], unloaded_models: [], patrols_left_out: 41, incidents_left_out: 2 };
const routedPlan = { patrols: { total: 10, events: 4230, track_points: 9, already_done: 0 }, roster: {}, routing: ROUTING };
test('a plan with history by model shows where the observations go', () => {
  const h = P.renderPlan(routedPlan);
  assert.match(h, /<b>Observations by model<\/b>/);
  assert.match(h, /<th>Model<\/th><th>Recorded with the model<\/th><th>By category<\/th><th>As the base data model<\/th><th>Left out<\/th>/);
  assert.match(h, /<tr><td>Base data model<\/td><td>0<\/td><td>0<\/td><td>1,200<\/td><td>6<\/td><\/tr>/);
  assert.match(h, /<tr><td>Herders<\/td><td>2,720<\/td><td>310<\/td><td>0<\/td><td>793<\/td><\/tr>/);
  assert.match(h, /<tr><td>Research <span class="tiny">not in this load<\/span><\/td><td><\/td><td><\/td><td><\/td><td>1,702<\/td><\/tr>/);
  assert.match(h, /41 patrols and 2 incidents have nothing left to load and are not created/);
});
test('a model without a name shows its identifier, and nothing is said of patrols when none is left out', () => {
  const h = P.renderPlan({ ...routedPlan, routing: { ...ROUTING, left_out_models: [], patrols_left_out: 0, incidents_left_out: 0,
    sets: [{ model: 'u<9', label: null, prefix: 'x', waypoint_model: 1, category: 2, base: 0, left_out: 0 }] } });
  assert.match(h, /<td>u&lt;9<\/td>/);
  assert.doesNotMatch(h, /nothing left to load/);
});
test('a plan without routing shows no such table, and the facts say when history goes by model', () => {
  assert.doesNotMatch(P.renderPlan({ patrols: routedPlan.patrols, roster: {} }), /Observations by model/);
  assert.doesNotMatch(P.renderPlan(routedPlan, true), /Observations by model/, 'a data-model-only plan has no history');
  assert.ok(P.loadFacts({ options: { configurable_model: null, history: 'by_model', more_models: [{ configurable_model: 'u1', event_type_set: 'Herders' }] } }).includes('history by model'));
  assert.ok(!P.loadFacts({ options: { configurable_model: null } }).includes('history by model'));
});
test('the routing findings have catalogue text, and a help entry to open', () => {
  // an English reader sees the stored text; the catalogue is what the other languages are worded from
  assert.equal(P.tn('findingText.preflight.observations_without_route.title', 2, { count: 2 }), "2 observed categories have no event type among this load&#39;s models");   // tn gives markup
  assert.equal(P.tn('findingText.preflight.observations_of_unloaded_model.title', 1, { count: 1 }), '1 configurable model that recorded observations is not in this dataset');
  assert.ok(P.hasMessage('findingText.datamodel.export_without_waypoint_models.title'));
  const h = P.renderFinding({ stage: 'preflight', code: 'observations_without_route', key: 'preflight.observations_without_route', params: { count: 2 }, severity: 'warning', title: 'stored', fix: 'y' });
  assert.match(h, /data-help="finding-observations_without_route"/); assert.match(h, /<b>stored<\/b>/);
});
