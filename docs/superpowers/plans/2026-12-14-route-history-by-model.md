# Route History by Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A load of several models can record each observation against the event type of the model it belongs to: the waypoint's model, else the one loaded model that has the category, else the base data model.

**Architecture:** er-smart-sync's preflight resolves every event type set of the load on its own and builds a route for each observed (waypoint model, category) pair; the import looks observations up in that table. smart-able exports the waypoint's model, offers the choice in the load dialog, and passes the load's sets to preflight and the import.

**Tech Stack:** Python 3 (er-smart-sync: dataclasses, click, pytest; smart-able: FastAPI app, pytest), plain JavaScript with `node --test`, DuckDB export.

**Spec:** `docs/superpowers/specs/2026-12-14-route-history-by-model-design.md` (in er-smart-able; Part A's executor reads it from there).

## Global Constraints

- Both repos are public: no partner or site names in code, tests, fixtures, commits, PR text or docs. Use made-up names ("Herders", "Research") and codes.
- Part A is in `earthranger-smart-utils` (package `er_smart_sync`); Part B is in `er-smart-able`. Part B needs Part A released and pinned (Task B6), except Tasks B1, B2 and B4, which do not import it.
- A call that gives no event type sets behaves exactly as before: every existing test passes unchanged.
- The two copies of the bundle schema (`er-smart-able/export/bundle.schema.json`, `earthranger-smart-utils/src/er_smart_sync/bundle/schema.json`) stay identical.
- Do not install er-smart-sync into er-smart-able's `.venv`; run `tests/test_load_e2e.py` in a separate environment.
- Model uuids are compared after lower-casing and removing hyphens.
- Commit per task; do not push or open a PR without the user's word. Commit trailers as the session gives them.

## Review Focus

- A waypoint's model uuid written with hyphens or capitals in the bundle and without in the load's options: it still matches (A1 test).
- A waypoint with two observations whose routes are different sets: each event gets its own type; the parent collection event is unchanged (A3 test).
- A bundle exported before this change with routing chosen: every waypoint is unmarked, rules 2 and 3 apply, nothing fails (A2 test; B3 warning test).
- A model in the load whose set has no event type for a category the waypoint names it for (category since removed from the model): falls to rules 2 and 3 (A1 test).
- An independent incident, which already carries its model: routed by the same table as a patrol waypoint (A3 test).

---

# Part A: er-smart-sync (`earthranger-smart-utils`)

Branch `feat/route-by-model` from `main`. Run tests with `.venv/bin/python -m pytest`.

### Task A1: The routing rule

**Files:**
- Create: `src/er_smart_sync/event_type_routes.py`
- Test: `tests/test_event_type_routes.py`

**Interfaces:**
- Produces:
  - `norm_model(uuid: str | None) -> str | None` (lower-case, hyphens removed; `None` and `""` give `None`)
  - `@dataclass(frozen=True) class EventTypeSet: model: str | None; prefix: str` (`model` is `None` for the base data model)
  - `@dataclass(frozen=True) class Route: value: str; set_index: int; rule: str` with `rule` one of `WAYPOINT_MODEL = "waypoint_model"`, `CATEGORY = "category"`, `BASE = "base"`
  - `route(pairs, sets, per_set) -> dict` where `pairs` is an iterable of `(model | None, hkey)`, `sets` a sequence of `EventTypeSet`, `per_set` a sequence (same order) of `{hkey: event type value}`. Returns `{(norm model | None, hkey): Route}`; a pair with no route is absent.

- [ ] **Step 1: Write the failing tests** in `tests/test_event_type_routes.py`, with `sets = [EventTypeSet(None, "base"), EventTypeSet("aa11", "herders"), EventTypeSet("bb22", "research")]` and `per_set = [{"water.": "base_water", "fire.": "base_fire"}, {"water.": "herders_water", "boma.": "herders_boma"}, {"water.": "research_water", "den.": "research_den"}]`:

```python
def test_the_waypoints_model_wins():
    assert route([("aa11", "water.")], sets, per_set)[("aa11", "water.")] == Route("herders_water", 1, "waypoint_model")

def test_a_model_uuid_matches_whatever_its_spelling():
    assert route([("AA-11", "water.")], sets, per_set)[("aa11", "water.")].value == "herders_water"

def test_an_unmarked_observation_goes_to_the_one_model_that_has_the_category():
    assert route([(None, "boma.")], sets, per_set)[(None, "boma.")] == Route("herders_boma", 1, "category")

def test_a_category_on_two_loaded_models_goes_to_the_base_model():
    assert route([(None, "water.")], sets, per_set)[(None, "water.")] == Route("base_water", 0, "base")

def test_a_model_that_is_not_loaded_counts_as_no_model():
    assert route([("cc33", "boma.")], sets, per_set)[("cc33", "boma.")].rule == "category"

def test_a_marked_model_without_the_category_falls_through():
    assert route([("aa11", "den.")], sets, per_set)[("aa11", "den.")] == Route("research_den", 2, "category")
    assert route([("aa11", "fire.")], sets, per_set)[("aa11", "fire.")] == Route("base_fire", 0, "base")

def test_no_route_without_a_base_model():
    assert route([(None, "water.")], sets[1:], per_set[1:]) == {}

def test_nothing_has_a_category_no_set_has():
    assert route([(None, "ghost.")], sets, per_set) == {}
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_event_type_routes.py -q`. Expected: import error.
- [ ] **Step 3: Implement** the module. The first set with `model is None` is the base; a second is ignored.
- [ ] **Step 4: Run** the same command. Expected: 8 passed.
- [ ] **Step 5: Commit** "The rule that routes an observation to a model's event type".

### Task A2: Preflight resolves the sets and reports the routes

**Files:**
- Modify: `src/er_smart_sync/preflight.py` (`PreflightContext`, `PreflightReport`, `run_preflight`, `_observed_categories`, `check_event_types`, `render_json`, `render_text`)
- Test: `tests/test_preflight.py`

**Interfaces:**
- Consumes: Task A1.
- Produces:
  - `run_preflight(..., event_type_sets: Sequence[EventTypeSet] | None = None)`; `ValueError` when given with `event_type_prefix`.
  - `PreflightContext.event_type_sets: tuple = ()`.
  - `PreflightReport.event_type_routes: dict` `{(norm model | None, hkey): Route}`, empty without sets; `event_type_variants` additionally keyed by event type value in routing mode (see step 3); `routing: dict` (below), empty without sets.
  - `routing` shape, also under `"routing"` in `render_json`:
    `{"sets": [{"model": str | None, "prefix": str, "waypoint_model": int, "category": int, "base": int}], "without_route": int, "unloaded_models": [{"model": str, "observations": int, "category": int, "base": int, "without_route": int}]}`. Counts are observations.
  - Findings (level `WARNING`): code `observations_without_route`, items `"<hkey>: <n>"`; code `observations_of_unloaded_model`, items `"<model uuid>: <n> observation(s)"`.

- [ ] **Step 1: Write failing tests** (use the fake site and bundle builders this file already uses; give the site event types `base_*`, `herders_*`, `research_*` as in A1, waypoints with `configurable_model_uuid`):
  - `test_routing_resolves_each_set_and_counts_by_rule`: `report.routing["sets"]` equals the expected counts; `report.event_type_routes[("aa11", "water.")].value == "herders_water"`.
  - `test_routing_without_a_base_model_warns_and_does_not_block`: one `observations_without_route` warning, `report.blocking == []`, `routing["without_route"]` is the count.
  - `test_routing_with_a_base_model_blocks_on_a_category_nothing_has`: the existing blocking `event_types` finding ("have no active event type") names the category.
  - `test_routing_warns_for_a_model_that_is_not_loaded`: one `observations_of_unloaded_model` warning; `routing["unloaded_models"][0] == {"model": "cc33", "observations": 2, "category": 1, "base": 1, "without_route": 0}`.
  - `test_routing_reads_an_older_bundle_as_unmarked`: waypoints with no `configurable_model_uuid` key; no error, every route's rule is `category` or `base`.
  - `test_sets_and_prefix_together_are_refused`: `pytest.raises(ValueError)`.
  - `test_the_widest_variant_counts_as_the_sets_event_type`: a set where the category has two variant types with a widest; the route's value is the widest and `report.event_type_variants[<that value>]` lists both.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_preflight.py -q -k "routing or sets_and_prefix or widest_variant_counts"`. Expected: failures.
- [ ] **Step 3: Implement.** In `check_event_types`, move today's per-prefix resolution (resolve, widen, polygon types) into a helper that returns `(chosen, ambiguous, unmatched, variants, widened)` for one prefix, and call it once without sets (behaviour unchanged) or once per set. With sets: collect the observed pairs from `ctx.bundle.waypoints()` using `w.get("configurable_model_uuid")`, call `route`, fill the report fields, and raise today's blocking findings from the base set's resolution only for categories that have a pair without a route. Today's "inactive" and "widest" warnings cover the types the routes use. `event_types_map` stays `{}` in routing mode.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_preflight.py -q`. Expected: all pass, the existing ones included.
- [ ] **Step 5: Commit** "patrol-preflight routes observations across several event type sets".

### Task A3: The import follows the routes

**Files:**
- Modify: `src/er_smart_sync/smart_to_er_patrols.py` (`Resolver`, the waypoint event builder near line 385), `src/er_smart_sync/patrol_import.py` (`ImportOptions`, the `Resolver` construction near line 100, `run_import`'s own preflight call near line 595, the counters near lines 341 and 444)
- Test: `tests/test_smart_to_er_patrols.py`, `tests/test_patrol_import.py`, `tests/test_incident_import.py`

**Interfaces:**
- Consumes: `PreflightReport.event_type_routes`, `event_type_variants`, `Route`, `norm_model`.
- Produces:
  - `ImportOptions.event_type_sets: tuple = ()`, passed to `run_preflight` in place of the prefix.
  - `Resolver.event_type_routes: dict = field(default_factory=dict)`; when not empty it replaces `event_types` for the lookup.
  - Event details: `smart_.configurable_model_uuid` when the waypoint has one; `smart_.event_type_route` (`waypoint_model` / `category` / `base`) in routing mode only.
  - `ImportResult.counts`: `events_route_waypoint_model`, `events_route_category`, `events_route_base`; an observation with no route counts in the existing `observations_unmapped`.

- [ ] **Step 1: Write failing tests:**
  - in `test_smart_to_er_patrols.py`, `test_each_observation_takes_its_own_route`: a waypoint marked `aa11` with observations `water.` and `fire.`; the events' types are `herders_water` and `base_fire`, their `smart_.event_type_route` are `waypoint_model` and `base`, both carry `smart_.configurable_model_uuid == "aa11"`, and the parent collection event is as without routing.
  - `test_an_observation_without_a_route_is_left_out`: its uuid is in the result's `unmapped`, the other observation's event is built.
  - `test_without_routes_the_details_are_as_before`: no `event_type_route` key.
  - in `test_patrol_import.py`, `test_the_import_counts_events_by_route`: with `ImportOptions(event_type_sets=(...))` against the fake site, `result.counts["events_route_waypoint_model"] == 1` and so on.
  - in `test_incident_import.py`, `test_an_incident_is_routed_by_its_model`.
- [ ] **Step 2: Run** the three files with `-k "route"`. Expected: failures.
- [ ] **Step 3: Implement.** Look up `(norm_model(w.get("configurable_model_uuid")), o["category_hkey"])`; in routing mode read `event_type_chosen_from` from `event_type_variants[route.value]`.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** "import-patrols writes each observation against its route's event type".

### Task A4: Bundle schema, CLI, documentation

**Files:**
- Modify: `src/er_smart_sync/bundle/schema.json` (`$defs.waypoint.properties`: add `"configurable_model_uuid": {"$ref": "#/$defs/uuid_or_null"}`, not required; `manifest.counts.properties`: add `"waypoints_with_model": {"type": "integer"}`, not required), `src/er_smart_sync/cli.py` (`patrol-preflight`, `import-patrols`), `docs/changelog.md` (Unreleased, Added), `docs/cli-reference/` pages of the two commands, `docs/workflows/migrate-patrols` (a short section)
- Test: `tests/test_bundle.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: CLI option `--event-type-set`, repeatable, on both commands. Value `PREFIX` (the base data model) or `CM_UUID=PREFIX`. Refused together with `--event-type-prefix` (`click.UsageError`).

- [ ] **Step 1: Write failing tests:** `test_a_patrol_waypoint_may_name_its_model` (bundle loads; a bundle without the key loads too); `test_event_type_set_option_is_parsed` (`--event-type-set base --event-type-set aa11=herders` reaches `run_preflight` as two `EventTypeSet`s); `test_event_type_set_and_prefix_are_refused_together`.
- [ ] **Step 2: Run** them. Expected: failures.
- [ ] **Step 3: Implement**; write the documentation and the changelog entry (the rule, the two warnings, the provenance fields, the counts).
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q` and `ruff format --check` on the changed files. Expected: pass, clean.
- [ ] **Step 5: Commit** "--event-type-set on patrol-preflight and import-patrols".

After Part A: the user reviews and merges; a minor release is tagged (the next `v0.X.0`).

---

# Part B: smart-able (`er-smart-able`)

Branch `feat/route-history-by-model` from `main`. Python tests: `.venv/bin/python -m pytest -q`; JavaScript: `node --test tests/js/*.test.js`.

### Task B1: The export writes the waypoint's model

**Files:**
- Modify: `export/bundle.py` (patrol waypoints near line 357; counts near line 488), `export/bundle.schema.json` (the same two additions as Task A4, byte-identical)
- Test: the export's bundle tests under `tests/`

- [ ] **Step 1: Write failing tests:** `test_a_patrol_waypoint_carries_its_configurable_model` (a database with `source_cm_uuid`: the waypoint's `configurable_model_uuid` is the hyphenated uuid, `null` where empty; `manifest.counts.waypoints_with_model` counts patrol and incident waypoints that have one); `test_a_database_without_the_column_exports_null_and_zero`.
- [ ] **Step 2: Run** them. Expected: failures.
- [ ] **Step 3: Implement**, following how incident waypoints already read the column (`export/bundle.py:273-282`).
- [ ] **Step 4: Run** the Python suite. Expected: pass.
- [ ] **Step 5: Commit** "The bundle names the configurable model of each patrol waypoint".

### Task B2: The load option

**Files:**
- Modify: `web/app.py` (`create_load`), `web/static/locales/{en,es,fr,pt,sw}.json` (`errors.history_invalid`)
- Test: `tests/test_web_loads.py`

**Interfaces:**
- Produces: `options.history`, either absent or `"by_model"`. Error code `history_invalid` (HTTP 400) for any other value, for `"by_model"` with fewer than two models, and with `scope == "datamodel"` or `model_only`.

- [ ] **Step 1: Write failing tests:** `test_a_load_can_route_history_by_model` (stored options keep `history: "by_model"`); three rows in the file's error table for the refusals above.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_web_loads.py -q`. Expected: failures.
- [ ] **Step 3: Implement.** English text: "History can be routed by model only when the load takes more than one model and loads history".
- [ ] **Step 4: Run** it and `node --test tests/js/locales.test.js`. Expected: pass.
- [ ] **Step 5: Commit** "A load can ask for history routed by model".

### Task B3: The load job passes the sets

**Files:**
- Modify: `web/load_job.py` (`run` between the pushes and preflight, `ErSmartSyncMigration.preflight`, `.import_patrols`), `web/findings.py` (`from_preflight` mapping, `build_plan`)
- Test: `tests/test_load_job.py`, `tests/test_findings.py` (or where `from_preflight` is tested)

**Interfaces:**
- Consumes: `EventTypeSet`, `run_preflight(event_type_sets=)`, `ImportOptions(event_type_sets=)`, the report's `routing`.
- Produces:
  - `ErSmartSyncMigration.event_type_sets: tuple | None`, set by the job after the pushes when `options.history == "by_model"`: the first model's set, then each of `more_models`, as `(configurable_model or None, prefix)`.
  - `ErSmartSyncMigration.planned_event_types: list`, set by the job in a plan: for every migration of the load, the event types its dry calls would create (value, display, is_active, schema, geometry type). In a plan with routing, preflight runs against an API wrapper whose `list_event_types` adds them and whose `event_type_schema` answers for them. Without routing the plan is as before.
  - Plan and load record: `routing` (the report's dict, each entry with `label` added: the model's name, `None` for the base data model).
  - Findings: `routing.without_route` and `routing.unloaded_model` (warnings), with `items` naming models by label; `routing.old_export` (warning) when routing is chosen and the bundle manifest's counts lack `waypoints_with_model`.

- [ ] **Step 1: Write failing tests** with the file's fake migration and fake site:
  - `test_routing_passes_every_set_to_preflight_and_import` (three models, `history: "by_model"`; the fake records the sets it was given, in order, base as `None`);
  - `test_without_the_option_the_first_model_takes_the_history` (no sets given; today's prefix);
  - `test_a_plan_with_routing_shows_preflight_the_event_types_it_would_create` (fresh fake site: `plan["routing"]["sets"]` has non-zero counts and no "no active event type" finding);
  - `test_routing_findings_name_models_by_label`;
  - `test_routing_on_an_export_without_waypoint_models_warns`.
- [ ] **Step 2: Run** them. Expected: failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the Python suite. Expected: pass.
- [ ] **Step 5: Commit** "A load routes history across its models".

### Task B4: The dialog

**Files:**
- Modify: `web/static/app.js` (`loadDialog`: `modelsChanged`, keep/restore, submit), `web/static/pages.js` (`loadFormBody` if the hint changes), locales (`loadDialog.historyByModel`, rewrite `loadDialog.historyHint`)
- Test: `tests/js/app-dialogs.test.js`

**Interfaces:**
- Produces: `#ldHistory` gains a first option with value `by_model`, selected by default; the submit sends `history: "by_model"` with the ticked models in list order, or, for another value, today's payload with no `history`.

- [ ] **Step 1: Write failing tests:** `the history choice opens on "the model each observation belongs to"`; `routing by model sends history and every ticked model`; `choosing one model sends no history, as before`; `the choice survives a re-render` (kept/restored).
- [ ] **Step 2: Run** `node --test tests/js/app-dialogs.test.js`. Expected: failures.
- [ ] **Step 3: Implement.** English: option "The model each observation belongs to"; hint "Each observation is recorded against the model that collected it. One that names no model goes to the only ticked model that has its category, and otherwise to the base data model."
- [ ] **Step 4: Run** `node --test tests/js/*.test.js`. Expected: pass.
- [ ] **Step 5: Commit** "The load dialog offers history by model".

### Task B5: Plan and load pages, help

**Files:**
- Modify: `web/static/pages.js` (`renderPlan`, `loadFacts`, `renderFinding`), `web/static/app.css` if the table needs it, locales (all five), `web/help/03-loading.md` and `05-stops.md` with their es/fr/pt/sw files
- Test: `tests/js/loadpage.test.js`, `tests/js/locales.test.js`

- [ ] **Step 1: Write failing tests:** `the plan shows where the observations go` (a table: one row per model, columns "By the waypoint's model", "By category", "As the base data model"; a last row "No event type" when `without_route > 0`; the base data model's row uses `plan.baseModel`); `a load without routing shows no such table`; `the facts say history is routed by model`; the three `routing.*` findings render with their items.
- [ ] **Step 2: Run** `node --test tests/js/loadpage.test.js`. Expected: failures.
- [ ] **Step 3: Implement** and write the help text: the option and the three rules in `03-loading`, the three warnings in `05-stops`. Translate all five languages.
- [ ] **Step 4: Run** `node --test tests/js/*.test.js`. Expected: pass.
- [ ] **Step 5: Commit** "The plan shows how history is routed".

### Task B6: Pin and end-to-end

**Files:**
- Modify: `web/requirements-load.txt` (line 1, the new tag), `tests/test_load_e2e.py`

- [ ] **Step 1: Write the test** `test_a_plan_routes_history_across_a_base_model_and_two_configurable_models`: a fixture with a category on both configurable models and one on only one, waypoints marked and unmarked; assert the plan's `routing` counts and that the planned events' types follow the three rules.
- [ ] **Step 2: Bump the pin**, install that er-smart-sync into the separate environment, run `tests/test_load_e2e.py` there and the full Python and JavaScript suites. Expected: pass.
- [ ] **Step 3: Grep the whole branch diff** for partner and site names. Expected: no match.
- [ ] **Step 4: Commit** "The load job uses er-smart-sync <version>; history by model end to end".

---

# Addendum (2026-12-14): choosing what history to load

Spec section "Choosing what history to load". Tasks A1 to A4 and B1 are done; these tasks come next, and B2 to B6 are revised below.

### Task A5: Left-out models and categories in the routes (er-smart-sync)

**Files:** `src/er_smart_sync/event_type_routes.py`, `src/er_smart_sync/preflight.py`, tests of both.

**Interfaces (produces):**
- `EventTypeSet(model, prefix, skip_categories: frozenset = frozenset())`: category hkeys whose history is not loaded into this set.
- `LEFT_OUT = "left_out"`; `route(pairs, sets, per_set, skip_models=())` gives `Route(None, set_index, LEFT_OUT)` for a pair whose destination category is skipped, and `Route(None, -1, LEFT_OUT)` for a pair whose model is in `skip_models`. A skipped model is not treated as no model.
- `run_preflight(..., skip_models=())`; `PreflightContext.skip_models`.
- `routing["sets"][i]["left_out"]`, `routing["left_out"]` (total), `routing["left_out_models"]: [{"model", "observations"}]`. A left-out observation is not in `without_route` and raises no finding.

Tests: a skipped model's pair is left out even when another set has the category; a skipped category leaves out marked and unmarked observations bound for it and nothing else; counts; no blocking finding for a category whose only observations are left out.

### Task A6: The import leaves out what was not chosen (er-smart-sync)

**Files:** `src/er_smart_sync/smart_to_er_patrols.py`, `src/er_smart_sync/patrol_import.py`, `src/er_smart_sync/cli.py`, docs, changelog; their tests.

**Interfaces (produces):**
- `WaypointPlan.left_out: list` (observation uuids), not in `unmapped`; a waypoint whose every observation is left out builds no events and no parent.
- `ImportOptions.skip_models: tuple = ()`, `ImportOptions.skip_patrols_without_observations: bool = False`.
- `patrol_import.left_out_patrols(bundle, routes, skip_without_observations) -> set` of patrol uuids: every observation left out, or no observation at all with the flag. `left_out_incidents(bundle, routes) -> set` likewise. `run_import` removes both from its selection and counts `patrols_left_out`, `incidents_left_out`, `observations_left_out`.
- CLI: `--skip-model CM_UUID`, `--skip-category [CM_UUID=]HKEY` (both repeatable), `--skip-patrols-without-observations`; they need `--event-type-set`.

Tests: a patrol whose observations are all left out is not created and its track is not posted; a patrol with one loaded observation is created with that event only; a patrol with no observations follows the flag; an incident likewise; counts; a rerun writes nothing.

### Task B1b: The export counts history by model and category (smart-able)

**Files:** `export/bundle.py` (or the module that writes the export entry), `web/job.py` where the dataset's export entry is built; tests.

**Produces:** in each export entry, `history`: `{"observations": [[model uuid or null, category hkey, patrol observations, incident observations], ...], "patrols": {"total": n, "without_observations": n}}`, written to `<ca>/history.json` beside the bundle and copied into the entry.

### Revised B2 (options)

`options.history == "by_model"` is accepted with one or more models when at least one is a configurable model and the scope loads history. With it: `options.skip_categories: [hkey]` for the first model and `skip_categories` in each `more_models` entry (lists of strings, each a category of that model; error `skip_categories_invalid`), and `options.patrols_without_observations: bool` (default true). Without `by_model` these are refused (`history_invalid`).

### Revised B3 (load job)

Passes `EventTypeSet(model, prefix, skip_categories)` per model, `skip_models` = the conservation area's configurable models that are not in the load, and `skip_patrols_without_observations`. The plan's patrol and incident counts leave out the left-out ones and say how many (`plan.routing.left_out`, `left_out_models` with labels, `patrols_left_out`, `incidents_left_out`).

### Revised B4 (dialog)

The history choice is shown whenever a configurable model is ticked and the load takes history. With "The model each observation belongs to": under each ticked model a disclosure "History: N of M categories" opens a list of the model's categories, each with a checkbox (ticked), the event type's name and the observation count the export's `history` gives by the routing rule (a small pure function in `pages.js`, tested apart); "All" and "None" buttons; and a last box "Patrols with no observations (n)". Unticked models show the observations they leave out.

### Revised B5, B6

As planned, plus the left-out rows in the routing table, help text for the choices, and an end-to-end plan that leaves out a model, a category and the patrols with no observations.
