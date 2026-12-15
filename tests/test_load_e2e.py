"""The whole plan path for real: a synthetic SMART database is extracted and
exported, the dataset is loaded in plan mode through er-smart-sync's dry-run
client against a fake EarthRanger, and the plan has the expected counts."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
pytest.importorskip("er_smart_sync")

OWNER = {"owner_email": "dev@earthranger.com", "owner_uid": "dev_dev_at_earthranger_com", "shared_with": []}


class FakeER:
    """An empty EarthRanger site behind erclient's ERClient interface, reads
    only. Every answer has the shape the real client returns for a site with
    nothing on it. Writes never reach it (DryRunERClient intercepts them; it
    only looks the attribute up), so each write method fails if called."""

    # erclient's wrapped reads: lists, with the "data" envelope already stripped
    def get_event_categories(self, *a, **k):
        return []

    def get_event_types(self, *a, **k):
        return []

    def get_subjects(self, *a, **k):
        return []

    def get_subjectgroups(self, *a, **k):
        return []

    def _get(self, path, params=None, max_retries=None, **k):
        """The raw GETs er_smart_sync makes (ERPatrolAPI, choices). Patrol
        types, the segment form and the patrol configuration 404 on an empty
        site; ERPatrolAPI reads 404 as "not there"."""
        from erclient.er_errors import ERClientNotFound

        if path == "status":
            return {"version": "2.130.0", "preview_features": {"patrol_schemas": True}}
        if path == "user/me":
            return {"username": "ops", "is_superuser": True}
        if path == "choices":
            return {"count": 0, "next": None, "previous": None, "results": []}
        raise ERClientNotFound(f"404 from ER: {path}")

    def _fail(self, *a, **k):
        raise AssertionError("a write reached the fake site: DryRunERClient should have caught it")

    _post = _patch = post_subject = post_event_file = post_event_category = post_event_type = patch_event_type = _fail


def _plan(smart_parquet, tmp_path, monkeypatch, prepare=None, er=None, **options):
    """Extract, export and plan a load of the synthetic dataset with these options.
    prepare(export dir) may change the export before it is stored. er: the ER client to plan against,
    an empty FakeER unless given."""
    from export.__main__ import main as export_main

    work = smart_parquet.parent
    site_data = work / "site" / "data"
    site_data.mkdir(parents=True)
    (site_data / "timezones.json").write_text(json.dumps({"default": "Asia/Manila", "byCa": {"ALPHA": "Asia/Manila"}}))
    assert export_main(["--work", str(work), "--site-data", str(site_data), "--source-kind", "backup", "--source-file", "x.zip"]) == 0
    if prepare:
        prepare(work / "export")
    monkeypatch.setenv("BACKEND", "local")
    monkeypatch.setenv("LOCAL_DIR", str(tmp_path / "data"))
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    for m in ("store", "job", "load_job", "findings", "er_site"):
        sys.modules.pop(m, None)
    store = importlib.import_module("store").get_store()
    job = importlib.import_module("job")
    load_job = importlib.import_module("load_job")
    ds = store.create({"name": "alpha", "source_name": "x.zip", "status": "ready", "created_at": "2026-10-21T00:00:00+00:00",
                       "updated_at": "2026-10-21T00:00:00+00:00", **OWNER})
    store.put_export(ds, work / "export")
    store.update(ds, export=job.describe_export(work / "export"))
    site = store.create_site({"name": "fake", "url": "fake.pamdas.org", "created_at": "2026-10-21T00:00:00+00:00", **OWNER}, "tok")
    load_id = store.create_load({"dataset_id": ds, "ca_id": "ALPHA", "site_id": site, "status": "planning", "stage": None,
                                 "options": {"language": "en", "configurable_model": None, "roster_group": None, **options},
                                 "created_at": "2026-10-21T00:00:00+00:00", "updated_at": "2026-10-21T00:00:00+00:00",
                                 "continuations": 0, "findings": [], **OWNER})
    rc = load_job.Runner(store, load_id, "plan", work=tmp_path / "work",
                         migration_factory=lambda **kw: load_job.ErSmartSyncMigration(er_client=er or FakeER(), **kw),
                         check_token=lambda h, t: "ops", env={}).run()
    load = store.get_load(load_id)
    assert rc == 0 and load["status"] == "planned", load.get("error")
    return load


def test_a_windowed_plan_counts_only_the_patrols_in_it(smart_parquet, tmp_path, monkeypatch):
    load = _plan(smart_parquet, tmp_path, monkeypatch, since="2019-04-01")
    p = load["plan"]["patrols"]
    assert p["total"] == 1 and p["first"] == p["last"] and p["first"] >= "2019-04-01"
    # the second patrol has no waypoints and no track: nothing of the first one's is counted
    assert p["events"] == 0 and p["track_points"] == 0


def test_readiness_checks_only_the_patrols_in_the_window(smart_parquet, tmp_path, monkeypatch):
    # only the first patrol uses Team One, which the fake site lacks; a window holding just the
    # second must not stop on it (the patrol setup still covers the whole data model)
    load = _plan(smart_parquet, tmp_path, monkeypatch, since="2019-04-01")
    pre = [f for f in load["findings"] if f["stage"] == "preflight" and f["severity"] == "blocking"]
    assert pre == [], [f["code"] for f in pre]


def test_a_data_model_plan_end_to_end(smart_parquet, tmp_path, monkeypatch):
    load = _plan(smart_parquet, tmp_path, monkeypatch, scope="datamodel")
    assert "patrols" not in load["plan"] and load["stage"] == "patrol_datamodel"
    assert load["plan"]["event_types"]["create"] and load["plan"]["patrol_types"]["create"]
    assert "preflight" not in load["stages"]
    # the rangers are listed, with no patrols from this load (it imports none) but their whole history
    assert {r["name"]: (r["patrols"], r["patrols_total"]) for r in load["rangers"]} == {"Ana Cruz": (0, 2), "Ben Reyes": (0, 1)}


def test_plan_mode_end_to_end(smart_parquet, tmp_path, monkeypatch):
    from export.__main__ import main as export_main

    work = smart_parquet.parent
    site_data = work / "site" / "data"
    site_data.mkdir(parents=True)
    (site_data / "timezones.json").write_text(json.dumps({"default": "Asia/Manila", "byCa": {"ALPHA": "Asia/Manila"}}))
    assert export_main(["--work", str(work), "--site-data", str(site_data), "--source-kind", "backup", "--source-file", "x.zip"]) == 0

    monkeypatch.setenv("BACKEND", "local")
    monkeypatch.setenv("LOCAL_DIR", str(tmp_path / "data"))
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    for m in ("store", "job", "load_job", "findings", "er_site"):
        sys.modules.pop(m, None)
    store = importlib.import_module("store").get_store()
    job = importlib.import_module("job")
    load_job = importlib.import_module("load_job")

    ds = store.create({"name": "alpha", "source_name": "x.zip", "status": "ready", "created_at": "2026-10-21T00:00:00+00:00",
                       "updated_at": "2026-10-21T00:00:00+00:00", **OWNER})
    store.put_export(ds, work / "export")
    export = job.describe_export(work / "export")
    store.update(ds, export=export)
    assert [e["dir"] for e in export] == ["ALPHA"] and export[0]["patrols"] == 2

    site = store.create_site({"name": "fake", "url": "fake.pamdas.org", "created_at": "2026-10-21T00:00:00+00:00", **OWNER}, "tok")
    load_id = store.create_load({"dataset_id": ds, "ca_id": "ALPHA", "site_id": site, "status": "planning", "stage": None,
                                 "options": {"language": "en", "configurable_model": None, "roster_group": None},
                                 "created_at": "2026-10-21T00:00:00+00:00", "updated_at": "2026-10-21T00:00:00+00:00",
                                 "continuations": 0, "findings": [], **OWNER})

    def factory(**kw):
        return load_job.ErSmartSyncMigration(er_client=FakeER(), **kw)

    rc = load_job.Runner(store, load_id, "plan", work=tmp_path / "work", migration_factory=factory,
                         check_token=lambda h, t: "ops", env={}).run()
    load = store.get_load(load_id)
    assert rc == 0 and load["status"] == "planned", load.get("error")
    plan = load["plan"]
    assert plan["patrols"]["total"] == 2 and plan["patrols"]["already_done"] == 0
    assert plan["event_types"]["create"], "the dry run should plan event types for the synthetic data model"
    assert any(e["value"] == "patrol_foot" for e in plan["patrol_types"]["create"])
    # both rangers patrol, so both become subjects, named; a plan has no id for them (er-smart-sync's
    # placeholder must not surface as a value)
    assert sorted(e["label"] for e in plan["subjects"]["create"]) == ["Ana Cruz", "Ben Reyes"]
    assert all(e["value"] is None for e in plan["subjects"]["create"])
    # the rangers list names the same people, with how many patrols each appears on, for their accounts
    # Ana is on both patrols, Ben on one; a plan creates no subjects
    assert {r["name"]: (r["patrols"], r["patrols_total"]) for r in load["rangers"]} == {"Ana Cruz": (2, 2), "Ben Reyes": (1, 1)}
    assert all(r["subject_id"] is None and not r["deleted"] for r in load["rangers"])
    codes = {f["code"] for f in load["findings"]}
    assert "team" in codes   # Team One is not on the fake site
    # the empty site lacks the data model the run will write, so those preflight findings are info;
    # only the missing team blocks (nothing a load creates)
    blocking_preflight = {f["code"] for f in load["findings"] if f["stage"] == "preflight" and f["severity"] == "blocking"}
    assert blocking_preflight == {"teams"}, blocking_preflight   # the first patrol's team
    # every observation's reporter resolves through the subjects the run creates: no observers warning in the plan
    assert "observers" not in {f["code"] for f in load["findings"]}
    created = {f["code"] for f in load["findings"] if f["title"].startswith("Will be created by this load: ")}
    assert {"patrol_types", "segment_schema", "subjects", "event_types"} <= created
    team = [f for f in load["findings"] if f["code"] == "team"]
    assert team and all(f["severity"] == "blocking" for f in team)
    assert store.get_load_file(ds, load_id, "plan.json") and store.get_load_file(ds, load_id, "checklist.md")


def test_a_plan_keeps_only_the_observers_setup_cannot_resolve(smart_parquet, tmp_path, monkeypatch):
    """The plan's observers check runs against the subjects setup plans: an
    observation whose observer is unknown on a leg with no members survives as
    a warning; a failure of the check is a check_failed finding, not a crash."""
    _plan(smart_parquet, tmp_path, monkeypatch)
    load_job = importlib.import_module("load_job")
    m = load_job.ErSmartSyncMigration(bundle_dir=smart_parquet.parent / "export" / "ALPHA" / "bundle", load_dir=tmp_path / "ld",
                                      host="fake.pamdas.org", token="t", options={"language": "en"}, dry_run=True,
                                      ca_identifier="smart-050500", er_client=FakeER())
    leg = m.bundle.patrols[0]["legs"][0]
    leg["members"] = []
    n = 0
    for w in leg["waypoints"]:
        for g in w["observation_groups"]:
            for o in g["observations"]:
                o["employee_uuid"] = "0" * 32   # nobody SMART knows
                n += 1
    assert n > 0
    (f,) = m._observers_after_setup()
    assert f["code"] == "observers" and f["level"] == "warning" and f["count"] == n
    assert m.bundle.patrols[0]["uuid"] in f["affected_patrols"]
    # the whole plan's preflight carries it, through the dry-mode path
    report = m.preflight()
    assert [f["code"] for f in report["warnings"] if f["code"] == "observers"] == ["observers"]
    # a site read that fails inside the extra check is a finding the operator can act on
    m.api.list_subjects = lambda: (_ for _ in ()).throw(RuntimeError("502 from ER"))
    (f,) = m._observers_after_setup()
    assert f["code"] == "check_failed" and "502 from ER" in f["message"]


# ---- the bundle's tracks are read a patrol at a time (bundle version 2), never all at once
@pytest.fixture
def track_reads(monkeypatch):
    """What the load asked the bundle's tracks for: ("patrol", uuid) for one patrol's, ("all",) for every track."""
    from er_smart_sync.bundle import TrackStore

    asked = []
    for_patrol, iterate = TrackStore.for_patrol, TrackStore.__iter__
    monkeypatch.setattr(TrackStore, "for_patrol", lambda self, u: asked.append(("patrol", u)) or for_patrol(self, u))
    monkeypatch.setattr(TrackStore, "__iter__", lambda self: asked.append(("all",)) or iterate(self))
    return asked


def test_a_plan_never_reads_every_track(smart_parquet, tmp_path, monkeypatch, track_reads):
    load = _plan(smart_parquet, tmp_path, monkeypatch)
    assert load["plan"]["patrols"]["total"] == 2 and load["plan"]["patrols"]["track_points"] == 2
    assert ("all",) not in track_reads


def test_a_windowed_plan_reads_no_track_of_a_patrol_outside_it(smart_parquet, tmp_path, monkeypatch, track_reads):
    load = _plan(smart_parquet, tmp_path, monkeypatch, since="2019-04-01")   # only the second patrol, which has no track
    assert load["plan"]["patrols"]["total"] == 1 and load["plan"]["patrols"]["track_points"] == 0
    assert track_reads == []   # a plan counts from the index and reads no track at all


def test_a_windowed_plan_counts_its_patrols_points_from_the_index(smart_parquet, tmp_path, monkeypatch, track_reads):
    load = _plan(smart_parquet, tmp_path, monkeypatch, until="2019-03-31")   # only the first patrol, whose track has two points
    assert load["plan"]["patrols"]["total"] == 1 and load["plan"]["patrols"]["track_points"] == 2
    assert ("all",) not in track_reads


def _as_version_1(export_dir: Path):
    """Rewrite the exported bundle the way smart-able wrote it before version 2."""
    b = export_dir / "ALPHA" / "bundle"
    tracks = [json.loads(l) for l in (b / "tracks.jsonl").read_text().splitlines()]
    (b / "tracks.jsonl").unlink()
    (b / "tracks.index.json").unlink()
    (b / "tracks.json").write_text(json.dumps({"tracks": tracks}, indent=1))
    m = json.loads((b / "manifest.json").read_text())
    m["bundle_schema_version"] = 1
    (b / "manifest.json").write_text(json.dumps(m, indent=1))


@pytest.mark.parametrize("options", [{}, {"until": "2019-03-31"}, {"since": "2019-04-01"}])
def test_a_dataset_extracted_before_version_2_still_plans_the_same(smart_parquet, tmp_path, monkeypatch, options):
    import shutil

    new = _plan(smart_parquet, tmp_path / "new", monkeypatch, **options)
    shutil.rmtree(smart_parquet.parent / "export")
    shutil.rmtree(smart_parquet.parent / "site")
    old = _plan(smart_parquet, tmp_path / "old", monkeypatch, prepare=_as_version_1, **options)
    assert old["plan"]["patrols"] == new["plan"]["patrols"]
    assert [(f["stage"], f["code"]) for f in old["findings"]] == [(f["stage"], f["code"]) for f in new["findings"]]


# ---- the contract between this repository's exporter and er-smart-sync's reader: the bytes one
# writes are the bytes the other reads. Each side's own tests write the tracks with its own code.
def test_what_the_exporter_writes_is_what_er_smart_sync_reads(tmp_path):
    from er_smart_sync.bundle import load_bundle
    from export.bundle import validate_bundle_dir, write_tracks

    import er_smart_sync
    fixture = Path(er_smart_sync.__file__).parents[2] / "tests" / "fixtures" / "smart_demo_bundle"
    if not fixture.is_dir():
        pytest.skip("er-smart-sync is installed without its tests (not an editable checkout)")
    import shutil
    b = tmp_path / "bundle"
    shutil.copytree(fixture, b)
    tracks = json.loads((b / "tracks.json").read_text())["tracks"]
    assert len({t["patrol_uuid"] for t in tracks}) > 1
    tracks[0]["note"] = "é—ñ \u2028 line\nbreak 🐘"   # bytes are not characters, and a line holds no raw newline
    (b / "tracks.json").unlink()
    m = json.loads((b / "manifest.json").read_text())
    m["bundle_schema_version"] = 2
    (b / "manifest.json").write_text(json.dumps(m))
    index = write_tracks(tracks, b)["patrols"]
    assert validate_bundle_dir(b) == []
    got = load_bundle(b)
    key = lambda t: t["uuid"]   # noqa: E731
    for u in {t["patrol_uuid"] for t in tracks}:
        mine = [t for t in tracks if t["patrol_uuid"] == u]
        assert sorted(got.tracks.for_patrol(u), key=key) == sorted(mine, key=key)
        assert got.tracks.points(u) == index[u]["points"] == sum(len(p["coordinates"]) for t in mine for p in t["parts"])
    assert len(got.tracks) == len(tracks) == m["counts"]["tracks"]
    write_tracks([], b)
    assert validate_bundle_dir(b) == [] and list(load_bundle(b).tracks) == []


def test_an_exported_bundle_imports_its_tracks(smart_parquet, tmp_path):
    """The exporter's bundle through er-smart-sync's by-day lookup, as an import builds it for a patrol."""
    from er_smart_sync.bundle import load_bundle
    from er_smart_sync.patrol_times import tracks_by_day
    from export.bundle import build_tracks, write_bundle
    from export.smartdb import SmartDb, hyphenate
    from tests.conftest import CA_A, DAY_1, PATROL_1
    from zoneinfo import ZoneInfo

    db = SmartDb(smart_parquet)
    out = tmp_path / "bundle"
    write_bundle(db, db.cas()[0], out, "Asia/Manila", "configured", None, {"kind": "backup", "file": "x.zip"})
    b = load_bundle(out)
    assert b.manifest.bundle_schema_version == 2
    by_day = tracks_by_day(b.tracks.for_patrol(hyphenate(PATROL_1)))
    assert by_day == {hyphenate(DAY_1): build_tracks(db, CA_A, ZoneInfo("Asia/Manila"), [])["tracks"]}
    other = next(p["uuid"] for p in b.patrols if p["uuid"] != hyphenate(PATROL_1))
    assert b.tracks.for_patrol(other) == [] and b.tracks.points(hyphenate(PATROL_1)) == 2


# ---- several conservation areas into one site (GUNDI-5946)

CM = "00000000000000000000000000000600"
OTHER_CM = "00000000000000000000000000000777"


def _export(smart_parquet):
    """The synthetic dataset's export folder for ALPHA: the bundle, its data model and its configurable model."""
    from export.__main__ import main as export_main

    work = smart_parquet.parent
    site_data = work / "site" / "data"
    site_data.mkdir(parents=True)
    (site_data / "timezones.json").write_text(json.dumps({"default": "Asia/Manila", "byCa": {"ALPHA": "Asia/Manila"}}))
    assert export_main(["--work", str(work), "--site-data", str(site_data), "--source-kind", "backup", "--source-file", "x.zip"]) == 0
    return work / "export" / "ALPHA"


