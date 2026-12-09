# Model-Only Datasets Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person uploads a SMART data model XML and any configurable model XMLs, with no backup, and gets a dataset whose loads create event types on an EarthRanger site and nothing else.

**Architecture:** A dataset gains `kind: "model"`. Its upload is always one `.zip`. The extraction job branches on `kind`: instead of `./smart-able all` it runs a new intake module, `export/model_files.py`, which stores the partner's XML byte for byte under `export/<ca_id>/`, builds the Data model tab's JSON straight from the XML, and writes a small `site/`. A load of such a dataset carries `options.model_only` and runs the `datamodel` stage alone, on a migration object built without a bundle.

**Tech Stack:** Python 3.12, FastAPI, DuckDB (existing export only), plain JavaScript with no build step, pytest, `node --test`. Set up with `uv sync --extra web` in the worktree, then run `uv run pytest -q` and `node --test "tests/js/*.test.js"` and write the two baseline counts into the first commit message of Task 1. The end-to-end load tests need the library (`pytest.importorskip("er_smart_sync")`): install it as `web/DEPLOY.md`, "Running locally", says, and run `tests/test_load_e2e.py tests/test_load_job.py` with that interpreter.

**Spec:** `docs/superpowers/specs/2026-12-09-model-only-datasets-design.md`. Ticket ERCS-8984 (GUNDI-6029). Read the spec before any task; this plan argues from it and does not repeat it.

## Global Constraints

