# Design decisions

Choices that shaped smart-able, with what would reopen them. Newest first.

## 2026-10-06: Profiles are shown as a flow and on the map, not as a network

**Context.** SMART Profiles has native graph features: typed entity-to-entity
relationships (`i_entity_relationship`, `i_relationship_type`), a link-chart
style table (`i_diagram_*`), and patrol-to-record motivations
(`i_patrol_record_motivation`). The question was whether the browser should
draw entities and records as a network.

**What the data showed.** The only Profiles data available was from the
Philippine Lawin sites (Region 5, SMART 7.5.4). There, one Profile named
"Threat/Response Tracking" holds 674 entities that are individual threat
sightings, 173 records that are response actions, and 187 entity–record
links. Every native graph table is empty. The entity–record graph has 132
components, of which 121 are a single entity joined to a single record; the
largest, 37 nodes, is two coordination-meeting records that each tie 16 and
23 threats together. Attachments are never shared between nodes. What the
data does have is a workflow: 667 of 673 located entities sit on a patrol
waypoint, each carries a priority, a status, and a planned response from
small lists, and some have a record documenting the response.

**Options considered.**

1. A flow (Sankey) view: entity type → each list attribute the Profile's
   types share → the source of the latest record. Answers the manager's
   questions ("how many Level 0 threats have no action yet") and scales with
   entity count. **Built.** The stages are discovered from the data (LIST
   attributes defined by every entity type, with 2–12 values), so another
   Profile's lists work without code changes.
2. Ego graphs in the entity and record drawers, drawn with inline SVG: the
   opened item in the centre, its patrol, records, sibling entities, and any
   SMART relationships around it. Generalises to the designed use of Profiles
   (people and vehicles with relationships) but, on Lawin data, shows almost
   nothing for most items. **Deferred.**
3. A map layer: entities as squares on the existing map, coloured by type or
   by any shared list attribute, with the existing time filter on their
   creation date. Cheapest, since the map, markers, and drawers exist.
   **Built.** Positions come from a `POSITION` attribute (Lawin) or from
   `i_entity_location` (generic), so both styles of Profile draw.

**What would reopen option 2.** A backup whose Profiles data has rows in
`i_entity_relationship`, or records that routinely link several entities,
or a Profile that tracks persistent subjects rather than sightings. When one
arrives, `./smart-able extract` on it and the queries in this entry (entity–
record degree, component sizes, relationship counts) say whether an ego graph
would show anything. The record and entity drawers already have the data an
ego graph needs (`recs` on entities, `D.recEnts` for the reverse) and the
Back-button navigation it would use.

## 2026-10-06: Credentials are left out of the Parquet by default

SMART stores a bcrypt hash of each user's desktop password in
`employee.smartpassword` and SMART Connect logins in
`connect_account.connect_pass`. The Parquet is what gets shared with
analysts, so those columns are excluded unless `--keep-credentials` is
passed. The database copy and the CSV in `work/` are raw and keep them.
Reopen if a Load step needs to migrate logins, which the flag already allows.

## 2026-10-06: Conservation Area exports are read directly, typed from a schema snapshot

An export's table dumps carry column names but no types, so
`extract/smart_schema.tsv` (the 7.5.4 schema, from JDBC metadata) supplies
them, and `extract/check_schema.sh` warns about every table or column that
differs from the snapshot on any input. Reopen when an 8.x backup is
extracted: its warnings list the deltas, and the snapshot should then be
regenerated from it once the browser handles them.

## 2026-11-18: A bundle's tracks are one per line, read a patrol at a time

A load read the bundle's `tracks.json` whole, which takes about 4.5 times
the file in memory; an area with an 801 MiB file could not be planned in the
load job (GUNDI-5944). An import only ever needs the tracks of the patrol it
is on. So bundle version 2 writes the tracks one per line, a patrol's lines
together (`tracks.jsonl`), with each patrol's byte range and counts in
`tracks.index.json`, and er-smart-sync reads a patrol's lines when it
imports that patrol. Memory no longer grows with the area
(`docs/load-performance.md`).

One file per patrol was the simpler reader, but a large area would be tens
of thousands of small objects to upload, list and download. Parsing the one
`tracks.json` as a stream needed no new layout, but it cannot jump to a
patrol, so every worker and every retry would scan the file again.