def _another_area(src: Path, dst: Path, *, differs=False) -> Path:
    """A second conservation area's export of the same data: its copy of the configurable model has its
    own uuid, as every area's does, and the same name. With differs, its list offers lion where the first
    offers elephant, and its Species field has another title."""
    import shutil

    shutil.copytree(src, dst)
    (dst / f"configurable_model_{CM}.xml").rename(dst / f"configurable_model_{OTHER_CM}.xml")
    dm = dst / "datamodel.json"
    dm.write_text(dm.read_text().replace(CM, OTHER_CM))
    if differs:
        cm = dst / f"configurable_model_{OTHER_CM}.xml"
        text = cm.read_text()
        assert 'keyRef="elephant"' in text
        cm.write_text(text.replace('keyRef="elephant"', 'keyRef="lion"').replace('value="Elephant"', 'value="Lion"').replace('value="Éléphant"', 'value="Lion"'))
        xml = dst / "datamodel.xml"
        assert '<names language_code="en" value="Species"/>' in xml.read_text()
        xml.write_text(xml.read_text().replace('<names language_code="en" value="Species"/>', '<names language_code="en" value="Species seen"/>'))
    return dst


@pytest.fixture
def load_job(monkeypatch, tmp_path):
    monkeypatch.setenv("BACKEND", "local")
    monkeypatch.setenv("LOCAL_DIR", str(tmp_path / "data"))
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    for m in ("store", "job", "load_job", "findings", "er_site"):
        sys.modules.pop(m, None)
    return importlib.import_module("load_job")


