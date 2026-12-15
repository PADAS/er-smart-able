# Route history to the model each observation belongs to

Date: 2026-12-14. Repos: `PADAS/er-smart-able` (export, hosted load) and
`PADAS/earthranger-smart-utils` (er-smart-sync: preflight, import).

## Intent

A load can push several models of one conservation area: the base data model
and any number of configurable models, each into its own event type set and
event category. The history (patrol waypoints and independent incidents) is
then recorded against one of them, the one the user picks under "Record
patrols and incidents against".

A partner asked for the history of several configurable models, each against
its own model's event types. SMART 8 records on each waypoint the configurable
model that recorded it (`waypoint.source_cm_uuid`). The import does not use it.

This change lets the user choose that each observation goes to the event type
of the model it belongs to, by best effort.

## The rule

For each observation, with the event type sets of the load:

1. **Waypoint's model.** The waypoint names a configurable model, that model is
   in the load, and its set has an event type for the observation's category:
   use it.
2. **Category match.** Otherwise, exactly one configurable model in the load
   has an event type for the category: use it. Two or more is not a match.
3. **Base data model.** Otherwise, the base data model is in the load and has
   an event type for the category: use it.
4. **No route.** Otherwise the observation has no event type (see below).

"Has an event type for the category" is today's resolution within one set: one
exact match, or the widest variant when the category is on several forms of
that model. A set where the category is ambiguous, or has variants with no
widest, does not have one.

A waypoint whose model is not in the load is treated as having no model (rules
2 to 4) and is reported in a warning.

## Goals

- An observation recorded with a model in the load is an event of that model's
  type.
- An observation is never filed under a model by a guess: a category that
  several loaded models have goes to the base data model unless the waypoint
  names one.
- The user sees, in the plan and after the load, how many observations each
  rule routed to each model, how many had no route, and how many belong to a
  model that is not in the load.
- A load that does not choose routing behaves exactly as today.

## Non-goals

- Moving events a previous load already created. The ledger marks them done;
  a later load with other models does not re-route them.
- Using the model for anything but the event type: patrol types, subjects and
  tracks are unchanged.
- Recognising events that another integration wrote to the site.

## Choosing what history to load (added 2026-12-14)

Routing decides which event type an observation becomes. The user also chooses
which history is loaded at all. The two choices are separate, with one
dependency: a model's history needs that model's event types on the site.

- **A model's box** means its event types are on the site after the load, as
  today. Unticking a model leaves out the observations whose waypoint names
  it: they are not routed elsewhere.
- **A category's box, under a ticked model,** means the history that would
  become that model's event type for the category is loaded. Unticking it
  leaves that history out and still creates the event type. Every category of
  a ticked model is ticked by default.
- **An observation is loaded only when its destination is ticked.** The
  destination is what the rule above gives: a model's set and a category.
- **A patrol follows its observations.** A patrol with observations, all of
  them left out by these choices, is not loaded, nor is its track. In the data
  seen so far no patrol mixes models. An independent incident is treated the
  same way.
- **Patrols with no observations** belong to no model and have a box of their
  own, ticked by default.
- A waypoint that names a model the dataset does not know (deleted in SMART)
  counts as naming none, with the warning described below.
- The dialog shows, beside each category, the event type it maps to and how
  many observations would go there, from counts the export writes. The plan
  shows what the site says, and how many observations and patrols each choice
  leaves out.
- These choices exist only with "The model each observation belongs to". That
  option is offered whenever a configurable model is ticked, one included.

## Approach

**Chosen: route in er-smart-sync's event type resolution.** Preflight and the
import receive the load's event type sets (configurable model uuid or none,
and the set's value prefix) and resolve each observation by the rule above.
smart-able already knows each set's prefix after the data model push and
passes them on. Membership of a category in a model is read from the site
(the set has an event type for it), so the import needs no model files.

Not chosen:

- *One import per model, from a bundle split by model.* A patrol can hold
  waypoints of several models, and the ledger and the patrol records are per
  patrol; splitting would create a patrol several times or need its own
  bookkeeping.
- *Decide the route at export and write it into the bundle.* The route depends
  on which models a load includes, which is chosen at load time.

## er-smart-sync

- `run_preflight` and `ImportOptions` take an optional list of event type sets,
  each `(configurable_model_uuid | None, prefix)`; `None` is the base data
  model. Without it, `event_type_prefix` works as today. The two are not given
  together.