er-smart-sync still reads version 1, with the memory it needed before, so a
dataset extracted earlier loads without being touched; re-extracting it
writes version 2. A track is now checked when its patrol is imported, so a
bad one fails that patrol and not the bundle. Reopen if `patrols.json`,
still read whole, becomes the next thing too big to hold.

## 2026-11-19: Conservation areas share event types by their configurable model's name

A country's SMART deployment is many conservation areas with one model per
region, all loaded into one site. Each area's copy of a configurable model
has its own uuid, and the uuid was part of every event type value and
choice list name, so two areas of one region each wrote 18 event types and
22 lists of the same content and no query spanned them: about 3,000 event
types for 168 areas (GUNDI-5946). Without a configurable model the areas did
share, but each load deactivated the options its own model lacked and moved
every event type into its own category.

A load with a configurable model now has a set name, the model's name
unless the operator changes it, and a key made from that name stands where
the uuid stood (`findings.set_key`). Areas with one name write one set.
Every push is additive (er-smart-sync's `additive`): nothing is
deactivated, an existing event type keeps its category, and new ones join
it.

Not a hash of the model's content: one edited option in one area would
start a new set, and the operator could not see why. Not one set for the
whole site: regions keep different species lists. Sets written under a
model's uuid before this change are left as they are, and a load that
finds one keeps using it, so events already imported stay valid; merging
them into a shared set is not done.

Reopen if two regions give different models the same name and the plan's
warning (`shared_set_changes`) proves too easy to miss.

## 2026-11-19: A load leaves the event types a site already has

After a first load an administrator changes the migrated event types on
the site, then loads more patrols or another conservation area. Every load
pushes the data model, and the push replaced the name and the whole schema
of an event type that differed from SMART, so a field added on the site was
gone after the next load, with nothing in the plan to say so (GUNDI-5949).

A load now has a choice for event types the site already has, and the
default is to leave them: the push runs in er-smart-sync's `create-only`
mode, which creates the event types and options the site lacks and writes
nothing to the rest, their active state included. The other choice updates
them from SMART, as every load did. In both, the plan lists each event type
that differs with the fields on each side, and warns: before an update,
that those event types are replaced; before a keep, when SMART has a field
the site's event type lacks. A load made before the choice existed runs as
an update, which is what its plan showed.

Not a merge of SMART's fields with the site's: the push cannot tell a field
added on the site from one removed in SMART, and guessing would either
bring back what SMART dropped or drop what the administrator added. Not a
load of patrols alone: a load that leaves existing event types does that
and still creates the ones that are missing. Patrol types and the
universal patrol fields are outside the choice.

Not established: whether a site accepts an event whose details carry a
field its event type lacks, which a keep load can import. It is checked by
hand on a test site before release; if the site refuses such events,
`event_types_missing_fields` becomes blocking.

Reopen if operators need SMART's new fields and the site's added fields in
one event type often enough that adding fields by hand does not do.

## 2026-11-20: One sidebar for the app and the data browser

Getting from a dataset back to the list was clumsy and different in each
place: a breadcrumb line on the dataset page, one "Back to dataset" link on
the browse pages. The two are separate documents with separate navigation,
so a dataset's data and its migration read as two applications.

A left sidebar replaces the app's top band, its breadcrumb line and the
dataset's tabs, and the browser's band and list of views. Outside a dataset
it lists Datasets and Sites. Inside one it shows only that dataset: a link
back to the datasets, its Overview, then two groups, Data (the browser's
eight views) and Migration (Loads, Match rangers, Backup). Theme, language,
help and the account sit at its foot. Sites became a page of its own, and
the browser's "Overview" is named Summary so the dataset has one Overview.

The browser stays its own self-contained document, because it also opens
from a local folder with no server. The sidebar's entries and markup are
one file, `web/static/nav.js`, with `nav.css`; the app loads them and the
browser carries a copy between markers, written by `scripts/sync_nav.py`
and compared byte for byte by a test. From a folder the browser shows the
Data group and the fold control and asks no server for anything. The
browser's pages stay in English; only its sidebar follows the reader's
language, and says so beside the Data heading. `quirks.html` keeps a plain
band with a link back: it is a reference page opened in its own tab.

Not the top band with Datasets and Sites links added and a breadcrumb in
the browser: small, but the tabs and the browser's views would stay two
separate things. Not a sidebar only inside a dataset: two styles of
navigation in one app. Not the browser's views nested under a "Browse"
entry: three levels deep, and "Rangers" twice. Not the browser moved into
the app: a much larger change that ends its use from a folder.

The app has a slim band again above the sidebar, with the EarthRanger
lockup and the app's name, so every page says whose it is. The band holds
nothing to do: navigation, theme, language, help and the account stay in
the sidebar, whose own lockup and name are hidden. The browser carries the
same band, so the two read as one application; served by the app its
lockup leads back to the datasets.

The version is at the sidebar's foot, under the account, always in sight:
in the account menu nobody looked for it, and in the band it was clutter.
The fold control keeps its line at the sidebar's head, which is named
"Resources" so the line does not read as an empty one.

Reopen if the copy in the browser drifts despite the test, or if the page
load between a Data view and a Migration page is felt in use; then the
browser moves into the app.

## 2026-11-20: A migrated patrol's track belongs to its leader only

SMART records one track for a patrol leg, not one for each person on it.
The import gives that track to the leg's leader, or to the first member
when the leg has no leader, and writes the leader, the members and the
team on the leg. EarthRanger's team patrol view computes each tracked
subject's distance from that subject's own track, so on a migrated leg
the leader has a distance and the other members have none (GUNDI-5947,
checked on a staging site: 6 of 8 sampled leaders had track points in the
leg's time range, and none of 29 other members).

Tracking the leader only is enough. The import does not copy the leg's
track to every member.

Not a copy for each member: it multiplies the track points by the size of
the team (about four times for LAWIN), slows every load, needs a backfill
of the areas already loaded, and shows as recorded movement what SMART
never recorded for that person.

A report that needs distance for each member takes it from the leg: its
leader's track, credited to the members the leg names. Which fields the
EcoScope effort report reads is not established (GUNDI-5962).

Reopen if a report or the web app can only credit a member from that
member's own track and neither can be changed.

## 2026-11-23: A ranger's sex is migrated; the birth date is not

SMART's `employee` table holds each person's sex (`gender`, `M` or `F`)
and birth date. The bundle now carries the sex as `sex` on each employee,
and the import writes it to the ranger subject's `additional.sex`, so a
report can break patrol effort down by it. The bundle keeps SMART's value
as recorded; the subject gets EarthRanger's own, `male` or `female`.
Nothing is inferred when SMART has none. Until this date the
bundle carried neither field.

The birth date stays out. In the one backup seen (LAWIN), 121 of 285
birth dates are `1950-01-01` and more sit on other 1 January dates, so an
age computed from it is wrong for about half the staff. It is also more
identifying than the sex, and anyone who can read subjects on the site can
read `additional`.

Reopen the birth date if a site records real ones and has a report that
needs age.

## 2026-11-24: A dataset's backup can be uploaded again

The owner uploads a backup again from the dataset's Backup tab: the same
file once the stored one has been deleted or has expired, or a newer
backup of the same SMART database. Before this the only way to extract
again without the stored file was a new dataset, which loses the loads
listed for the old one.

The new file is pending until it is stored and an extraction is asked
for. Only then does the dataset name it, its expiry start again, and the
file it replaces go. An upload that is abandoned therefore changes
nothing: the dataset keeps its backup, its data and its status. The
extracted data is replaced when the extraction finishes, as with
Re-extract.

Each attempt is stored under a name of its own (`pending_object`: a
random prefix on the file's name), apart from the name shown
(`source_name`). So a file sent under the stored backup's name does not
write over it, and an attempt that was never sent is not mistaken for a
stored one. The pending file takes the stored one's place in the same
transaction that claims the extraction, so a request that loses the
claim has replaced nothing. Files the dataset no longer names are listed
on it (`dropped_objects`) inside those transactions and removed
afterwards. A first upload is still stored under its own name.

It is refused while the dataset is being extracted or a load is working,
for the reason Re-extract is: a load reads the bundle the extraction
replaces.

Not checked: that the new file is the same SMART database. The dialog
says to use a new dataset for a different one. A different database
would leave loads listed for conservation areas the dataset no longer
has.

## 2026-11-30: An extraction whose job died is marked failed when its page is read

A job that is killed outright (out of memory or disk, its time limit)
records nothing, and the dataset read "running" until the hold lapsed,
2.5 hours on. Found when a 19.9 GB backup was uploaded: the job has
16 GB, which on Cloud Run is also its disk, and it died in the download.

When a dataset's page is read and it is still queued or running, the app
asks Cloud Run about the execution it names. If that has ended without
succeeding, the dataset is marked failed with what Cloud Run says of it,
in a transaction that checks it still names that execution and is still
waiting. Claiming a new run clears the execution, so a new run is never
failed for the one before it. The list of datasets does not ask: one
lookup per dataset per reader is kept to the page where someone waits.

`roles/run.developer`, which the runtime account has to start the job,
also reads executions. No change to the infrastructure.

## 2026-11-30: The extraction job unpacks from storage only what it reads

The job copied the uploaded zip to its disk and unzipped all of it. Its
disk is its memory (16 GB), so a 19.9 GB backup killed it in the copy.
That backup held 0.1 GB of database and 19.8 GB of incident photos,
which the extraction never reads: `extract/decrypt_filestore.sh` looks
only in `patrol/` and `intelligence2/attachments/` of the filestore.

The job now opens the zip where it is stored and unpacks, by ranged
reads, the files the extraction reads: everything outside the
filestore, and those two places inside it (`job.is_read`; a test keeps
it the same as the script's patterns). `./smart-able` is then run on
the folder, named as the upload was, so the export's manifest names
the file the user chose and not its storage name. The log says how
many files, and how much, were left. For that backup: 1,007 files and
97 MB unpacked, in 4 seconds.

Considered and not built: running the job where it has a real disk
(Cloud Batch, a VM). Nothing uploaded so far needs it once the unread
files are left out. A backup whose database and patrol attachments
together exceed the job's memory would.

Not migrated, and now said in the log: incident attachments, reports
and maps in the filestore.

## 2026-11-30: Independent incidents are written into the bundle

SMART records an incident outside any patrol as a waypoint with source
`INDINC` and no `patrol_waypoint` row. The bundle carried only patrols,
so a conservation area that records incidents, and no patrols, had no
bundle at all (HWC Namibia: 5 patrols, 2,507 incidents).

A bundle with incidents has `incidents.json`: each incident written as a
patrol's waypoint is, by the same function, without the leg day, and
with its incident type (SMART 8.1) and configurable model. Such a
bundle says `bundle_schema_version` 3, so that an importer that knows
only patrols refuses it and does not load the patrols and leave the
incidents out without a word. A bundle with no incidents is version 2,
as before, and has no such file.

An observation now carries `attachments` too. SMART Mobile stores an
incident's photos against the observation (`observation_attachment`),
not the waypoint (`wp_attachments`), and the export read only the
second. The files are in the waypoint's folder either way:
`filestore/<ca>/incidents/<waypoint uuid>/` for an incident.

Not done yet: the incident files themselves. The extraction job leaves
`incidents/` out of what it unpacks (the note above), the browser does
not show incidents, and the importer does not read `incidents.json`.

## 2026-11-30: Incident attachments are decrypted at extraction and stored with the site

An incident's files are most of a backup that records incidents: 19.8 GB
of one that is 19.9 GB. The extraction job cannot unpack them (its disk
is its memory, 16 GB), and the load job cannot fetch them with the
bundle for the same reason.

At extraction, after the site is published, the job reads each incident
file from the zip where it is stored, decrypts it and writes it to
`site/attachments/<ca uuid>/incidents/<waypoint>/<file>`, eight at a
time. That is the filestore's own layout, where the browser looks for a
patrol's attachments too. None is on the job's disk. The rule is
`extract/decrypt_filestore.sh`'s (AES-128-CBC, the conservation area's
uuid as the key, the first 16 bytes the IV), in Python rather than
openssl; a test decrypts the same files both ways.

A file that is not encrypted is told by how it begins: as a JPEG, PNG,
PDF or GIF does. The script tested two bytes. An encrypted file begins
with its IV, which is random, so about one encrypted file in 16,000
passed for plaintext and was copied as it was: unreadable, and counted
as done. With 20,000 incident files that is about one a backup. Both
now test the whole signature (3 to 8 bytes; the script its first four),
and the job also tries such a file as an encrypted one and takes what
comes out when that is itself an image or a PDF.

The bundle lists an incident's attachments at the path they would have
in it, and does not hold them: the job sets
`SMART_ABLE_INCIDENT_FILES=apart`, which tells the export their absence
is not a warning. A load fetches each from the site as it uploads it.
Run from the command line, `./smart-able` decrypts `incidents/` with
the rest and the bundle holds copies, as for patrols.

Chosen over decrypting at load time from the uploaded zip, which stores
nothing more but stops working when the zip is deleted after 30 days,
and leaves the browser without them. The cost is a decrypted copy in
storage for as long as the dataset exists.

A re-extraction first stored them all again, since publishing the site
cleared what was there. It keeps them now: see the entry of 2026-11-30
on keeping incident files.

The files are personal records, not only photos: human-wildlife conflict
claims, with documents named for the claimant and cases of injury and
death. In SMART they are encrypted; here they are stored in the clear.
Accepted (Chris Doehring, 2026-11-30) on two conditions, both checked
against the live bucket that day:

- the bucket is private: `public_access_prevention = "enforced"` and
  `uniform_bucket_level_access = true` (`web/infra/main.tf`);
- objects are encrypted at rest with Google Cloud Storage's standard
  encryption: the bucket has no key of its own set, so Google's is used.

Who can read them: the app's runtime service account, anyone with a
role on the project that reads storage (its owners, editors and
viewers), and, through the app, the dataset's owner and whoever it is
shared with. Unlike the uploaded zip they have no expiry: they go when
the dataset is deleted, and a deleted object can be restored for 7 days
(the bucket's soft-delete window).

## 2026-11-30: A load imports the area's incidents, and fetches their files from the site

The load job pins er-smart-sync 0.16.0, which reads a bundle's
independent incidents and writes each as events on no patrol, after the
patrols' events and before the tracks.

- A load's date window selects incidents by each incident's own day. A
  data-model-only load imports none.
- A file the bundle lists and does not hold is fetched as it is sent:
  the load job maps the bundle's `attachments/<waypoint>/<file>` to the
  site's `attachments/<ca>/incidents/<waypoint>/<file>`, where the
  extraction stored it, copies it to the job's work folder under its
  own name (EarthRanger takes the name from the file) and er-smart-sync
  removes it once sent. One file at a time is on the job's disk.
- Progress keeps `patrols_total`, `done` and `failed` for the patrols.
  While incidents are written the phase is `incidents`, `done` and
  `failed` count incidents and `phase_total` is how many there are. A
  finished load has `incidents_total`, `incidents_done` and
  `incidents_failed` beside the patrols' counts. A load of an area with
  no incidents has none of these fields.
- Incidents that failed are a blocking finding of their own
  (`import.incidents_failed`); Continue retries only those.

Not done: the Match rangers list counts a person's patrols and not the
incidents they recorded, so someone who only recorded incidents is
listed with no patrols.

## 2026-11-30: Sensitive fields of an incident are migrated as they are

Incident observations can hold personal data: in the human-wildlife
conflict backup seen, a claimant's ID or passport number, bank name,
branch and account details, phone number and postal address. They are
copied to EarthRanger with every other field, and so are the claim's
documents. Decided by Chris Doehring, 2026-11-30.

Nothing is left out, masked or moved to a separate place, because
EarthRanger has no way to show or hide a single field: who may see an
event is decided by its event category, and whoever may see the event
sees all of it.

So the protection is the category's permissions on the site, which the
migration does not set. A load puts every event type of an area into
one category (`smart-<conservation area id>` unless another is
entered), incidents and patrol observations alike. Where an area has
both, whoever may see its patrol events may see its incidents' personal
fields too.

Before a load, the same fields are readable in the data browser by the
dataset's owner and whoever it is shared with.

## 2026-11-30: A re-extraction keeps the incident files it already stored

Re-extracting the 19.9 GB backup took 40 minutes, half of it deleting
the 19,960 incident files the run before had stored and the other half
storing the same files again. Everything else took under two minutes.

- Publishing the site leaves the incident files where they are
  (`store.kept_on_publish`): `site/attachments/<ca>/incidents/...` and
  the list beside them.
- The job keeps a list, `site/attachments/incident-files.json`, of what
  each stored file was in the backup: the zip entry's CRC and size. A
  file is kept when it is stored, listed, and the backup's entry has the
  same CRC and size. Anything else is stored again.
- A stored file the backup no longer holds is removed, so a different
  backup uploaded in its place leaves none of the old one's files. A
  backup that is not a zip, or has no incident files, removes them all.
- The list is cut down to the kept files before any file is written
  over, and written again every 2,000 files and at the end. A job that
  dies has a list of only what it finished, and the next run stores the
  rest.
- `INCIDENT_FILES_RULE` is in the list. Raising it, when a change to the
  decryption would store a file differently, stores every file again.

A dataset extracted before this has the files and no list, so its next
extraction stores them all once more, without the deleting.

Not checked against the list: that a kept file's stored bytes are what
was written. A file changed in the bucket by hand is kept as it is.