def _migration(load_job, export_dir, site, tmp_path, *, cm=CM, dry_run=False, category="smart-a", **options):
    return load_job.ErSmartSyncMigration(er_client=site, bundle_dir=export_dir / "bundle", load_dir=tmp_path / f"ld-{export_dir.name}",
                                         host="fake.pamdas.org", token="tok", dry_run=dry_run, ca_identifier=category,
                                         options={"language": "en", "configurable_model": cm, **options})


def _active(site):
    return {(f, v) for f in site.choice_fields() for v, c in site.choices(f).items() if c["is_active"]}


def test_two_copies_of_one_model_write_one_prefix(smart_parquet, tmp_path, load_job):
    from tests.fake_site import FakeSite

    a = _export(smart_parquet)
    b = _another_area(a, tmp_path / "BETA")
    F = sys.modules["findings"]
    sets = [_migration(load_job, d, FakeSite(), tmp_path, cm=cm).resolve_set() for d, cm in ((a, CM), (b, OTHER_CM))]
    assert sets[0] == sets[1] == {"name": "Alpha mobile model", "prefix": F.set_prefix("Alpha mobile model"), "old": False}
    assert CM not in sets[0]["prefix"] and OTHER_CM not in sets[0]["prefix"]
    # the operator's set name decides, whatever the model is called
    named = _migration(load_job, a, FakeSite(), tmp_path, event_type_set="Region 5").resolve_set()
    assert named == {"name": "Region 5", "prefix": F.set_prefix("region  5"), "old": False}