- The CLI gets a matching repeatable option on `patrol-preflight` and
  `import-patrols` (builder's call on the spelling).
- `check_event_types` resolves each set on its own (exact match, widest
  variant, polygon types), then builds the route of every observed
  (waypoint model, category) pair. The import's resolver looks an observation
  up by its waypoint's model and its category.
- Findings:
  - today's blocking findings (unmatched, ambiguous, variants with no widest)
    apply to a category only when rule 3 is its last hope and fails with the
    base data model in the load, as now for a single set;
  - **warning** `observations_without_route`: the base data model is not in the
    load and rules 1 and 2 found nothing. Lists the categories and counts. The
    import skips these observations and counts them (`events_without_route`);
    a waypoint whose every observation is skipped creates no event;
  - **warning** `observations_of_unloaded_model`: per model not in the load,
    how many observations name it and where they went (category match, base
    data model, no route);
  - **information** in the report: per set, the number of observations routed
    by each rule.
- Each event's `smart_` details carry `configurable_model_uuid` when the
  waypoint has one, and `event_type_route`: `waypoint_model`, `category` or
  `base`.
- Statistics: the import counts events by rule; an observation without a
  route counts with today's unmapped observations. The per-model breakdown is
  in the preflight report.
- Bundle schema: a patrol waypoint may carry `configurable_model_uuid`, as an
  incident waypoint already does. Optional, so older bundles are read as
  before with every patrol waypoint unmarked. The two copies of the schema
  stay identical.

## smart-able

- **Export** (`export/bundle.py`): write `configurable_model_uuid` on patrol
  waypoints when the database has `source_cm_uuid`. The manifest counts gain
  `waypoints_with_model`, so a load can tell an export that predates this.
- **Dialog.** "Record patrols and incidents against" appears, as today, when
  more than one model is ticked and the load is not event types only. It gains
  a first option, "The model each observation belongs to", selected by
  default. The other options are the ticked models, as today.

  ```
  Models to load
    [x] Base data model
    [x] Herders            set name [Herders      ]
    [x] Research           set name [Research     ]

  Record patrols and incidents against
    [ The model each observation belongs to  v ]
      Herders
      Research
      Base data model
  ```

- **Options.** `options.history = "by_model"`; absent means today's behaviour
  (the first model takes the history). The server accepts it only with more
  than one model and a scope that loads history.
- **Load job.** After the pushes, pass every set (the first model's and those
  of `more_models`) to preflight and to the import. In a plan nothing is
  written, so the plan must still let preflight see the event types each push
  would create, for every set and not only the first.
- **Plan and load pages.** A routing table: one row per model with the counts
  by rule, a row for observations without a route. The two warnings above, with
  model names in place of uuids. When routing is chosen and the export has no
  `waypoints_with_model` count, a warning says the dataset must be extracted
  again for waypoint models to be used.
- **Help and locales.** `03-loading` (the option and the rule), `05-stops`
  (the two warnings), in en, es, fr, pt, sw.
- **Releases.** er-smart-sync minor release; smart-able pins it.

## Constraints

- Both repos are public: no partner or site names in code, tests, commits or
  docs.
- SMART 7.5 databases have no `source_cm_uuid`; SMART 8 leaves it empty for
  waypoints recorded before the upgrade and for some later ones.
- No write to a live site without approval; a plan first.

## Tests

- er-smart-sync: the rule table (each rule, a model not in the load, a category
  on two loaded models, no base data model), the findings and counts, the
  provenance fields, an old bundle, and single-prefix calls unchanged.
- smart-able: export writes the field; server validation of `history`; the load
  job passes the sets; dialog and page tests; the end-to-end plan with a base
  model and two configurable models that share a category.

## Left to the builder

- The names and shapes of the new parameters, CLI option and report fields.
- How the plan makes each set's planned event types visible to preflight.
- Wording of findings, dialog text and help.

## History by model always loads the base data model (added 2026-12-15)

Decided after the reviews: in smart-able a load that routes history by model takes the base data model as its first model.

- The dialog ticks and locks the base data model's box while "The model each observation belongs to" is the choice, and says why. Choosing one model to record against frees the box.
- The server refuses `history: "by_model"` unless the load's first model is the base data model and it has a configurable model.
- So every observation has an event type to go to: the case of an observation with no route does not arise in the app, and its note in the dialog and row in the plan's table are removed. A category on two ticked models always has the base data model to fall back to.
- The cost: the site gets the base data model's event types and event category even when only some models' history is wanted. Unticking the base model's categories keeps their history out; the event types are still created.
- er-smart-sync is unchanged: it keeps the general rule, and its warning for observations without a route, for use from the command line.
