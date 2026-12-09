# A dataset made from data model files alone

Ticket: ERCS-8984 (escalated as GUNDI-6029). Related:
`2026-11-19-shared-event-type-sets-design.md` (event type sets) and
`2026-11-19-keep-site-event-types-design.md` (keep or update).

## Purpose

A partner leaving SMART for EarthRanger often sends support only what
SMART's "export data model" produces: one data model XML and one XML per
configurable model. One partner sent one data model and
five configurable models, and no backup. They want those models as event
types on their site so field teams can collect in EarthRanger directly.

Today smart-able makes a dataset only from a SMART backup or Conservation
Area export. With model files alone, the only route is
`er-smart-sync datamodel --from-file` on a command line, which is why the
ticket was escalated to engineering.

After this change, anyone who can use smart-able uploads the model files,
looks at the model in the Data model tab, and loads its event types into a
registered site through the same dialog, plan and confirmation as any
other load.

## What was decided

- The upload becomes **a dataset like any other**: listed, shared, opened,
  loaded, deleted, seen in support view. It is marked as holding a model
  only.
- **The partner's files go to EarthRanger exactly as sent.** They are not
  parsed into tables and written out again.
- **A load of such a dataset writes event types, their choices and event
  categories, and nothing else.** It has one stage. It does not write
  patrol types, the universal patrol fields, subjects or a roster.
- A partner may later upload a full Conservation Area export for the same
  migration. That is **a second dataset**, and its load into the same site
  finds the event types the model-only load made. Nothing prevents this,
  and nothing extra is needed for it beyond the rule under "A later full
  export" below.
- A model-only dataset **cannot be turned into a full one** by uploading a
  backup into it, nor the reverse.

## Goals, non-goals, anti-goals

Goals:

- Support staff serve a request like ERCS-8984 without engineering.
- The model-only path and the backup path give the same event types for
  the same model, so the two can follow each other on one site.

Non-goals:

- Patrol types, teams, stations or rangers from files. They are not in
  the model XML.
- Editing or merging models in smart-able.
- More than one data model in a dataset. One dataset is one conservation
  area's model.
- Loading several configurable models in one load. Five models are five
  loads, as for a backup dataset.
- Area (polygon) event types, which the same ticket asks about. That is a
  setting on an event type in EarthRanger.

Anti-goals, which would make this a failure even if it works:

- A model-only load writing patrol configuration to a site that asked
  only for event types.
- EarthRanger receiving XML that differs from what the partner sent.
- A later full load creating a second copy of the event types because the
  two paths named them differently.

## How things work today, in brief

- `POST /api/datasets` creates a dataset for one `.zip` or `.bak`, stored
  as one object. The extraction job (`web/job.py`) runs `./smart-able all`
  on it and publishes `site/` (the browser and its JSON) and `export/`.