def test_a_site_with_the_old_set_keeps_it(smart_parquet, tmp_path, load_job):
    from tests.fake_site import FakeSite

    a = _export(smart_parquet)
    site = FakeSite()
    site.post_event_type(event_type={"value": f"smart-ca-import_{CM}_animals_liveanimals", "display": "Live animals",
                                     "category": "smart_050500", "schema": {}, "is_active": False}, version="v2")
    site.post_event_category(data={"value": "smart_050500", "display": "x"})
    m = _migration(load_job, a, site, tmp_path, event_type_set="Region 5")
    assert m.resolve_set() == {"name": None, "prefix": f"smart-ca-import_{CM}", "old": True}
    assert m.event_type_prefix == f"smart-ca-import_{CM}"
    stats = m.push_datamodel()
    assert all(v.startswith(f"smart-ca-import_{CM}_") for v in site.event_types())
    assert stats["event_category"] == "smart_050500"   # and its types stay where they were
    # another area, whose model has another uuid, is not held back by it
    other = _migration(load_job, _another_area(a, tmp_path / "BETA"), site, tmp_path, cm=OTHER_CM)
    assert other.resolve_set()["old"] is False


def test_a_load_made_before_set_names_gets_the_models_label(smart_parquet, tmp_path, load_job):
    from tests.fake_site import FakeSite

    m = _migration(load_job, _export(smart_parquet), FakeSite(), tmp_path)   # options carry no event_type_set
    assert m.set_name == "Alpha mobile model" and m.resolve_set()["name"] == "Alpha mobile model"


def test_a_load_without_a_model_reads_nothing_to_resolve_its_set(smart_parquet, tmp_path, load_job):
    class NoReads:
        def __getattr__(self, name):
            raise AssertionError(f"{name} was called to resolve the set of a load with no configurable model")

    m = _migration(load_job, _export(smart_parquet), NoReads(), tmp_path, cm=None)
    assert m.resolve_set() == {"name": None, "prefix": "smart-ca-import", "old": False}
    assert m.set_name is None and m.event_type_prefix == "smart-ca-import"


def test_the_job_records_the_set_and_its_category(smart_parquet, tmp_path, monkeypatch):
    load = _plan(smart_parquet, tmp_path, monkeypatch, scope="datamodel", configurable_model=CM, event_type_set="Region 5")
    F = sys.modules["findings"]
    recorded = load["event_type_set"]
    assert recorded["name"] == "Region 5" and recorded["prefix"] == F.set_prefix("Region 5") and recorded["old"] is False
    assert recorded["category"] and load["plan"]["event_type_set"] == recorded
    assert all(e["value"].startswith(recorded["prefix"] + "_") for e in load["plan"]["event_types"]["create"])
    assert not [f for f in load["findings"] if f["code"] == "shared_set_changes"]   # an empty site: nothing is shared yet


@pytest.mark.parametrize("differs", [False, True])
def test_the_plan_warns_when_a_shared_set_would_change(smart_parquet, tmp_path, load_job, differs):
    from tests.fake_site import FakeSite

    F = sys.modules["findings"]
    a = _export(smart_parquet)
    site = FakeSite()
    _migration(load_job, a, site, tmp_path).push_datamodel()
    before = site.event_types()
    b = _migration(load_job, _another_area(a, tmp_path / "BETA", differs=differs), site, tmp_path, cm=OTHER_CM, dry_run=True)
    b.resolve_set()
    f = F.shared_set_changes(datamodel_stats=b.push_datamodel())
    assert site.event_types() == before   # a plan writes nothing
    if differs:   # the option it adds; the event type it would change is event_types_overwritten's to name
        assert f["severity"] == "warning" and f["values"] == [] and "adds: 1" in f["detail"]
        assert [d["value"] for d in b.differences] == [F.set_prefix("Alpha mobile model") + "_animals_liveanimals"]
    else:
        assert f is None and b.differences == []


@pytest.mark.parametrize("order", ["a_then_b", "b_then_a"])
def test_two_areas_share_one_set_and_take_nothing_from_each_other(smart_parquet, tmp_path, load_job, order):
    from tests.fake_site import FakeSite

    F = sys.modules["findings"]
    a = _export(smart_parquet)
    b = _another_area(a, tmp_path / "BETA", differs=True)
    areas = [(a, CM, "smart-a"), (b, OTHER_CM, "smart-b")]
    if order == "b_then_a":
        areas.reverse()
    site = FakeSite()
    (d1, cm1, cat1), (d2, cm2, cat2) = areas
    _migration(load_job, d1, site, tmp_path, cm=cm1, category=cat1).push_datamodel()
    first_types, first_active, first_categories = site.event_types(), _active(site), site.categories()
    alone = FakeSite()
    _migration(load_job, d2, alone, tmp_path, cm=cm2, category=cat2).push_datamodel()

    _migration(load_job, d2, site, tmp_path, cm=cm2, category=cat2).push_datamodel()

    types = site.event_types()
    prefix = F.set_prefix("Alpha mobile model") + "_"
    # one set: each event type once, all under the name's prefix, none under either model's uuid
    assert set(types) == set(first_types) | set(alone.event_types()) and all(v.startswith(prefix) for v in types)
    # nothing taken from the first area
    for v, t in first_types.items():
        assert types[v]["category"] == t["category"] and (types[v]["is_active"] or not t["is_active"]), v
    assert first_active <= _active(site) and _active(alone) <= _active(site)
    assert {v for _, v in _active(site)} >= {"elephant", "lion"}
    assert site.categories() == first_categories and len(first_categories) == 1


# ---- event types the site already has: kept, or updated from SMART (GUNDI-5949)

def _props(site, value):
    return site._types[value]["schema"]["json"]["properties"]


def _add_field(site, value, key="site_note"):
    """What an administrator does on the site: one more field in an event type's form."""
    _props(site, value)[key] = {"type": "string", "title": "Site note"}


def _loaded_site(load_job, export_dir, tmp_path):
    """A site with the export's data model pushed for real, and one of its event types' values."""
    from tests.fake_site import FakeSite

    site = FakeSite()
    _migration(load_job, export_dir, site, tmp_path).push_datamodel()
    return site, sorted(site.event_types())[0]


@pytest.mark.parametrize("existing", ["keep", "update"])
def test_the_plan_names_an_event_type_changed_on_the_site(smart_parquet, tmp_path, load_job, existing):
    a = _export(smart_parquet)
    site, value = _loaded_site(load_job, a, tmp_path)
    _add_field(site, value)
    m = _migration(load_job, a, site, tmp_path, dry_run=True, existing_event_types=existing)
    stats = m.push_datamodel()
    assert "event_type_differences" not in stats   # the list is the plan's, not the stage's
    assert [(d["value"], d["site_only"], d["smart_only"]) for d in m.differences] == [(value, ["site_note"], [])]
    patched = [kw["event_type"]["value"] for name, _, kw in m.dry_calls if name == "patch_event_type"]
    assert patched == ([] if existing == "keep" else [value])
    assert "site_note" in _props(site, value)   # a plan writes nothing


