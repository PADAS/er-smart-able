# Loading a dataset

A load puts one conservation area from one dataset into one site. Start it from the dataset page with **Load into EarthRanger** (on the Overview, or under **Loads** in the sidebar), choosing the conservation area, the site, the language of the labels, the models to load, the roster group rangers are picked from, and the event category.

## Plan, then confirm

Every load starts as a **plan**: a dry run that talks to the site but writes nothing. It shows what the real run would create, update or deactivate, the findings it would stop on, and the patrols it would import. Read it, then press **Confirm and load**. If the plan already shows blocking findings the button says where the run will stop; the run still writes everything before that point, so confirming is the normal way to make progress.

## The four stages

A run works through the stages in order. Each is idempotent: a second run redoes it harmlessly and reaches whatever is left.

| Stage | What it writes to EarthRanger |
|---|---|
| **Event types** | The event category and one event type per SMART category, with their fields and dropdown choices, from the data model (and the configurable model, if one was chosen). Existing types are updated, not duplicated. |
| **Patrol setup** | Patrol types, the universal patrol fields, the ranger subjects (one per SMART employee who patrolled), their membership of the roster group, and the station choices. Anything the API cannot do becomes a finding: teams, icons, permissions. |
| **Preflight** | Writes nothing. Checks that the site has everything the patrols need: patrol types, teams, subjects, event types, fields. |
| **Patrols and incidents** | The patrols themselves, each with its legs, members, track and events from its waypoints, and the independent incidents, each as events on no patrol with its photos and documents. A ledger records every patrol and incident as it lands, so a run can be resumed without duplicating anything. |

## The stop rule

After patrol setup and after preflight, the run stops if any finding is **blocking**. The load's status becomes `needs_attention` and the findings say what to do. Nothing written so far is undone. Fix the site, then press **Continue**: the run starts again from the first stage, which is quick because everything is already there, and reaches the patrols.

**Warnings** never stop a run. They record something worth knowing, such as a retired category or a waypoint whose events cannot be grouped.

Patrols that fail during the import do not stop the others. At the end they become one blocking finding listing each error; **Continue** retries only those patrols.

## Roster group {#load-roster}

The roster group is the EarthRanger subject group that rangers are picked from for a patrol. The load creates one subject for each SMART employee who patrolled and adds them to this group.

- **Leave it empty** to use the first group listed under **Patrol configuration › member subject groups** on the site.
- **Name a group** to use that one. It must already exist on the site: the load does not create it.

If none is named and the site's patrol configuration lists no group, the rangers are still created, and the load page gives you the step to [put them in a group](#finding-roster_group).

## Event category {#load-category}

The event category is the EarthRanger category that the event types this load creates go into. The default is `smart-<conservation area id>`, or `SMART` for a load with a configurable model: EarthRanger shows the category as "SMART" followed by the model's name. A load whose event type set has a name of its own, not the model's, gets `smart-<event type set name>`. When the site already has this load's event types, they stay in the category they are in and new ones join them there, whatever is entered here. The load page names that category once the plan is made.

## Several conservation areas in one site {#load-sets}

Conservation areas that use the same data model share its event types on a site, so one query covers all of them.

- **Without a configurable model**, every load into the site writes the same set of event types and dropdown lists.
- **With a configurable model**, loads with the same **event type set** name share one set. The name is the configurable model's name unless you change it. Give it another name to keep a model's event types apart from another model with the same name. Give two models one name to put them together.
- **With several models** in one load, tick each one under **Models to load**: the base data model, and any of the area's configurable models. Each model gets its own event types and its own event category, and the plan lists each model's event types under its name. When the load has patrols or incidents, **Record patrols and incidents against** chooses the one model whose event types they are recorded with. Within one load, each configurable model needs a set name of its own.

A load only adds to a set. It creates the event types and dropdown options the site lacks. What it does with the ones the site already has is your choice (see "Changes made on the site" below). It never deactivates an option or an event type, and never moves an event type to another category. So an option or event type removed from SMART stays active on the site until an administrator turns it off there.

If this conservation area's model differs from what the site already has under the same name, the plan lists the event types that differ, and warns when the load would add dropdown options to the site's lists.

A conservation area loaded before event types were shared keeps its own event types on that site. The load page says so, and the set name does not apply.

## History by model {#load-history}

When a load has a configurable model and patrols or incidents, **Record patrols and incidents against** offers **The model each observation belongs to**. It is the choice to begin with for a dataset extracted since smart-able kept the model of each waypoint. Each observation then goes to the event types of one model:

1. the configurable model that recorded its waypoint, when that model is ticked and has the category. SMART 8 records the model; older waypoints name none.
2. Otherwise, the only ticked configurable model that has the category.
3. Otherwise, the base data model. History by model always loads it, so every observation has an event type to go to: its box is ticked and locked while that is the choice.

A category that two ticked configurable models have goes to the base data model, unless the waypoint names one of them. An observation whose waypoint names a model that is not ticked is left out. It does not go to another model.

**History to load** lists, under each ticked model, the categories it would take and how many observations each holds. Untick a category to leave its history out; its event type is still created. A patrol or incident with no observation left to load is not created, and its track is not loaded. **Load patrols that have no observations** decides for the patrols that never had any. The counts in the dialog come from the dataset. The plan's **Observations by model** table says what the site's event types give each model, and what is left out.

## Changes made on the site {#load-existing}

After a load, an administrator may change the migrated event types on the site: add a field, rename an event type, reword or reorder dropdown options, turn one off. The load form asks what a later load does with **event types already on the site**.