- `export/<dir>/` holds `datamodel.xml`,
  `configurable_model_<uuid>.xml`, `datamodel.json` (the Data model tab's
  content, built from SMART's tables by `export/datamodel_json.py`) and
  `bundle/`. `describe_export` reads each `bundle/manifest.json` into the
  dataset's `export` list, which the load dialog reads.
- A load (`web/load_job.py`) has four stages: `datamodel`,
  `patrol_datamodel`, `preflight`, `import`. `ErSmartSyncMigration` reads
  the bundle when it is constructed. Scope `datamodel` stops after the
  second stage, which still writes patrol configuration.
- The push itself, `push_datamodel_files`, takes the bundle as an
  optional argument.
- The web image holds only `web/` and the browser page. `export/` is in
  the job image alone.

## Approaches

Three were considered.

1. **Rebuild SMART's tables from the XML**, then run the normal pipeline.
   Nothing downstream changes. But EarthRanger would receive XML that we
   regenerated, so a gap in the round trip silently changes a partner's
   event types; the load would still write patrol fields; and it is the
   most work.
2. **Keep the XML and write an empty bundle**, so the load runs unchanged.
   The files go as sent. But the patrol-configuration stage still runs and
   writes the universal patrol fields, and the dataset claims a patrol
   history it does not have.
3. **Keep the XML and make the load know a model-only dataset.** The files
   go as sent, the load runs one stage, and the dialog and plan show only
   what applies. It costs changes in the load job, which assumes a bundle.

**Chosen: 3**, by Chris. It is the only one that writes just what the
partner asked for.

Options 2 and 3 share one cost: the Data model tab's JSON needs a second
builder that reads XML. See "Keeping the two builders in step".

## The dataset

A dataset document gains `kind`: `"model"` for these, absent for every
existing dataset, which reads as a backup. `kind` is set at creation and
never changes.

`_public` returns `kind`, so the pages can tell.

### Creating one

`POST /api/datasets` accepts `kind: "model"` with:

| Field | Rule |
| --- | --- |
| `filename` | Ends in `.zip`. Otherwise `400 upload_not_model`. The browser always sends a `.zip` (below). |
| `ca_id` | The conservation area's code: 2-30 letters, digits, `-` or `_`, the same pattern as an event category. Otherwise `400 ca_id_invalid`. Stored on the dataset. |
| `name`, `size`, `content_type` | As today. |

Without `kind`, the request behaves exactly as today, including the
`.zip`/`.bak` rule.

The dataset still has one stored object, and it is always a `.zip`, so
download, delete, retention and upload-again work as they do now. The
storage rule and `EXPIRING_SUFFIXES` expire `.zip` and `.bak` only, which
is why a lone `.xml` is not stored as it is.

The data model XML carries no conservation area code or name, so the
upload asks for the code. It is the area's name in the app as well, and
the default event category of a load without a configurable model
(`smart-<code>`, as today).

### The upload dialog

The dialog gains a choice at the top, with the backup as the default:

```
Upload
  ( ) A SMART backup or Conservation Area export
  (•) Data model files only

  Name                     [ DEMO data model           ]
  Conservation area code   [ DEMO    ]
                           Use the code the area has in SMART, so a
                           later full export lands in the same place.
  Files                    [ Choose files ]  datamodel.xml and 5 more
                           One data model XML, and any configurable
                           model XMLs. Or one .zip holding them.

                                          [ Close ]  [ Upload ]
```

- The file chooser allows several files for this choice, and accepts
  `.xml` and `.zip`: either any number of `.xml` files, or one `.zip`.
- One `.zip` is sent as it is.
- One or several `.xml` files are packed in the browser into one
  uncompressed `.zip` named after the dataset, and that is sent. This is
  my call: it keeps the dataset at one stored `.zip`, so nothing about
  storage, retention or download changes. Model files are small (that partner's
  six total under 1 MB).
- A mix of `.zip` and other files, or anything not `.xml` or `.zip`, is
  refused in the dialog before anything is sent.

### Intake: what the job does

`POST /api/datasets/{id}/extract` starts the same job as today, so the
statuses, the live log, the timeout and failure handling are the ones
people know. For `kind: "model"`, `job.main` does not run
`./smart-able all`. It runs the intake, a new module in `export/`
(`export/model_files.py`), which:

1. Reads the upload, a `.zip`, where it is stored: the zip's directory
   and then its model files, each within the size limits, and never a
   copy of the whole upload. Takes every `.xml` in it at any depth
   and opens a `.zip` inside it one level down (SMART exports a
   configurable model as a `.zip`). Other files are ignored and named in
   the log.
2. Sorts each XML by its root element: `DataModel` or
   `ConfigurableModel`, whatever the namespace version.
3. Refuses the upload, with a message that says what to do, when:
   - there is no `DataModel` file, or more than one;
   - a file is not well-formed XML, or has another root element;
   - a file holds what no SMART export holds: a document type
     declaration, a processing instruction, a root element in a namespace
     that is not one of SMART's (a root with no namespace is allowed), or
     an element of a namespace other than its root's (XHTML or SVG, say). The files are stored and
     served as uploaded, so these are refused before anything is built
     from them;
   - two configurable models have the same name;
   - a configurable model refers to a category or attribute key the data
     model does not have. The message names the model and the first few
     keys. This catches files of two areas sent together, which would
     otherwise make wrong event types without a word (my call);
   - the upload is a SMART backup or Conservation Area export. Those are
     recognised as today's extraction recognises them, and the message
     says to upload it as a backup instead.
4. Writes `export/<ca_id>/`:
   - `datamodel.xml`: the partner's file, byte for byte;
   - `configurable_model_<uuid>.xml`: each partner's file, byte for byte;
   - `datamodel.json`: built from those files (next section).
   There is no `bundle/`.
5. Writes `site/` with `index.html`, `data/meta.json`,
   `data/datamodel.json` (a list with this one area, as
   `merge_site_datamodel` writes it) and `export/<ca_id>/*.xml`, the
   copies the tab's Download links point at. None of the other data files
   are written.

A refusal is the job's `failed` status with the message as its error, as
for an extraction that fails today.

**A configurable model's name.** It is the `<name>` in the model's
default language (its `<language is_default="true">`), read as the table
builder reads a model's label. A model with no `<name>` is named after
its file, without the extension: the table builder falls back to the
model's SMART uuid there, which the XML does not carry (my call).

**A configurable model's uuid.** The XML has none on its root. The intake
gives each model a uuid derived from its name (uuid5 over the name in the
model's default language, normalised as a set name is in
`findings._normal_set_name`). The same model uploaded again gets the same
uuid, so a load's `configurable_model` option stays valid across an
upload-again. This uuid is internal to smart-able: the event types on the
site are keyed by the set name, not by it.

**The dataset's `export` list.** One entry, in the shape `describe_export`
gives, with what a model has and zeros for the rest:

```
{"ca_id": "<code>", "dir": "<code>", "name": "<code>",
 "languages": [...], "default_language": "...",
 "configurable_models": [{"uuid": ..., "label": ...}],
 "patrols": 0, "waypoints": 0, "incidents": 0, "observations": 0,
 "attachments": 0, "attachment_kinds": {}, "timezone": null,
 "model_only": true}
```

The languages are the data model's `<languages>`.

**The default language.** A data model XML lists its languages and marks
none as the default; only a configurable model does. So (my call):

- if the upload has configurable models, they all mark the same default,
  and the data model lists it, that language is the default;
- otherwise it is the first language the data model lists, which is
  where smart-able's own export puts the default.

It is only the language the load dialog preselects. The dialog shows the
choice, and a model with several languages gets a line under it: "Choose
the language the site should show. A later full export should be loaded
with the same one." A later full load in another language is not
harmful: with the default it keeps the event types as they are, and its
plan lists them as differing.

The dataset's `cas` is that one area. Its `counts` hold `categories`,
`attributes` and `configurable_models` and none of the patrol keys, so
the pages that print patrol counts when `counts.patrols` is present print
nothing for it.

### The Data model tab's JSON, from XML

`export/model_files.py` builds `datamodel.json` in the shape
`build_datamodel_json` returns: `ca`, `ca_id`, `ca_name`, `dir`,
`default_language`, `languages` (with label coverage), `categories`
(nested), `attributes` (by key), `configurable_models` (with the options
each keeps) and `files`.

- `ca` is null: the files carry no conservation area uuid.
- Anything else the XML does not carry is null or absent, and the tab
  must render without it. The builder lists each such field in the module
  so the difference from the table builder is written down.
- A configurable model's `label` is its name in its default language.
  This is the value a load uses as its default set name, so it must be
  read exactly as the table builder reads a model's label. See below.

### Keeping the two builders in step

One test holds this. The test suite's synthetic SMART database is
exported by the existing path, which writes `datamodel.xml`, the
configurable model XMLs and `datamodel.json`. The test feeds those same
XML files to the intake and compares:

- the two `datamodel.json` documents, field by field, except the fields
  the module lists as not carried by XML. Label coverage is one of them:
  the table builder counts labels of patrol transports, mandates,
  stations, ranks and teams too, and the XML builder counts model
  elements only;
- each configurable model's `label`;
- the `export` entry's `languages`, `default_language` and model labels.

A field added to one builder and not the other fails this test.

### What the browser shows

`site/data/meta.json` for a model-only dataset carries `model_only: true`,
the one area in `cas`, and the current `data_format`. With that flag,
`browse/index.html`:

- shows the Data model tab and the Help entry for it, and no other tab;
- opens on the Data model tab;
- fetches `meta` and `datamodel` only.

The tab's "Download" links serve the partner's own files. Everything
under a dataset's `export/` is served as a download (`Content-Disposition:
attachment`, `nosniff`, a sandboxing CSP), never as a page, whatever
spelling of the path was asked for (the path is cleaned once, as the
store cleans it, and that spelling decides): the XML is its
uploader's own bytes, and shown as a page from the app's origin a script
in it would run as whoever opened the link.

### The dataset's page in the app

- The list and the dataset page show "Data model only" where a backup
  dataset shows its patrol, waypoint and observation counts. They show
  the number of categories, attributes and configurable models instead,
  from `counts`.
- "Download backup" reads "Download files". Delete and share are
  unchanged.

### Uploading again

`POST /api/datasets/{id}/upload` for a model-only dataset takes a `.zip`
and replaces the model files, with the same rules and the same
browser packing as the first upload. The conservation area code does not
change.

Crossing kinds is refused before anything is sent:

- a `.bak` into a model-only dataset: `400 upload_not_model`;
- for a `.zip` the server cannot tell at this point, so the intake
  refuses a backup (above).
- the other way round, a `.zip` of model XML uploaded as a backup fails
  today inside the `smart-able` script, and the dataset's error is only
  "smart-able exited with 1". `job.main` gains a check before it runs the
  script: a `.zip` with no SMART database or Conservation Area export in
  it, and at least one `DataModel` or `ConfigurableModel` XML, fails with
  the error "These are data model files. Upload them as data model files,
  in a new dataset."

**The language of these messages.** A job's error is English text stored
on the dataset and shown as it is, as every extraction error is today.
The intake's refusals and the check above are the same: no error codes
and no translations for them. The two new API codes, `upload_not_model`
and `ca_id_invalid`, are translated like every API code.

The dialog for a model-only dataset says that a full export belongs in a
new dataset.

## The load

### Creating one

`POST /api/datasets/{id}/loads` for a dataset of `kind: "model"`:

- `scope` defaults to `datamodel`. `scope: "all"` is `400 no_patrols`, as
  it already is for an area with nothing to load.
- `roster_group` is ignored and stored as null.
- `since` and `until` are refused as they are for any `datamodel` load.
- `language`, `configurable_model`, `event_type_set`, `event_category`
  and `existing_event_types` behave exactly as today, with the same
  defaults: the set name is the model's label, the category is
  `set_category(set name)` or `smart-<code>`, existing event types are
  kept.

The stored load carries `options.model_only: true`, so the job and the
pages do not need the dataset to know what kind of load it is.

### Running one

`Runner` runs the `datamodel` stage and stops:

| Mode | Ends as |
| --- | --- |
| plan | `planned`, with the plan of what the push would write |
| run | `done`, or `needs_attention` if a finding blocks |

- The stages list of such a load is `("datamodel",)`. The load page's
  stage table shows that one row.
- `ErSmartSyncMigration` is constructed without a bundle for these
  loads: no bundle is read, no import ledger is opened, no patrol id
  namespace is made, and `push_datamodel_files` gets `bundle_dir=None`.
  The model XML is read from `export/<dir>/`, where the bundle's parent
  is today.
- The job fetches `export/<dir>/` as it does now. There is simply no
  `bundle/` in it.
- er-smart-sync opens model files as UTF-8 text. The intake accepts any
  encoding the XML parser reads and keeps the bytes, so a file in another
  encoding (UTF-16, Latin-1) is handed to the library as the same text in
  UTF-8, in a temporary folder for that push. The dataset's file is not
  touched, and a file already in UTF-8 is used as it is.
- `build_plan` gets empty patrol-configuration and patrol inputs. The
  plan shows the event types, the event category and the event types that
  differ from the site, as any plan does. It shows none of the patrol
  sections: the page hides the universal patrol fields, the patrol
  choices, the subjects, the roster line and the patrols by
  `options.model_only`, since `build_plan` emits some of them even from
  empty inputs.
- The dropdown choices of event types are in no plan today, for any
  load: they are counts on the stage's row (`choices_created` and the
  rest). That stays as it is. A plan section listing them is not part of
  this change.
- The findings that concern the token, the set and event types that
  differ apply unchanged. No finding about rosters, rangers or patrols
  can arise.

How to give `ErSmartSyncMigration` its two shapes (one class with the
bundle optional, or a small sibling class for model-only loads) is the
builder's choice. The methods the model-only path never calls must fail
loudly if called, not return empty results.

### The load dialog and page

For a model-only dataset the dialog:

- does not offer "what to load": it says the load creates event types and
  their choices;
- does not show the roster group or the date window;
- keeps the site, the language, the configurable model, the set name, the
  event category and keep-or-update.

The load page shows the one stage and the same plan and findings boxes.

## A later full export

This is expected, and it works without a link between the two datasets,
because a load names what it writes from the site's side:

- an event type's value is the set's prefix plus the category's key in
  the data model;
- the set's prefix comes from the set name, which defaults to the
  configurable model's name; without a model it is the fixed prefix;
- the event category defaults to `set_category(set name)`, or
  `smart-<code>` without a model.

So a full load of the same model into the same site resolves to the event
types the model-only load created. With the default, it keeps them as
they are and creates what is missing (among them the inactive event types
for retired categories that old observations use). The plan lists any
that differ.

What this needs from the change:

- The intake reads a configurable model's name exactly as the backup path
  does. The test under "Keeping the two builders in step" holds it.
- The upload asks for SMART's own area code and says why.

What it does not protect against, as today between two backup datasets:
someone giving one of the two loads a different set name or event
category. The plan shows the event types as new in that case, which is
the signal.

## Words in the app, and translations

Every new string is added to all five locale files (`en`, `es`, `fr`,
`pt`, `sw`), as `2026-11-17-language-support-design.md` requires and
`tests/test_web_i18n.py` checks. Each new error code gets its message in
each locale.

The help pages gain a short section, in all five languages:

- `01-overview.md`: a dataset can be made from data model files alone,
  and what it can and cannot do;
- `03-loading.md`: a load of such a dataset creates event types only; a
  full export later is a new dataset and finds the same event types.

The getting-started guide is not changed.

## Tests

- Intake: one data model alone; with configurable models; a `.zip`
  holding a configurable model `.zip`; an unnamed configurable model;
  each default-language case; each refusal and its message; the files in
  `export/` and `site/export/` equal the uploaded bytes.
- The backup path's new check: a `.zip` of model XML uploaded as a backup
  fails with the message above, and a real backup is not affected.
- The two-builder test described above.
- Web: creating with `kind: "model"` and each validation; the default
  request unchanged; upload-again rules; `_public` carries `kind`.
- Load: a model-only load plans and runs one stage against the fake
  site, and the fake site receives event types, choices and categories
  and no patrol type, patrol field or subject call.
- Follow-on: on the fake site, a model-only load of the synthetic model
  and then a full load of the synthetic backup with default options. The
  full load creates no event type the first one made, and the site has
  one set.
- Browser: with `model_only`, only the Data model tab is offered and
  only `meta` and `datamodel` are fetched (`tests/js`).
- The browser-side packing: a `.zip` it writes is read back by Python's
  `zipfile` with the same names and bytes.

## Left to the builder

- The shape of `export/model_files.py` and how `job.main` branches.
- One class or two for the migration object.
- How the browser writes the uncompressed `.zip` (a small writer in
  `web/static`, no new dependency and no build step).
- The exact wording of messages and help text, in the app's plain style.
- Whether the web tier can refuse an obviously wrong upload earlier than
  the job does. It has no `export/` code, so the job's refusal is the
  required one.

## Not in this change

- Serving ERCS-8984 itself. That partner can be served now with
  `er-smart-sync datamodel --from-file`; this change is so the next such
  request does not need engineering.
- Deployment changes. No new service, job, bucket rule or variable is
  needed: the job image already holds `export/`.