def test_a_keep_plan_into_an_empty_site_has_no_difference(smart_parquet, tmp_path, load_job):
    from tests.fake_site import FakeSite

    m = _migration(load_job, _export(smart_parquet), FakeSite(), tmp_path, dry_run=True, existing_event_types="keep")
    stats = m.push_datamodel()
    created = [n for n, _, _ in m.dry_calls if n == "post_event_type"]
    assert m.differences == [] and created and stats["event_types_created"] == len(created)


class _SiteWithPatrolSide:
    """A FakeSite's event types and choices, and FakeER's empty patrol side: what a whole plan reads."""

    def __init__(self, site):
        self._fake_site, self._fake_er = site, FakeER()

    def _get(self, path=None, params=None, **k):
        if path == "choices":
            return self._fake_site._get(path=path, params=params)
        return self._fake_er._get(path, params)

    def __getattr__(self, name):
        if name in ("get_event_types", "get_event_categories"):
            return getattr(self._fake_site, name)
        return getattr(self._fake_er, name)


@pytest.mark.parametrize("existing, change, code", [
    ("update", "added", "event_types_overwritten"), ("keep", "added", None), ("keep", "removed", "event_types_missing_fields")])
def test_a_plan_through_the_job_warns_by_the_loads_choice(smart_parquet, tmp_path, monkeypatch, existing, change, code):
    from tests.fake_site import FakeSite

    site, value = FakeSite(), None

    def prepare(export_root):   # the site already has this export's event types, and one was changed there
        nonlocal value
        lj = importlib.import_module("load_job") if "load_job" in sys.modules else None
        monkeypatch.syspath_prepend(str(ROOT / "web"))
        lj = lj or importlib.import_module("load_job")
        _migration(lj, export_root / "ALPHA", site, tmp_path, existing_event_types="update").push_datamodel()
        value = sorted(site.event_types())[0]
        if change == "added":
            _add_field(site, value)
        else:
            required = set(site._types[value]["schema"]["json"]["required"])
            del _props(site, value)[sorted(set(_props(site, value)) - required)[0]]

    load = _plan(smart_parquet, tmp_path, monkeypatch, prepare=prepare, er=_SiteWithPatrolSide(site), scope="datamodel",
                 configurable_model=CM, existing_event_types=existing)
    codes = {f["code"]: f for f in load["findings"] if f["code"].startswith("event_types_")}
    assert set(codes) == ({code} if code else set())
    if code:
        assert codes[code]["values"] == [value] and codes[code]["severity"] == "warning"
    differ = load["plan"]["event_types"]["differ"]
    assert [d["value"] for d in differ] == [value] and load["plan"]["existing_event_types"] == existing
    assert (differ[0]["site_only"] == ["site_note"]) is (change == "added") and bool(differ[0]["smart_only"]) is (change == "removed")
    rest = json.dumps({"stages": load["stages"], "log": load.get("log_tail")})
    assert "event_type_differences" not in rest and "site_note" not in rest


def _site_an_administrator_changed(load_job, a, tmp_path):
    """Area A loaded; then, on the site: a field added to an event type, which was also turned off, an
    option renamed and another turned off. Returns the site and what was changed."""
    site, value = _loaded_site(load_job, a, tmp_path)
    _add_field(site, value)
    site._types[value]["is_active"] = False
    options = sorted((rec["field"], rec["value"], rec["id"]) for rec in site._choices.values())
    assert len(options) >= 2, "the test needs two options"
    renamed, off_option = options[0][2], options[1][2]
    site._choices[renamed]["display"] = "Renamed on the site"
    site._choices[off_option]["is_active"] = False
    return site, value, renamed, off_option


def test_a_field_added_on_the_site_is_still_there_after_a_keep_load(smart_parquet, tmp_path, load_job):
    a = _export(smart_parquet)
    site, value, renamed, off_option = _site_an_administrator_changed(load_job, a, tmp_path)
    gone = next(v for v in sorted(site.event_types()) if v != value)
    was = site._types.pop(gone)   # an event type the site lacks is still created
    before = site.event_types()
    b = _another_area(a, tmp_path / "BETA", differs=True)

    stats = _migration(load_job, b, site, tmp_path, cm=OTHER_CM, category="smart-b", existing_event_types="keep").push_datamodel()

    after = site.event_types()
    assert "site_note" in _props(site, value)
    assert {v: t for v, t in after.items() if v != gone} == before   # nothing the site had was written: the type is still off
    assert after[gone]["is_active"] == was["is_active"] and after[gone]["schema"] == was["schema"]
    assert after[gone]["category"] == before[value]["category"]   # in the set's category, not this load's
    assert site._choices[renamed]["display"] == "Renamed on the site" and site._choices[off_option]["is_active"] is False
    assert "lion" in {v for _, v in _active(site)}   # area B's own option was added
    assert stats["event_types_updated"] == 0 and stats["choices_updated"] == 0 and stats["choices_deactivated"] == 0


def test_an_update_load_removes_it(smart_parquet, tmp_path, load_job):
    a = _export(smart_parquet)
    site, value, renamed, off_option = _site_an_administrator_changed(load_job, a, tmp_path)
    _migration(load_job, a, site, tmp_path, existing_event_types="update").push_datamodel()
    assert "site_note" not in _props(site, value) and site.event_types()[value]["is_active"]
    assert site._choices[renamed]["display"] != "Renamed on the site"
    assert site._choices[off_option]["is_active"]


# ---- independent incidents, through the real er-smart-sync (0.16.0 reads them)
def test_a_plan_counts_the_areas_incidents_and_a_window_selects_them_by_their_own_day(smart_parquet, tmp_path, monkeypatch):
    from tests.test_bundle import INC, _with_an_incident
    _with_an_incident(smart_parquet)   # one incident, on 2021-06-01, recorded by someone who never patrolled
    load = _plan(smart_parquet, tmp_path, monkeypatch)
    assert load["plan"]["incidents"] == {"total": 1, "already_done": 0, "events": 1}
    assert load["stages"]["import"]["metrics"]["incidents_planned"] == 1
    # whoever recorded it is planned a subject, so its event will say who reported it: no finding about that
    assert not [f for f in load["findings"] if f["code"] == "observers"], [f["title"] for f in load["findings"]]


def test_a_window_before_the_incident_leaves_it_out(smart_parquet, tmp_path, monkeypatch):
    from tests.test_bundle import _with_an_incident
    _with_an_incident(smart_parquet)
    load = _plan(smart_parquet, tmp_path, monkeypatch, until="2019-12-31")
    assert "incidents" not in load["plan"] and load["plan"]["patrols"]["total"] == 2


def test_a_data_model_only_load_plans_no_incidents(smart_parquet, tmp_path, monkeypatch):
    from tests.test_bundle import _with_an_incident
    _with_an_incident(smart_parquet)
    load = _plan(smart_parquet, tmp_path, monkeypatch, scope="datamodel")
    assert "incidents" not in load["plan"]


# ---- a model dataset (data model files alone): the data model, and nothing of patrols
MODEL_LABEL = "Alpha mobile model"