- **Leave them as they are** is chosen unless you change it. The load writes nothing to an event type the site has: its name, its fields and whether it is active stay. The same holds for a dropdown option: its text, its place in the list and whether it is active stay. The load still creates the event types and options the site lacks.
- **Update them from SMART** replaces the name and fields of every event type that differs from SMART. Choose it when the SMART data model itself changed and the site should follow. A field added on the site is removed.

The plan lists every event type on the site that differs from SMART, with the fields only the site has and the fields only SMART has. It cannot tell which side made a change. Read the list before you run a load that updates.

When a load leaves the event types as they are and this conservation area's model has a field the site's event type lacks, the plan warns you. Add the field on the site, or plan again with an update.

A site that still has SMART event types in EarthRanger's older form (version 1) is the exception: choose **Update them from SMART** for its first load, so the load converts them. A load that leaves event types as they are does not convert them, skips the ones with the same value, and the readiness check then reports those event types as missing.

The choice covers event types and their dropdown lists. Patrol types and the universal patrol fields are set up as before.

## Loading part of a dataset {#load-part}

**What to load** in the load dialog has two choices.

- **The data model, patrols and incidents**, the default. Leave **Patrols and incidents from** and **to** empty to load every patrol and every independent incident, or set one or both to load only the patrols that start on or between those days and the incidents recorded on or between them. A patrol's observations, photos and track come with it; an incident's observations, photos and documents come with it. Dates are the conservation area's own, as SMART recorded them. A patrol SMART stored without a start date is left out of any window. A window narrows only the patrols and incidents: the load still sets up the whole data model, so the steps it asks an admin to do, such as creating teams, cover every team in the conservation area, including teams only older patrols used.
- **The data model only**: the event types, the patrol types and their fields, the rangers as subjects, and the patrol roster. That is what a team needs to start patrolling and recording in EarthRanger without bringing its history across. It still stops on anything an admin must do on the site first, such as teams to create.

A later load into the same site can widen the window or add the patrols and incidents. Anything already imported is skipped. The load page and the dataset's **Loads** page name what each load wrote, such as "Data model only" or "Patrols and incidents from 2023-01-01 to 2024-12-31".

## A dataset made from data model files {#load-model-only}

A load of a **Data model only** dataset has one stage, **Event types**. It creates the event types, their dropdown choices and the event category, and nothing else: no patrol types, no universal patrol fields, no rangers, no roster and no patrols. The load dialog does not ask what to load, the roster group or dates.

- One load can take several models: tick them under **Models to load**. Six configurable models can be one load, each into its own event type set.
- Nothing in your files is changed on the way: the event types are built from them exactly as you uploaded them.
- A full backup or Conservation Area export of the same area, uploaded later, is a **new dataset**. Its load into the same site finds the same event types, as long as the **event type set** name and the event category are left as they are. With **Leave them as they are** it keeps them and creates only what is missing; its plan lists any that differ. If someone gives either load another set name or category, the plan shows the event types as new: that is the sign to stop and check.

## Long runs and continuation

A run imports every patrol with its observations and photos first, then every patrol's tracks. The progress bar shows the phase it is in, how fast it is going, and the time left in that phase.

How long a run takes depends on how fast the EarthRanger site writes, not on smart-able. Each observation takes about 0.8 seconds, and track points add a little, so a conservation area with 70,000 observations takes about a day. Two loads into two different sites run side by side at full speed; two into the same site would only slow each other.

A Cloud Run job may run for at most 24 hours, so at 22 hours the job stops taking new patrols, finishes the one in flight, saves its ledger, and starts a new execution of itself. The load's status is `continuing` while that happens and the page names the continuation it is timing. Nothing is lost and nothing is imported twice. A load may continue up to ten times before it is marked failed; that is far more than any dataset needs.

If a job is killed outright, by an outage for example, it cannot report. The load keeps its last status until its hold lapses, about 25 hours after the job started, and then the page offers **Continue**, which resumes from the ledger.

## Giving rangers accounts {#rangers-accounts}

Patrol setup creates one subject per SMART employee who appears on a patrol or is still employed, and the import puts their patrols, tracks and reports on it. A ranger who then uses EarthRanger Mobile needs a user account **linked to that subject**: a user's tracks go to its linked subject, and the events they report carry it as *reported by*. Without the link, their first login creates a second subject and the history splits.

The load page's **Rangers** section, and the dataset's **Match rangers** page (which shows the most recent load that reached patrol setup), list every one of those people, with the name exactly as it is on the site, whether the person is still active in SMART, and two patrol counts: on the patrols this load imports (its date window, if one was set) and in the whole dataset. A still-employed ranger with no patrols shows 0, and a data-model-only load, which imports no patrols, shows only the whole-dataset count. The CSV download has the same rows plus an empty email column.

A row marked *employee record deleted in SMART* is a patrol member whose employee record no longer exists; its subject is named by an identifier. Nobody can sign in as it, so it needs no account.

To give a ranger an account, in Django admin open **Users › add**, enter the name as listed, and in the **linked subject** field pick their subject by that name. Do this before they sign in. The link can only be made from the user side today, and only by an admin.

If accounts are created another way, make sure the user's first and last name match the subject name exactly and that the ER Track source provider's subject setting is "use existing": EarthRanger then links the subject on the ranger's first login by matching the name. A name that differs by a letter gets a new, empty subject instead.

## Plan again and delete

**Plan again** runs a fresh plan for a load that is planned, stopped, failed or done, for example after fixing the site, to see what is left. **Delete this load** removes smart-able's record of the load, its ledger, plan and log. It removes nothing from EarthRanger.

Only one load of a given conservation area into a given site can be active at a time. Starting another is refused until the first finishes or stops.