- `kind` is `"model"` or absent. Absent reads as a backup everywhere. It is set at creation and never changes.
- A model dataset's stored upload is always a `.zip`. Nothing in `web/store.py`'s retention (`EXPIRING_SUFFIXES`) or `web/infra/` changes.
- The files under `export/<ca_id>/` and `site/export/<ca_id>/` are the uploaded bytes, unchanged. No XML is re-serialised.
- A model-only load calls no patrol-configuration, preflight or import code. Methods the path never calls raise if called.
- A backup dataset, and a load of one, behave exactly as before. Every existing test passes unchanged, except where a task names the test it changes.
- `ca_id` pattern: the existing `EVENT_CATEGORY` regex in `web/app.py` (2-30 letters, digits, `-`, `_`).
- New API error codes: `upload_not_model`, `ca_id_invalid`. Job refusals are English text in the dataset's `error`, with no code.
- New interface text goes in all five locale files (`en`, `es`, `fr`, `pt`, `sw`) and follows `docs/translation-glossary.md`; help pages change in all five languages, with code spans unchanged across languages.
- The site token is never written to Firestore, logs, `log_tail`, any API response, rendered HTML, or any file under `web-data/` except `web-data/secrets/`.
- No real partner's model, host or token in tests, docs or commits. Tests use the synthetic database in `tests/conftest.py` and `example.pamdas.org`. Do not copy the sample files in the `earthranger-smart-utils` checkout into this repository.
- No new dependency, in Python or JavaScript.
- Commit messages are sentences describing behaviour, as `git log` shows, and end with `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

1. **A `.zip` made on a Mac.** It holds `__MACOSX/._datamodel.xml` and `.DS_Store`. The intake must ignore them, not refuse them as malformed XML. (Task 1)
2. **XML with a byte-order mark, or in UTF-16.** SMART on Windows can write either. The file parses, and the stored bytes are still the uploaded bytes. (Task 1)
3. **A data model in a namespace version the samples do not show.** Roots are matched by local name (`DataModel`, `ConfigurableModel`), whatever the namespace URI. (Task 1)
4. **A model dataset extracted again while a load of it is planned.** The load's `configurable_model` uuid still resolves, because the uuid comes from the model's name. (Task 3)
5. **A dataset created before this change.** No `kind`, an `export` entry without `model_only`: the pages, the load dialog and the job treat it as a backup. (Tasks 5, 9)

---

## File structure

| File | Responsibility |
| --- | --- |
| `export/model_files.py` (new) | Read an uploaded model `.zip`, refuse what is not a model, build `datamodel.json` from XML, write `export/` and `site/`. |
| `web/job.py` | Branch on `kind`; refuse model files uploaded as a backup. |
| `web/app.py` | `kind` and `ca_id` on create; upload-again rules; `_public`; model rules in `create_load`. |
| `web/load_job.py` | One-stage run for `options.model_only`; migration object without a bundle. |
| `browse/index.html` | `meta.model_only`: Data model tab alone. |
| `web/static/zipstore.js` (new) | Pack files into an uncompressed `.zip` in the browser. |
| `web/static/app.js`, `pages.js` | Upload dialog, dataset page, load dialog, load page. |
| `web/static/locales/*.json`, `web/help/**` | Text. |

---

### Task 1: Read an uploaded model zip, and refuse what is not one

**Files:**
- Create: `export/model_files.py`
- Test: `tests/test_model_files.py`

**Interfaces:**
- Produces:
  ```python
  class ModelRefusal(ValueError): ...          # str(e) is the message shown to the person

  @dataclass(frozen=True)
  class ModelFile:
      name: str            # the file's base name in the upload
      data: bytes          # exactly as uploaded
      root: ET.Element     # parsed, for reading only

  @dataclass(frozen=True)
  class ConfigurableModel:
      uuid: str            # 32 hex, from cm_uuid(label)
      label: str
      default_language: str | None
      file: ModelFile

  @dataclass(frozen=True)
  class ModelUpload:
      datamodel: ModelFile
      models: list[ConfigurableModel]     # sorted by label
      languages: list[str]                # the data model's, in file order
      default_language: str
      ignored: list[str]                  # names of files not read, for the log

  def local(tag: str) -> str                       # "{ns}DataModel" -> "DataModel"
  def cm_uuid(label: str) -> str
  def is_backup(names: Iterable[str]) -> bool
  def holds_model_xml(zip_path: Path) -> bool
  def read_upload(zip_path: Path) -> ModelUpload    # raises ModelRefusal
  ```

- [ ] **Step 1: Write the failing tests** in `tests/test_model_files.py`. Build the zips in `tmp_path` with `zipfile` from small inline XML strings shaped as the synthetic export writes them (run `export_ca` once in a scratch test to see the shape; `tests/test_datamodel_xml.py` shows how). One test per line:

  | Test | Asserts |
  | --- | --- |
  | `test_a_data_model_alone` | `models == []`, `languages == ["en"]`, `default_language == "en"`, `datamodel.data` equals the bytes written |
  | `test_with_configurable_models` | two models, sorted by label, each `uuid == cm_uuid(label)` and 32 hex |
  | `test_xml_in_folders_and_a_zip_inside` | an `.xml` under `a/b/` and a `.zip` inside the zip holding a `ConfigurableModel` are both read; a `.zip` two levels down is in `ignored` |
  | `test_mac_and_other_files_are_ignored` | `__MACOSX/._x.xml`, `.DS_Store`, `notes.txt` are in `ignored` and nothing is refused |
  | `test_a_bom_and_utf16_parse_and_bytes_are_kept` | both parse; `data` is the uploaded bytes |
  | `test_roots_match_in_any_namespace` | `xml/1.0/datamodel`, `xml/1.1/datamodel` and no namespace all read as the data model |
  | `test_cm_uuid_follows_the_set_name_rule` | `cm_uuid("Mobile  Form") == cm_uuid("mobile form")`; for five sample names the normalised form equals `findings._normal_set_name(name)` (import `web/findings.py` in the test as `tests/test_findings.py` does) |
  | `test_an_unnamed_model_is_named_after_its_file` | `label == "patrol_form"` for `patrol_form.xml` with no `<name>` |
  | `test_default_language` (parametrised) | models agree on `fr` and the data model lists it → `fr`; models disagree → first listed; model default not in the data model's list → first listed; no models → first listed |
  | `test_refusals` (parametrised) | each raises `ModelRefusal` whose message contains the quoted words: no data model → "no data model"; two → "more than one data model"; not well-formed → the file's name; another root element → the file's name and the root's name; two models with one name → that name; a model naming a category key the data model lacks → the model's label and the key; a zip that `is_backup` → "Upload it as a backup" |
  | `test_is_backup` | true for names holding `service.properties` and a `seg0/` entry at any depth; true for `conservationarea.dat` and a `database/` entry; false for model XML alone |

- [ ] **Step 2: Run them and see them fail**

  Run: `uv run pytest tests/test_model_files.py -q`
  Expected: collection error, `No module named 'export.model_files'`.

- [ ] **Step 3: Implement the module's reading half.** Decisions the tests do not fix:
  - Parse with `xml.etree.ElementTree.fromstring(data)` on the raw bytes, so the XML declaration decides the encoding.
  - `cm_uuid(label)` is `uuid.uuid5(MODEL_NAMESPACE, " ".join(unicodedata.normalize("NFKC", label).casefold().split())).hex`, with `MODEL_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/PADAS/er-smart-able/configurable-model")`. `export/` does not import `web/`; the test holds the two normalisations together.
  - A model's label: the `<name>` whose `language_code` is the model's `<language is_default="true">`; if none is marked, the first `<name>`; if there is no `<name>`, the file's stem.
  - A model's keys to check: every `categoryKey` and `attributeKey` attribute in the model, against the data model's `category` `key`s and `attribute` `key`s (a category's full dotted key is on its `hkeyPath` or built from nesting; read `export/datamodel_xml.py` for which the export writes and compare like for like). The refusal names at most five keys.
  - `ignored` gets a name when: it is not `.xml` or `.zip`; its base name starts with `._` or it is under `__MACOSX/`; it is a `.zip` more than one level down.

- [ ] **Step 4: Run the tests and see them pass**

  Run: `uv run pytest tests/test_model_files.py -q`
  Expected: all pass.

- [ ] **Step 5: Commit**

  ```bash
  git add export/model_files.py tests/test_model_files.py
  git commit -m "Data model files uploaded as a zip are read and sorted, and what is not a model is refused"
  ```

---

### Task 2: The Data model tab's JSON, from XML

**Files:**
- Modify: `export/model_files.py`
- Test: `tests/test_model_files.py`

**Interfaces:**
- Consumes: `ModelUpload` (Task 1); `export.datamodel_json.build_datamodel_json(db, ca)` and `export.__main__.export_ca` for the comparison.
- Produces:
  ```python
  NOT_IN_XML: tuple[str, ...]     # dotted paths of datamodel.json fields the XML cannot give
  def build_datamodel_json(upload: ModelUpload, ca_id: str) -> dict
  ```

- [ ] **Step 1: Write the failing test** `test_the_xml_builder_agrees_with_the_table_builder(smart_parquet, tmp_path)`:
  1. Export the synthetic database's first conservation area as `tests/test_datamodel_json.py` does, to get its `datamodel.xml`, `configurable_model_*.xml` and `datamodel.json`.
  2. Zip the XML files, `read_upload` it, `build_datamodel_json(upload, ca_id=<the table document's ca_id>)`.
  3. Assert the two documents are equal after removing every path in `NOT_IN_XML` from both. Write the helper `_without(doc, paths)` in the test.
  4. Assert separately: each configurable model's `label` is equal, in the same order; `default_language` is equal; the language codes are equal.

  And `test_what_xml_cannot_give`: `ca is None`, `dir is None`, `ca_name == ca_id`, each language's coverage counts model elements only.

- [ ] **Step 2: Run and see it fail**

  Run: `uv run pytest tests/test_model_files.py -q -k "agrees or cannot"`
  Expected: FAIL, `build_datamodel_json` not defined.

- [ ] **Step 3: Implement `build_datamodel_json`.** Read `export/datamodel_json.py` and produce the same keys in the same shapes from the XML. Start `NOT_IN_XML` with `("ca", "ca_name", "languages.labels", "languages.missing", "languages.default")` and add a path only when the test shows the XML truly lacks it, with a comment saying why. A configurable model's uuid in the document is `ConfigurableModel.uuid`; add the model uuid paths to `NOT_IN_XML` and compare models by label. `files` names `datamodel.xml` and each `configurable_model_<uuid>.xml`.

- [ ] **Step 4: Run and see it pass**

  Run: `uv run pytest tests/test_model_files.py tests/test_datamodel_json.py -q`
  Expected: all pass.

- [ ] **Step 5: Commit**

  ```bash
  git add export/model_files.py tests/test_model_files.py
  git commit -m "The Data model tab's content is built from model XML, and a test holds it to the table builder"
  ```

---

### Task 3: Write the dataset's export and site

**Files:**
- Modify: `export/model_files.py`
- Test: `tests/test_model_files.py`

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces:
  ```python
  DATA_FORMAT = 2      # the value browse/build_browser_data.sql stamps; a test reads the SQL and asserts they agree

  def write_dataset(upload: ModelUpload, ca_id: str, out: Path, index_html: Path) -> dict
  # writes out/"export"/ca_id/ and out/"site"/, returns
  # {"export": [entry], "cas": [{"id": ca_id, "n": ca_id}],
  #  "counts": {"categories": int, "attributes": int, "configurable_models": int}}
  ```
  `entry` is the spec's export entry, with `"model_only": True`.

- [ ] **Step 1: Write the failing tests:**
  - `test_write_dataset_keeps_the_uploaded_bytes`: `export/<ca>/datamodel.xml`, each `export/<ca>/configurable_model_<uuid>.xml`, and the same names under `site/export/<ca>/`, are byte-equal to the upload's.
  - `test_write_dataset_writes_no_bundle`: `export/<ca>/bundle` does not exist.
  - `test_the_site_has_what_the_tab_reads`: `site/index.html` is a copy of `index_html`; `site/data/meta.json` is `{"model_only": true, "data_format": 2, "cas": [{"u": null, "id": ca, "n": ca}], ...}`; `site/data/datamodel.json` is a list of one document equal to `export/<ca>/datamodel.json`; `site/data/` holds those two files only.
  - `test_the_entry_is_what_the_load_dialog_reads`: the returned entry equals the spec's shape exactly, key for key.
  - `test_the_entry_agrees_with_the_backup_path(smart_parquet, tmp_path)`: export the synthetic area, run `web/job.py`'s `describe_export` on it, and `write_dataset` on its XML. The two entries have equal `languages`, `default_language` and configurable model labels (in label order).
  - `test_data_format_matches_the_sql`: `DATA_FORMAT` equals the number before `AS data_format` in `browse/build_browser_data.sql`.
  - `test_the_same_models_again_keep_their_uuids`: two `write_dataset` runs of the same upload give the same model uuids and file names (Review Focus 4).

- [ ] **Step 2: Run and see them fail**

  Run: `uv run pytest tests/test_model_files.py -q -k "write_dataset or site_has or entry or data_format or again"`
  Expected: FAIL, `write_dataset` not defined.

- [ ] **Step 3: Implement `write_dataset`.** `meta.json` carries, besides the keys above, whatever keys `browse/index.html` reads from `D.meta` before it looks at a tab (read `load()` there, around the `D.meta.cas` lines), each with an empty value.

- [ ] **Step 4: Run and see them pass**

  Run: `uv run pytest tests/test_model_files.py -q`
  Expected: all pass.

- [ ] **Step 5: Commit**

  ```bash
  git add export/model_files.py tests/test_model_files.py
  git commit -m "A model upload is written as an export and a site, with the partner's files unchanged"
  ```

---

### Task 4: The extraction job takes a model dataset

**Files:**
- Modify: `web/job.py` (`main`, near `fetch_source`)
- Test: `tests/test_job.py`

**Interfaces:**
- Consumes: `read_upload`, `write_dataset`, `ModelRefusal`, `holds_model_xml`, `is_backup` (Tasks 1, 3).
- Produces: a dataset document of `kind: "model"` ends `ready` with `export`, `cas`, `counts` from `write_dataset`, `db_version: None`, and `site/` and `export/` published.

- [ ] **Step 1: Write the failing tests** in `tests/test_job.py`, following how that file runs `job.main` against the local store:
  - `test_a_model_dataset_is_taken_in_without_the_script`: a dataset `{"kind": "model", "ca_id": "ALPHA", "source_name": "m.zip"}` with a model zip stored; patch `subprocess.Popen` to raise; `main` returns 0; status `ready`; `export[0]["model_only"] is True`; `counts` has `categories` and no `patrols`; the store has `site/data/meta.json` and `export/ALPHA/datamodel.xml`.
  - `test_a_refused_model_upload_fails_with_its_message`: a zip with two data models → returns non-zero, status `failed`, `error` contains "more than one data model", nothing published.
  - `test_model_files_uploaded_as_a_backup_fail_with_what_to_do`: a dataset without `kind` whose zip holds only a `DataModel` XML → status `failed`, `error == "These are data model files. Upload them as data model files, in a new dataset."`, and `Popen` was not called.
  - `test_a_real_backup_is_not_stopped_by_that_check`: a zip with `service.properties` and `seg0/x` reaches `Popen`.
  - `test_the_log_names_ignored_files`: `log_tail` contains the ignored file's name.

- [ ] **Step 2: Run and see them fail**

  Run: `uv run pytest tests/test_job.py -q -k "model or backup_fail or not_stopped or ignored"`
  Expected: FAIL.

- [ ] **Step 3: Implement.** In `main`, after the `status="running"` update: for `doc.get("kind") == "model"`, fetch the stored zip to `work/in` (`store.fetch_upload`), `read_upload`, `write_dataset(upload, doc["ca_id"], work/"out", ROOT/"browse"/"index.html")`, `put_site`, `put_export`, update the document, return 0. A `ModelRefusal` sets `status="failed", error=str(e)` and returns 1 without raising. For a backup dataset whose upload is a `.zip`: before `fetch_source` unpacks, open it from storage and, if `not is_backup(names) and holds_model_xml(...)`, fail with the message above. Keep both branches inside the existing `try/finally`, so the work folder is removed as today.

- [ ] **Step 4: Run and see them pass**

  Run: `uv run pytest tests/test_job.py tests/test_web_extract.py -q`
  Expected: all pass.

- [ ] **Step 5: Commit**

  ```bash
  git add web/job.py tests/test_job.py
  git commit -m "The extraction job takes in a model dataset, and says what to do with model files uploaded as a backup"
  ```

---

### Task 5: Create a model dataset, and upload to one again

**Files:**
- Modify: `web/app.py` (`DatasetCreate`, `create_dataset`, `reupload`, `_public`)
- Test: `tests/test_web_backup.py` or a new `tests/test_web_models.py` (new file; use the `client` fixture pattern of `tests/test_web_loads.py`)

**Interfaces:**
- Produces: `POST /api/datasets` body gains `kind: str | None = None` and `ca_id: str | None = None`. The stored document has `kind` and `ca_id`. `_public` returns `kind` and `ca_id`.

- [ ] **Step 1: Write the failing tests:**

  | Test | Request | Expect |
  | --- | --- | --- |
  | `test_create_a_model_dataset` | `kind: "model", ca_id: "DEMO", filename: "m.zip"` | 201; stored `kind == "model"`, `ca_id == "DEMO"`; `GET` returns both |
  | `test_a_model_upload_must_be_a_zip` | `filename: "m.xml"`, and `"m.bak"` | 400 `upload_not_model` |
  | `test_ca_id_rules` (parametrised: missing, `"A"`, 31 chars, `"a b"`) | | 400 `ca_id_invalid` |
  | `test_an_unknown_kind` | `kind: "other"` | refused by request validation: the status and code the app's `RequestValidationError` handler gives any bad body (read `_validation_error` and assert exactly that) |
  | `test_without_kind_nothing_changed` | today's body, `.zip` and `.bak` | 201, no `kind` stored; `"x.xml"` → 400 `upload_not_zip` |
  | `test_upload_again_to_a_model_dataset` | `.zip` → 200; `.bak` → 400 `upload_not_model` | `ca_id` unchanged |
  | `test_an_old_dataset_reads_as_a_backup` | a stored document without `kind` | `GET` returns `kind: null` |

- [ ] **Step 2: Run and see them fail**

  Run: `uv run pytest tests/test_web_models.py -q`
  Expected: FAIL.

- [ ] **Step 3: Implement.** `kind: Optional[Literal["model"]] = None` on `DatasetCreate`. `ca_id` is stripped and matched with `EVENT_CATEGORY.fullmatch` (move that constant above `create_dataset` if it is defined below). Messages: `upload_not_model` → "Upload the data model files as one .zip"; `ca_id_invalid` → "The conservation area code must be 2-30 letters, digits, '-' or '_'".

- [ ] **Step 4: Run and see them pass**

  Run: `uv run pytest tests/test_web_models.py tests/test_web_backup.py tests/test_web_extract.py -q`
  Expected: all pass.

- [ ] **Step 5: Commit**

  ```bash
  git add web/app.py tests/test_web_models.py
  git commit -m "A dataset can be created for data model files, with the conservation area's code"
  ```

---

### Task 6: A load of a model dataset is a data model load

**Files:**
- Modify: `web/app.py` (`create_load`)
- Test: `tests/test_web_models.py`

**Interfaces:**
- Consumes: `kind` on the dataset (Task 5); the export entry with `model_only` (Task 3).
- Produces: a stored load with `options.model_only: True`, `options.scope: "datamodel"`, `options.roster_group: None`. A load of any other dataset has no `model_only` key in its options.

- [ ] **Step 1: Write the failing tests** (seed the store with a ready model dataset whose `export` is the Task 3 entry with one model `{"uuid": "abc", "label": "Mobile"}`; patch `_launch` as `tests/test_web_loads.py` does):
  - `test_a_model_load_defaults_to_the_data_model`: no `scope` sent → 201, `scope == "datamodel"`, `model_only is True`.
  - `test_a_model_load_cannot_take_patrols`: `scope: "all"` → 400 `no_patrols`.
  - `test_a_model_load_drops_the_roster_group`: `roster_group: "Rangers"` → stored `None`.
  - `test_a_model_load_refuses_a_window`: `since` → 400 `window_without_patrols`.
  - `test_a_model_load_names_its_set_and_category_as_any_load`: with `configurable_model: "abc"` → `event_type_set == "Mobile"`, `event_category == set_category("Mobile")`; without a model → `event_category == ca_identifier("ALPHA")`.
  - `test_a_backup_load_has_no_model_only_option`: `"model_only" not in options`.

- [ ] **Step 2: Run and see them fail**

  Run: `uv run pytest tests/test_web_models.py -q -k load`
  Expected: FAIL.

- [ ] **Step 3: Implement** in `create_load`: `model_only = doc.get("kind") == "model"`; default scope `"datamodel"` when `model_only`; add the key to the stored options only when true. `_load_public`'s option defaults are not changed.

- [ ] **Step 4: Run and see them pass**

  Run: `uv run pytest tests/test_web_models.py tests/test_web_loads.py -q`
  Expected: all pass.

- [ ] **Step 5: Commit**

  ```bash
  git add web/app.py tests/test_web_models.py
  git commit -m "A load of a model dataset is a data model load, and is marked as one"
  ```

---

### Task 7: The load job runs one stage for a model-only load

**Files:**
- Modify: `web/load_job.py` (`Runner.run`, `ErSmartSyncMigration`, `make_migration`)
- Test: `tests/test_load_job.py`, `tests/test_load_e2e.py`

**Interfaces:**
- Consumes: `options.model_only` (Task 6); `export/<dir>/` without `bundle/` (Task 3).
- Produces:
  ```python
  def stages_of(options: dict) -> tuple    # ("datamodel",) for model_only, else STAGES
  # the migration factory is called with export_dir=Path, and bundle_dir=None for a model-only load
  ```
  `ErSmartSyncMigration.__init__` gains `export_dir` and accepts `bundle_dir=None`.

- [ ] **Step 1: Write the failing unit tests** in `tests/test_load_job.py` (extend `FakeMigration` to record the keyword arguments it was built with, and to raise from `patrol_datamodel`, `preflight` and the import methods when built with `bundle_dir=None`):
  - `test_a_model_only_plan_stops_after_the_data_model`: mode `plan` → status `planned`; `stages` has the key `datamodel` only; the plan has event types.
  - `test_a_model_only_run_is_done_after_the_data_model`: mode `run` → `done`; `m.calls` holds no patrol, preflight or import call.
  - `test_a_model_only_run_needs_attention_on_a_blocking_finding`: a blocking finding from the data model stage → `needs_attention`.
  - `test_the_factory_gets_no_bundle_for_a_model_only_load`: `bundle_dir is None`, `export_dir` is the fetched export folder.
  - `test_a_backup_load_still_gets_its_bundle`: `bundle_dir == export_dir / "bundle"`.

- [ ] **Step 2: Run and see them fail**

  Run: `<load venv>/bin/python -m pytest tests/test_load_job.py -q -k "model_only or factory or still_gets"`
  Expected: FAIL.

- [ ] **Step 3: Implement the runner.** After the data model stage ends and its findings are added, a model-only load finishes: plan mode with `F.build_plan(datamodel_stats=dm_stats, dry_calls=m.dry_calls, pd_changes=<empty>, pd_stats=<empty>, ...)` as status `planned`; run mode as `needs_attention` if `F.has_blocking(findings)` else `done`. Read `build_plan`'s signature for the empty values each parameter takes. The log's first line and the missing-entry error keep their text.

- [ ] **Step 4: Implement the migration object.** With `bundle_dir=None`: no `load_bundle`, no `ImportLedger`, no `namespace`; `self.bundle = None`. `_model_label` and `_cm_file` and `push_datamodel` read from `self.export_dir`. `push_datamodel` passes `bundle_dir=None`. `patrol_datamodel`, `preflight`, `patrols`, and every import method begin with a guard that raises `RuntimeError("a model-only load has no patrols")` when there is no bundle. One class, bundle optional (the builder may split it into two if the guards outnumber the shared code).

- [ ] **Step 5: Write the end-to-end tests** in `tests/test_load_e2e.py`, on `FakeSite`:
  - `test_a_model_only_load_writes_event_types_and_nothing_else`: `write_dataset` from the synthetic export's XML; run the migration's `push_datamodel`; the site has the model's event types, choices and one category; `FakeSite` recorded no patrol type, patrol field, subject or subject group write.
  - `test_a_full_load_after_a_model_only_load_creates_none_again`: on one `FakeSite`, a model-only push with the synthetic model's configurable model and default options, then the backup path's `push_datamodel` for the same area with default options (as `_migration` builds it). The second push's stats report no event type created that the first made, the set of active event type values is unchanged except for types the bundle adds for observed inactive categories, and `site` has one set prefix.
  - `test_the_methods_a_model_only_load_never_calls_raise`: `patrol_datamodel` raises `RuntimeError`.

- [ ] **Step 6: Run everything for the load**

  Run: `<load venv>/bin/python -m pytest tests/test_load_job.py tests/test_load_e2e.py -q`
  Expected: all pass, none skipped.

- [ ] **Step 7: Commit**

  ```bash
  git add web/load_job.py tests/test_load_job.py tests/test_load_e2e.py
  git commit -m "A model-only load runs the data model stage alone, and reads no bundle"
  ```

---

### Task 8: The browser shows the Data model tab alone

**Files:**
- Modify: `browse/index.html`
- Test: `tests/test_viewer_page.py` (and `tests/js/` if that is where the page's script is exercised; follow the existing tests of `browse/index.html`)

**Interfaces:**
- Consumes: `site/data/meta.json` with `model_only: true` (Task 3).

- [ ] **Step 1: Write the failing tests**, in the style the file already uses for the page:
  - with `model_only`, the tab list offered is `['datamodel']`, the page opens on it, and a hash naming another tab falls back to it;
  - with `model_only`, the only data files requested are `meta` and `datamodel`;
  - without the flag, the tab list and requests are as before.

- [ ] **Step 2: Run and see them fail**

  Run: `uv run pytest tests/test_viewer_page.py -q`
  Expected: the new tests FAIL.

- [ ] **Step 3: Implement.** In `load()`, after `meta` is read, branch before the other fetches. Give the tab bar and `viewFromHash` one source for the offered tabs (a function `offeredTabs()` returning `['datamodel']` or `TABS`). The conservation area picker and the Help entry for the Data model tab stay.

- [ ] **Step 4: Run and see them pass**

  Run: `uv run pytest tests/test_viewer_page.py tests/test_browser_data.py -q`
  Expected: all pass.

- [ ] **Step 5: Commit**

  ```bash
  git add browse/index.html tests/test_viewer_page.py
  git commit -m "The browser of a model dataset shows the Data model tab alone"
  ```

---

### Task 9: The app: upload dialog, dataset page, load dialog, load page

**Files:**
- Create: `web/static/zipstore.js`
- Modify: `web/static/app.js`, `web/static/pages.js`, `web/templates/index.html` (script tag), `web/static/locales/{en,es,fr,pt,sw}.json`
- Test: `tests/js/zipstore.test.js` (new), `tests/js/dataset.test.js`, `tests/js/loadpage.test.js`, `tests/js/home.test.js`, `tests/test_static_assets.py`, `tests/test_web_i18n.py`

**Interfaces:**
- Consumes: `kind`, `ca_id`, `counts.{categories,attributes,configurable_models}` on a dataset; `export[].model_only`; `options.model_only` on a load.
- Produces:
  ```js
  // zipstore.js, loadable by the browser and by tests/js/shim.js
  function zipStore(files /* [{name: string, data: Uint8Array}] */) /* -> Uint8Array */
  ```

- [ ] **Step 1: Write the failing zip test.** `tests/js/zipstore.test.js` packs three files (one with a non-ASCII name, one empty), writes the bytes to a temp file, and a second test in `tests/test_static_assets.py`, `test_the_browser_zip_is_read_by_python`, runs `node` on a small inline script that writes such a zip and asserts `zipfile.ZipFile(...).testzip() is None` and that names and bytes match.

- [ ] **Step 2: Implement `zipStore`.** Stored entries (method 0), CRC-32 from a table, UTF-8 names with the language-encoding flag (bit 11), local headers, central directory, end record. No ZIP64: refuse more than 100 MB in total with an `Error`, which the dialog shows.

- [ ] **Step 3: Run**

  Run: `node --test tests/js/zipstore.test.js && uv run pytest tests/test_static_assets.py -q`
  Expected: pass.

- [ ] **Step 4: Write the failing page tests** (render functions only, as `tests/js` does):
  - `renderDatasetPage` for `{kind: 'model', counts: {categories: 35, attributes: 120, configurable_models: 5}}` contains the "Data model only" text and the three counts, no "patrols" unit, a Browse link, a Load button, and the download control labelled with `dataset.downloadFiles`;
  - `renderHome` shows the same for the dataset's row;
  - the load dialog's form for an entry with `model_only` has no scope control, no roster group field and no date window, and has the site, language, configurable model, set name, event category and keep-or-update controls; with more than one language it shows the `load.modelLanguageHint` line;
  - `renderLoadPage` for `options.model_only` draws one stage row, and `renderPlan`'s patrol sections (universal patrol fields, patrol choices, subjects, roster, patrols) are absent;
  - a dataset with no `kind` and a load with no `model_only` render exactly as before (Review Focus 5): assert against the existing fixtures in `dataset.test.js` and `loadpage.test.js`.

- [ ] **Step 5: Implement the pages.** `pages.js`: a `stagesOf(l)` beside `STAGES` (`['datamodel']` for `model_only`, the existing two-stage slice for scope `datamodel`, else all), used wherever `STAGES` is sliced. The upload dialog in `app.js` follows the spec's sketch: two radio choices, the code field and its hint, a multiple file chooser accepting `.xml,.zip`; one `.zip` is sent as it is, one or more `.xml` go through `zipStore` into `<dataset name>.zip`; a mix, or any other ending, shows `upload.modelFilesInvalid` and sends nothing. The create request sends `kind: 'model'` and `ca_id`. The upload-again dialog for a model dataset uses the same chooser and shows `upload.modelAgainHint`.

- [ ] **Step 6: Add the strings** to all five locale files. Keys, with the English:

  | Key | English |
  | --- | --- |
  | `upload.kindBackup` | A SMART backup or Conservation Area export |
  | `upload.kindModel` | Data model files only |
  | `upload.caId` | Conservation area code |
  | `upload.caIdHint` | Use the code the area has in SMART, so a later full export lands in the same place. |
  | `upload.modelFiles` | Files |
  | `upload.modelFilesHint` | One data model XML, and any configurable model XMLs. Or one .zip holding them. |
  | `upload.modelFilesInvalid` | Choose .xml files, or one .zip. |
  | `upload.modelAgainHint` | These files replace the data model. A full backup or export belongs in a new dataset. |
  | `dataset.modelOnly` | Data model only |
  | `dataset.downloadFiles` | Download files |
  | `units.categories`, `units.attributes`, `units.configurableModels` | plural forms as `units.patrols` has them |
  | `load.modelOnlyNote` | This load creates event types and their choices. The dataset has no patrols. |
  | `load.modelLanguageHint` | Choose the language the site should show. A later full export should be loaded with the same one. |
  | `errors.upload_not_model` | Upload the data model files as one .zip |
  | `errors.ca_id_invalid` | The conservation area code must be 2-30 letters, digits, '-' or '_' |

  Follow `docs/translation-glossary.md` for the other four languages, and how existing error codes are keyed in the locale files (the key prefix above is a guess; use the file's own).

- [ ] **Step 7: Run everything for the front end**

  Run: `node --test "tests/js/*.test.js" && uv run pytest tests/test_web_i18n.py tests/test_static_assets.py -q`
  Expected: all pass.

- [ ] **Step 8: Commit**

  ```bash
  git add web/static web/templates tests/js tests/test_static_assets.py
  git commit -m "The app uploads data model files, and shows a model dataset and its loads as what they are"
  ```

---

### Task 10: Help pages

**Files:**
- Modify: `web/help/01-overview.md`, `web/help/03-loading.md`, and the same two files under `web/help/{es,fr,pt,sw}/`
- Test: `tests/test_help.py`

- [ ] **Step 1: Write the failing test**: each of the ten files contains the heading anchor of its new section (pick one anchor per page, the same across languages as `tests/test_help.py` already requires for other sections), and the code spans in the new sections are identical across the five languages.

- [ ] **Step 2: Run and see it fail**

  Run: `uv run pytest tests/test_help.py -q`
  Expected: FAIL.

- [ ] **Step 3: Write the sections.** `01-overview.md`: a dataset can be made from data model files alone; it shows the Data model tab; it has no patrols to browse or load. `03-loading.md`: a load of such a dataset creates event types, their choices and the event category, and nothing else; several configurable models are several loads; a full export later is a new dataset, and its load finds the same event types when the set name and event category are left as they are. Plain sentences, in the pages' existing voice.

- [ ] **Step 4: Run and see it pass**

  Run: `uv run pytest tests/test_help.py tests/test_web_i18n.py -q`
  Expected: pass.

- [ ] **Step 5: Run the whole suite, both interpreters, and the JS tests**

  Run: `uv run pytest -q && <load venv>/bin/python -m pytest -q tests/test_load_e2e.py tests/test_load_job.py && node --test "tests/js/*.test.js"`
  Expected: all pass; the counts are the baselines plus the tests this plan added.

- [ ] **Step 6: Try it for real**, locally as `web/DEPLOY.md` "Running locally" says (`BACKEND=local AUTH_DISABLED=true`): export the synthetic database with `./smart-able`, upload its `datamodel.xml` and one configurable model XML through the dialog as data model files, open the dataset, open the Data model tab, download a file and `cmp` it with the upload, and plan a load against a site if one is to hand. Report what was and was not tried.

- [ ] **Step 7: Commit**

  ```bash
  git add web/help tests/test_help.py
  git commit -m "Help: a dataset from data model files, and what its loads create"
  ```