def _model_export(smart_parquet, tmp_path, recode=None, exported=None) -> Path:
    """A model dataset's export folder for ALPHA, written from the synthetic export's XML files as an upload
    of them would be: the model files and datamodel.json, no bundle."""
    import zipfile
    from export.model_files import read_upload, write_dataset

    xml = {f.name: f.read_bytes() for f in (exported or _export(smart_parquet)).glob("*.xml")}   # _export runs once a test
    if recode:
        xml = {name: recode(name, data) for name, data in xml.items()}
    z = tmp_path / "model-upload.zip"
    with zipfile.ZipFile(z, "w") as f:
        for name, data in xml.items():
            f.writestr(name, data)
    index = tmp_path / "index.html"
    index.write_text("<html></html>")
    write_dataset(read_upload(z), "ALPHA", tmp_path / "model-dataset", index)
    d = tmp_path / "model-dataset" / "export" / "ALPHA"
    assert not (d / "bundle").exists()
    return d


def _model_only(load_job, export_dir, site, tmp_path, **options):
    """The migration a model-only load builds, with the options create_load stores by default."""
    from export.model_files import cm_uuid

    F = sys.modules["findings"]
    opts = {"language": "en", "configurable_model": cm_uuid(MODEL_LABEL), "event_type_set": MODEL_LABEL, "roster_group": None,
            "event_category": F.set_category(MODEL_LABEL), "existing_event_types": "keep", "scope": "datamodel",
            "since": None, "until": None, "model_only": True, **options}
    if opts["event_type_set"] is None:   # as a load made before set names: the set is named by datamodel.json
        del opts["event_type_set"]
    return load_job.ErSmartSyncMigration(er_client=site, bundle_dir=None, export_dir=export_dir, load_dir=tmp_path / "ld-model",
                                         host="fake.pamdas.org", token="tok", dry_run=False,
                                         ca_identifier=opts["event_category"], options=opts)


def test_a_model_only_load_writes_event_types_and_nothing_else(smart_parquet, tmp_path, load_job):
    from tests.fake_site import FakeSite

    F = sys.modules["findings"]
    site = FakeSite()
    m = _model_only(load_job, _model_export(smart_parquet, tmp_path), site, tmp_path, event_type_set=None)
    assert m.bundle is None and m.ledger is None and m.ns is None
    assert m.set_name == MODEL_LABEL   # read from the model dataset's datamodel.json, as a backup's load reads it
    assert m.resolve_set() == {"name": MODEL_LABEL, "prefix": F.set_prefix(MODEL_LABEL), "old": False}
    stats = m.push_datamodel()
    types = site.event_types()
    assert types and stats["event_types_created"] == len(types)
    assert all(v.startswith(F.set_prefix(MODEL_LABEL) + "_") for v in types)
    assert {v for _, v in _active(site)} >= {"elephant"}   # the model's dropdown choices
    assert site.categories() == {stats["event_category"]}   # one event category
    # event categories, event types and their choices, and nothing else: no patrol type, patrol field,
    # subject or subject group
    assert {name for name, _ in site.writes} <= {"post_event_category", "post_event_type", "patch_event_type", "_post", "_patch"}
    assert all(path == "choices" or path.startswith("choices/") for name, path in site.writes if name in ("_post", "_patch")), site.writes


def test_a_full_load_after_a_model_only_load_creates_none_again(smart_parquet, tmp_path, load_job):
    """The same model, uploaded as model files and later exported from a backup, lands on one set of event
    types: the two carry different configurable model uuids (cm_uuid(label) and SMART's own), and both
    name the set by the model's label."""
    from export.model_files import cm_uuid
    from tests.fake_site import FakeSite

    F = sys.modules["findings"]
    site = FakeSite()
    first = _model_only(load_job, _model_export(smart_parquet, tmp_path), site, tmp_path)
    first.push_datamodel()
    first_types, first_active, first_categories = site.event_types(), _active(site), site.categories()
    first_active_types = {v for v, t in first_types.items() if t["is_active"]}
    first_lists = {f: site.choices(f) for f in site.choice_fields()}
    assert first_active_types

    backup = _migration(load_job, smart_parquet.parent / "export" / "ALPHA", site, tmp_path, category=F.set_category(MODEL_LABEL))
    assert backup.cm_uuid == CM != cm_uuid(MODEL_LABEL)
    assert backup.resolve_set() == first.resolve_set()
    stats = backup.push_datamodel()

    types = site.event_types()
    created = set(types) - set(first_types)
    assert stats["event_types_created"] == len(created)
    # what it creates are the inactive types for retired categories the bundle's observations use, if any
    assert all(not types[v]["is_active"] for v in created), created
    assert {v for v, t in types.items() if t["is_active"]} == first_active_types
    assert {v: types[v] for v in first_types} == first_types   # the model-only load's types, as it left them
    assert {f: site.choices(f) for f in first_lists} == first_lists and first_active <= _active(site)
    assert all(v.startswith(F.set_prefix(MODEL_LABEL) + "_") for v in types)   # one set prefix
    assert site.categories() == first_categories and len(first_categories) == 1


def test_the_methods_a_model_only_load_never_calls_raise(smart_parquet, tmp_path, load_job):
    from tests.fake_site import FakeSite

    m = _model_only(load_job, _model_export(smart_parquet, tmp_path), FakeSite(), tmp_path)
    for call in (lambda: m.patrol_datamodel(tmp_path), m.preflight, m.patrols, m.rangers, m.counts, m.ledger_done,
                 m.incidents, m.incidents_done, m.ca_uuid, lambda: m.import_patrols(lambda p: None, None)):
        with pytest.raises(RuntimeError, match="a model-only load has no patrols"):
            call()


# --- a model file in another text encoding (review of pull request 69) ---

def _as(encoding, declared):
    """The same XML text in another encoding, its declaration saying so."""
    def recode(name, data):
        text = data.decode("utf-8")
        assert 'encoding="UTF-8"' in text.split("?>", 1)[0]
        return text.replace('encoding="UTF-8"', f'encoding="{declared}"', 1).encode(encoding)
    return recode


@pytest.mark.parametrize("which, encoding, declared", [
    ("configurable_model", "utf-16", "UTF-16"),      # the review's case: a UTF-16 configurable model
    ("datamodel", "utf-16", "UTF-16"),
    ("datamodel", "utf-16-le", "UTF-16"),            # no byte order mark; expat reads it by the declaration... or not at all
    ("datamodel", "latin-1", "ISO-8859-1"),
])
def test_a_model_file_in_another_encoding_loads_as_its_utf8_twin_does(smart_parquet, tmp_path, load_job, which, encoding, declared):
    """The intake accepts any encoding the XML parser reads and keeps the bytes. The library opens the
    files as UTF-8 text, so the load gives it the same text in UTF-8: the event types it makes are the
    ones the UTF-8 file makes, and the stored file is not touched."""
    from tests.fake_site import FakeSite
    from export.model_files import ModelRefusal

    exported = _export(smart_parquet)
    (tmp_path / "plain").mkdir()
    plain_site = FakeSite()
    _model_only(load_job, _model_export(smart_parquet, tmp_path / "plain", exported=exported), plain_site, tmp_path / "plain").push_datamodel()

    def recode(name, data):
        return _as(encoding, declared)(name, data) if name.startswith(which) else data
    (tmp_path / "other").mkdir()
    try:
        export_dir = _model_export(smart_parquet, tmp_path / "other", recode=recode, exported=exported)
    except ModelRefusal:
        pytest.skip("the intake refuses this encoding, so no load can meet it")
    stored = {f.name: f.read_bytes() for f in export_dir.glob("*.xml")}
    site = FakeSite()
    _model_only(load_job, export_dir, site, tmp_path / "other").push_datamodel()
    assert site.event_types() == plain_site.event_types() and site.event_types()
    assert {f.name: f.read_bytes() for f in export_dir.glob("*.xml")} == stored   # the dataset's files are as uploaded


def test_a_utf8_file_is_given_to_the_library_as_it_is(tmp_path, load_job):
    for name, data in {"plain.xml": '<?xml version="1.0" encoding="UTF-8"?><a>é</a>'.encode(),
                       "bom.xml": b"\xef\xbb\xbf" + "<a>é</a>".encode(), "none.xml": "<a>é</a>".encode(),
                       "ascii-latin1.xml": b'<?xml version="1.0" encoding="ISO-8859-1"?><a>e</a>'}.items():
        f = tmp_path / name
        f.write_bytes(data)
        assert load_job.as_utf8_file(f, tmp_path / "twins") == f, name
    assert not (tmp_path / "twins").exists()


def test_latin1_bytes_that_would_also_read_as_utf8_are_read_as_latin1(tmp_path, load_job):
    """The trap in "use it if it decodes as UTF-8": the two Latin-1 characters Ã© are the bytes of one
    UTF-8 é. The declaration decides, as it does for an XML parser."""
    f = tmp_path / "dm.xml"
    f.write_bytes('<?xml version="1.0" encoding="ISO-8859-1"?><a>Ã©</a>'.encode("latin-1"))
    twin = load_job.as_utf8_file(f, tmp_path / "twins")
    assert twin != f and twin.read_text(encoding="utf-8") == '<?xml version="1.0" encoding="UTF-8"?><a>Ã©</a>'
    assert f.read_bytes() == '<?xml version="1.0" encoding="ISO-8859-1"?><a>Ã©</a>'.encode("latin-1")


def test_a_file_in_an_encoding_python_lacks_stops_the_load_with_what_to_do(tmp_path, load_job):
    f = tmp_path / "dm.xml"
    f.write_bytes(b'<?xml version="1.0" encoding="x-nothing"?><a>\xe9</a>')
    with pytest.raises(RuntimeError, match="save it as UTF-8"):
        load_job.as_utf8_file(f, tmp_path / "twins")


# ---- several configurable models in one load
def _second_model(export: Path):
    """The area gets a second configurable model: a copy of its first under another uuid and another name."""
    area = export / "ALPHA"
    first = (area / f"configurable_model_{CM}.xml").read_text()
    dm = json.loads((area / "datamodel.json").read_text())
    entry = next(m for m in dm["configurable_models"] if m["uuid"] == CM)
    assert entry["label"] in first
    (area / f"configurable_model_{OTHER_CM}.xml").write_text(first.replace(entry["label"], "Rangers East"))
    dm["configurable_models"].append({**entry, "uuid": OTHER_CM, "label": "Rangers East"})
    (area / "datamodel.json").write_text(json.dumps(dm))


def test_a_plan_of_two_models_pushes_each_into_its_own_set_and_category(smart_parquet, tmp_path, monkeypatch):
    load = _plan(smart_parquet, tmp_path, monkeypatch, prepare=_second_model, scope="datamodel", configurable_model=CM,
                 event_type_set="Region 5", event_category="SMART",
                 more_models=[{"configurable_model": OTHER_CM, "event_type_set": "Rangers East", "event_category": "SMART"}])
    F = sys.modules["findings"]
    plan, first = load["plan"], load["event_type_set"]
    (other,) = load["more_event_type_sets"]
    assert other["name"] == "Rangers East" and other["prefix"] == F.set_prefix("Rangers East") and other["label"] == "Rangers East"
    assert first["prefix"] != other["prefix"] and first["category"] and other["category"] and first["category"] != other["category"]
    (part,) = plan["more_models"]
    assert part["event_type_set"] == other and part["event_types"]["create"]
    assert all(e["value"].startswith(other["prefix"] + "_") for e in part["event_types"]["create"])
    assert all(e["value"].startswith(first["prefix"] + "_") for e in plan["event_types"]["create"])
    # each model's category is created by its own push, and the patrol setup is planned once
    assert [e["value"] for e in part["event_categories"]["create"]] == [other["category"]]
    assert [e["value"] for e in plan["event_categories"]["create"]] == [first["category"]]
    assert plan["patrol_types"]["create"]
    created = load["stages"]["datamodel"]["metrics"]["event_types_created"]
    assert created == len(plan["event_types"]["create"]) + len(part["event_types"]["create"])


def test_a_plan_takes_the_whole_data_model_and_a_configurable_model_each_into_its_own_category(smart_parquet, tmp_path, monkeypatch):
    load = _plan(smart_parquet, tmp_path, monkeypatch, scope="datamodel", configurable_model=None, event_type_set=None,
                 event_category="smart-alpha", more_models=[{"configurable_model": CM, "event_type_set": "Region 5", "event_category": "SMART"}])
    plan, whole = load["plan"], load["event_type_set"]
    (other,) = load["more_event_type_sets"]
    assert whole["name"] is None and other["name"] == "Region 5" and whole["prefix"] != other["prefix"]
    assert whole["category"] and other["category"] and whole["category"] != other["category"]
    (part,) = plan["more_models"]
    assert plan["event_types"]["create"] and part["event_types"]["create"]
    assert all(e["value"].startswith(other["prefix"] + "_") for e in part["event_types"]["create"])
    # no event type of the whole data model falls under the configurable model's prefix, nor the other way about
    assert not any(e["value"].startswith(other["prefix"] + "_") for e in plan["event_types"]["create"])
    assert not {e["value"] for e in plan["event_types"]["create"]} & {e["value"] for e in part["event_types"]["create"]}
    assert [e["value"] for e in plan["event_categories"]["create"]] == [whole["category"]]
    assert [e["value"] for e in part["event_categories"]["create"]] == [other["category"]]


def test_a_plan_takes_the_whole_data_model_beside_a_configurable_model(smart_parquet, tmp_path, monkeypatch):
    load = _plan(smart_parquet, tmp_path, monkeypatch, scope="datamodel", configurable_model=CM, event_type_set="Region 5",
                 event_category="SMART", more_models=[{"configurable_model": None, "event_type_set": None, "event_category": "smart-alpha"}])
    first = load["event_type_set"]
    (beside,) = load["more_event_type_sets"]
    assert beside["configurable_model"] is None and beside["label"] is None and beside["name"] is None
    assert beside["category"] and beside["category"] != first["category"] and beside["prefix"] != first["prefix"]
    (part,) = load["plan"]["more_models"]
    assert part["event_types"]["create"] and not any(e["value"].startswith(first["prefix"] + "_") for e in part["event_types"]["create"])
    assert [e["value"] for e in part["event_categories"]["create"]] == [beside["category"]]
    assert all(e["value"].startswith(first["prefix"] + "_") for e in load["plan"]["event_types"]["create"])


# ---- history routed by model, and the choice of what to load
def _stamp(model):
    """Every waypoint of the area's patrols was recorded with this configurable model (and the area has a second model)."""
    def prepare(export: Path):
        _second_model(export)
        f = export / "ALPHA" / "bundle" / "patrols.json"
        doc, n = json.loads(f.read_text()), 0
        def walk(node):
            nonlocal n
            if isinstance(node, dict):
                if "leg_day_uuid" in node and model:   # a patrol waypoint
                    node["configurable_model_uuid"] = "-".join((model[:8], model[8:12], model[12:16], model[16:20], model[20:]))   # as the export writes it
                    n += 1
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        walk(doc)
        assert n or not model
        f.write_text(json.dumps(doc))
    return prepare


def _routed(smart_parquet, tmp_path, monkeypatch, *, stamp=None, models=(CM,), skip=(), skip_first=(), empty=True):
    load = _plan(smart_parquet, tmp_path, monkeypatch, prepare=_stamp(stamp), configurable_model=None, event_type_set=None,
                 event_category="smart-alpha", history="by_model", skip_categories=list(skip_first), patrols_without_observations=empty,
                 more_models=[{"configurable_model": m, "event_type_set": {CM: "Region 5", OTHER_CM: "Rangers East"}[m], "event_category": "SMART",
                               "skip_categories": list(skip)} for m in models])
    r = load["plan"]["routing"]
    return load, r, {s["model"]: {k: s[k] for k in ("waypoint_model", "category", "base", "left_out")} for s in r["sets"]}


def test_a_category_on_two_loaded_models_goes_to_the_base_data_model(smart_parquet, tmp_path, monkeypatch):
    load, r, by = _routed(smart_parquet, tmp_path, monkeypatch, models=(CM, OTHER_CM))
    # the area's two observations name no model; both configurable models have the animals category
    assert by[None] == {"waypoint_model": 0, "category": 0, "base": 2, "left_out": 0}
    assert by[CM]["category"] == 0 and by[OTHER_CM]["category"] == 0
    assert [s["label"] for s in r["sets"]] == [None, "Alpha mobile model", "Rangers East"]
    assert r["without_route"] == 0 and r["left_out"] == 0 and r["patrols_left_out"] == 0
    assert load["plan"]["patrols"]["total"] == 2 and load["plan"]["patrols"]["events"] == 2
    assert not [f for f in load["findings"] if f["code"] in ("observations_without_route", "observations_of_unloaded_model", "export_without_waypoint_models")]


def test_an_observation_goes_to_the_model_its_waypoint_names_and_else_by_its_category(smart_parquet, tmp_path, monkeypatch):
    # named: the model has the animals category, and not the threats one, which goes to the base data model
    _, r, by = _routed(smart_parquet, tmp_path, monkeypatch, stamp=CM, models=(CM, OTHER_CM))
    assert by[CM] == {"waypoint_model": 1, "category": 0, "base": 0, "left_out": 0} and by[None]["base"] == 1 and by[OTHER_CM]["waypoint_model"] == 0


def test_an_unnamed_observation_goes_to_the_only_loaded_model_with_its_category(smart_parquet, tmp_path, monkeypatch):
    _, r, by = _routed(smart_parquet, tmp_path, monkeypatch, models=(CM,))
    assert by[CM] == {"waypoint_model": 0, "category": 1, "base": 0, "left_out": 0} and by[None]["base"] == 1


def test_a_model_that_is_not_loaded_keeps_its_history_out_and_its_patrols_are_not_created(smart_parquet, tmp_path, monkeypatch):
    load, r, by = _routed(smart_parquet, tmp_path, monkeypatch, stamp=OTHER_CM, models=(CM,))
    assert r["left_out"] == 2 and all(v == {"waypoint_model": 0, "category": 0, "base": 0, "left_out": 0} for v in by.values())
    assert r["left_out_models"] == [{"model": OTHER_CM, "observations": 2, "label": "Rangers East"}]
    # the patrol that held them has nothing left; the patrol that never had an observation is still loaded
    assert r["patrols_left_out"] == 1 and load["plan"]["patrols"]["total"] == 1 and load["plan"]["patrols"]["events"] == 0


def test_a_category_can_be_left_out_and_so_can_the_patrols_with_no_observations(smart_parquet, tmp_path, monkeypatch):
    load, r, by = _routed(smart_parquet, tmp_path, monkeypatch, models=(CM,), skip_first=["threats."], empty=False)
    assert by[None] == {"waypoint_model": 0, "category": 0, "base": 0, "left_out": 1} and by[CM]["category"] == 1
    assert r["left_out"] == 1 and r["patrols_left_out"] == 1
    assert load["plan"]["patrols"]["total"] == 1 and load["plan"]["patrols"]["events"] == 1
    # unticking a category leaves its history out; its event type is still created
    assert any("threats" in e["value"] for e in load["plan"]["event_types"]["create"])


def test_a_load_without_routing_asks_the_library_for_nothing_new(smart_parquet, tmp_path, load_job, monkeypatch):
    """So a service that still has an er-smart-sync from before routing keeps importing as it did."""
    from er_smart_sync import patrol_import

    seen = {}
    class Stop(Exception):
        pass
    def options(**kw):
        seen.update(kw)
        raise Stop
    monkeypatch.setattr(patrol_import, "ImportOptions", options)
    m = _migration(load_job, _export(smart_parquet), FakeER(), tmp_path, dry_run=True)
    with pytest.raises(Stop):
        m.import_patrols(lambda *_: None, None)
    assert "event_type_prefix" in seen and not {"skip_patrols_without_observations", "event_type_sets", "skip_models"} & set(seen)


def test_a_configurable_model_alone_takes_only_its_own_categories(smart_parquet, tmp_path, monkeypatch):
    """Its push with history makes inactive event types for the categories outside it; those are not routes."""
    load = _plan(smart_parquet, tmp_path, monkeypatch, configurable_model=CM, event_type_set="Region 5", event_category="SMART",
                 history="by_model", skip_categories=[], patrols_without_observations=True)
    r = load["plan"]["routing"]
    (only,) = r["sets"]
    assert only["model"] == CM and only["category"] == 1 and r["without_route"] == 1   # the threats category is the base data model's
    assert [f["code"] for f in load["findings"] if f["code"] == "observations_without_route"] == ["observations_without_route"]


@pytest.mark.parametrize("existing, to_model", [("update", 1), ("keep", 0)])
def test_a_plan_routes_by_the_event_types_as_the_load_would_leave_them(smart_parquet, tmp_path, monkeypatch, existing, to_model):
    """The site has the model's event types, turned off there. A load that updates them from SMART turns them
    on again before it imports, so its plan routes to them; a load that leaves them as they are does not."""
    from tests.fake_site import FakeSite

    site = FakeSite()

    def prepare(export_root):
        monkeypatch.syspath_prepend(str(ROOT / "web"))
        lj = importlib.import_module("load_job")
        _migration(lj, export_root / "ALPHA", site, tmp_path, category="SMART", event_type_set="Region 5", existing_event_types="update").push_datamodel()
        assert site.event_types()
        for t in site._types.values():
            t["is_active"] = False

    load = _plan(smart_parquet, tmp_path, monkeypatch, prepare=prepare, er=_SiteWithPatrolSide(site), configurable_model=None, event_type_set=None,
                 event_category="smart-alpha", history="by_model", skip_categories=[], patrols_without_observations=True, existing_event_types=existing,
                 more_models=[{"configurable_model": CM, "event_type_set": "Region 5", "event_category": "SMART", "skip_categories": []}])
    by = {s["model"]: s for s in load["plan"]["routing"]["sets"]}
    assert by[CM]["category"] == to_model and by[None]["base"] == 2 - to_model
    assert all(t["is_active"] is False for t in site._types.values())   # a plan writes nothing
