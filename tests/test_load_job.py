"""The load job: stages in order, the stop rule, continuation, and every
exit path recording an outcome on the load."""
from __future__ import annotations

import importlib
import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
pytest.importorskip("fastapi")

OWNER = {"owner_email": "dev@earthranger.com", "owner_uid": "dev_dev_at_earthranger_com", "shared_with": []}
EXPORT = [{"ca_id": "050500", "dir": "ALPHA", "name": "Albay", "languages": ["en"], "default_language": "en",
           "configurable_models": [{"uuid": "abc", "label": "Mobile"}], "patrols": 3, "timezone": "Asia/Manila"}]
TEAM = {"code": "team", "title": "Create the patrol team Alpha", "steps": ["Admin > Teams."]}
ICONS = {"code": "patrol_type_icons", "title": "Pick icons", "steps": ["Admin > Patrol types."]}
PATROLS = [{"uuid": "u1", "id": "P-1", "start_date": "2019-03-04"}, {"uuid": "u2", "id": "P-2", "start_date": "2019-03-05"},
           {"uuid": "u3", "id": "P-3", "start_date": "2019-03-06"}]


class FakeMigration:
    def __init__(self, *, checklist=(), preflight=None, failed=None, per_patrol_seconds=0, clock=None, raise_in=None, counts=None):
        self.import_counts = counts if counts is not None else {"events_created": 9, "events_existing": 2, "events_reported_by": 10, "events_reported_by_backfilled": 2}
        self.dry_calls = []
        self.checklist = list(checklist)
        self.preflight_report = preflight or {"blocking": [], "warnings": []}
        self.failed = failed or {}
        self.calls = []
        self.per_patrol_seconds = per_patrol_seconds
        self.clock = clock
        self.raise_in = raise_in
        self.done = set()
        self.phase_skipped = {}   # phase -> the count reported with its last patrol
        self.points = 0   # track points per patrol, as a library that reports them does in the tracks phase
        self.built_with = None    # the keyword arguments the job's factory passed, when built through build()

    def build(self, **kw):
        """What a migration factory does with this fake: remember what it was built with."""
        self.built_with = kw
        return self

    def _call(self, name):
        self.calls.append(name)
        if self.raise_in == name:
            raise RuntimeError(f"boom in {name}")

    def _needs_bundle(self, name):
        """As the real one: what a model-only load (built with no bundle) never calls fails loudly."""
        if self.built_with is not None and self.built_with.get("bundle_dir") is None:
            raise RuntimeError(f"a model-only load has no patrols: {name} was called")

    def resolve_set(self):
        return {"name": None, "prefix": "smart-ca-import", "old": False}

    def push_datamodel(self):
        self._call("push_datamodel"); return {"event_types_created": 2, "event_types_unchanged": 0, "event_category": "smart_x"}

    def patrol_datamodel(self, out_dir):
        self._needs_bundle("patrol_datamodel")
        self._call("patrol_datamodel")
        (Path(out_dir) / "checklist.md").write_text("# checklist")
        return self.checklist, {"schema_written": True, "subjects_grouped": 1}, [{"kind": "patrol_type", "action": "created", "value": "patrol_foot"}]

    def rangers(self):
        self._needs_bundle("rangers")
        return [{"name": "Ana Cruz", "smart_employee_id": "E1", "smart_member_id": "m1", "active": True, "patrols": 3, "patrols_total": 3, "deleted": False, "subject_id": "s1"},
                {"name": "Ben Reyes", "smart_employee_id": "E2", "smart_member_id": "m2", "active": False, "patrols": 1, "patrols_total": 4, "deleted": False, "subject_id": None}]

    def preflight(self):
        self._needs_bundle("preflight")
        self._call("preflight"); return self.preflight_report

    def patrols(self):
        self._needs_bundle("patrols")
        return PATROLS

    def counts(self):
        self._needs_bundle("counts")
        return {"observations": 9, "track_points": 300}

    def ledger_done(self):
        self._needs_bundle("ledger_done")
        return set(self.done)

    # independent incidents: none, unless a test gives it some (self.incident_rows)
    incident_rows: list = []
    incident_failed: dict = {}

    def incidents(self):
        self._needs_bundle("incidents")
        return list(self.incident_rows)

    def incidents_done(self):
        self._needs_bundle("incidents_done")
        return set()

    def ca_uuid(self):
        self._needs_bundle("ca_uuid")
        return "c4f7afbf-e5a1-46f3-ac36-f65d52117fc8"

    def import_patrols(self, progress, stop):
        """Both phases, as er-smart-sync reports them: a done == 0 call at each
        phase start, then one per patrol; the clock advances per patrol."""
        self._needs_bundle("import_patrols")
        self._call("import_patrols")
        imported = []
        for phase in ("events", "tracks"):
            pts = {"points_total": self.points * len(PATROLS)} if self.points and phase == "tracks" else {}
            progress({"phase": phase, "total": len(PATROLS), "done": 0, "failed": 0, "already_imported": 0, "phase_skipped": 0,
                      **pts, **({"points_done": 0} if pts else {})})
            for i, p in enumerate(PATROLS):
                if stop.is_set():
                    return {"imported": imported, "failed": dict(self.failed), "stopped_early": True, "counts": dict(self.import_counts)}
                if self.clock is not None:
                    self.clock.advance(self.per_patrol_seconds)
                if phase == "tracks" and p["uuid"] not in self.failed:
                    imported.append(p["uuid"]); self.done.add(p["uuid"])
                progress({"phase": phase, "total": len(PATROLS), "done": i + 1,
                          "failed": sum(1 for u in self.failed if u in [q["uuid"] for q in PATROLS[:i + 1]]), "already_imported": 0,
                          "phase_skipped": self.phase_skipped.get(phase, 0) if i + 1 >= len(PATROLS) else 0,
                          **pts, **({"points_done": self.points * (i + 1)} if pts else {})})
        return {"imported": imported, "failed": dict(self.failed), "stopped_early": False, "counts": dict(self.import_counts)}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKEND", "local")
    monkeypatch.setenv("LOCAL_DIR", str(tmp_path / "data"))
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    for m in ("store", "load_job", "findings", "er_site"):
        sys.modules.pop(m, None)
    store = importlib.import_module("store").get_store()
    load_job = importlib.import_module("load_job")
    ds = store.create({"name": "x", "source_name": "b.zip", "status": "ready", "export": EXPORT,
                       "created_at": "2026-10-21T00:00:00+00:00", "updated_at": "2026-10-21T00:00:00+00:00", **OWNER})
    b = store._p(ds) / "export" / "ALPHA" / "bundle"
    b.mkdir(parents=True)
    (b / "manifest.json").write_text(json.dumps({"counts": {"observations": 9, "track_points": 300}}))
    site = store.create_site({"name": "s", "url": "x.pamdas.org", "created_at": "2026-10-21T00:00:00+00:00", **OWNER}, "tok")
    return store, load_job, ds, site, tmp_path


def _load(store, ds, site, status, **extra):
    return store.create_load({"dataset_id": ds, "ca_id": "ALPHA", "site_id": site, "status": status, "stage": None,
                              "options": {"language": "en", "configurable_model": None, "roster_group": "Rangers"},
                              "created_at": "2026-10-21T00:00:00+00:00", "updated_at": "2026-10-21T00:00:00+00:00",
                              "continuations": 0, "findings": [], **OWNER, **extra})


def _run(env, mode, migration, status, clock=None, env_vars=None, check_token=lambda host, token: "ops", **load_extra):
    store, load_job, ds, site, tmp = env
    id = _load(store, ds, site, status, **load_extra)
    seen = {}
    factory = lambda **kw: seen.update(kw) or (migration.build(**kw) if isinstance(migration, FakeMigration) else migration)
    runner = load_job.Runner(store, id, mode, work=tmp / "work", migration_factory=factory, check_token=check_token,
                             clock=clock or Clock(), env={"LOAD_SOFT_DEADLINE_SECONDS": "100", "LOAD_MAX_CONTINUATIONS": "2", **(env_vars or {})})
    rc = runner.run()
    return rc, store.get_load(id), seen


def test_plan_mode_writes_the_plan_and_imports_nothing(env):
    m = FakeMigration(checklist=[ICONS])
    rc, load, seen = _run(env, "plan", m, "planning")
    assert rc == 0 and load["status"] == "planned" and load["stage"] == "import"
    assert m.calls == ["push_datamodel", "patrol_datamodel", "preflight"]
    assert seen["dry_run"] is True and seen["host"] == "x.pamdas.org" and seen["token"] == "tok"
    assert seen["ca_identifier"] == "smart-050500" and seen["options"]["roster_group"] == "Rangers"
    assert load["plan"]["patrols"] == {"total": 3, "first": "2019-03-04", "last": "2019-03-06", "already_done": 0,
                                       "events": 9, "track_points": 300}
    assert [f["code"] for f in load["findings"]] == ["patrol_type_icons"]
    store = env[0]
    assert store.get_load_file(load["dataset_id"], load["id"], "plan.json") is not None
    assert store.get_load_file(load["dataset_id"], load["id"], "checklist.json") is not None


def test_plan_mode_with_blocking_findings_is_still_planned(env):
    rc, load, _ = _run(env, "plan", FakeMigration(checklist=[TEAM]), "planning")
    assert load["status"] == "planned" and load["findings"][0]["severity"] == "blocking"


def test_run_stops_after_patrol_datamodel_on_a_blocking_item(env):
    m = FakeMigration(checklist=[TEAM])
    rc, load, _ = _run(env, "run", m, "queued")
    assert rc == 0 and load["status"] == "needs_attention" and load["stage"] == "patrol_datamodel"
    assert m.calls == ["push_datamodel", "patrol_datamodel"]
    assert load["findings"][0]["code"] == "team"


def test_run_stops_after_preflight_on_a_blocking_finding(env):
    pre = {"blocking": [{"code": "team_missing", "level": "blocking", "message": "m", "fix": "f", "count": 1,
                         "examples": [], "affected_patrols": ["u1"]}], "warnings": []}
    m = FakeMigration(checklist=[ICONS], preflight=pre)
    rc, load, _ = _run(env, "run", m, "queued")
    assert load["status"] == "needs_attention" and load["stage"] == "preflight"
    assert "import_patrols" not in m.calls
    assert [f["code"] for f in load["findings"]] == ["patrol_type_icons", "team_missing"]


def test_run_imports_when_only_warnings_remain(env):
    m = FakeMigration(checklist=[ICONS])
    rc, load, _ = _run(env, "run", m, "queued")
    assert load["status"] == "done" and load["stage"] == "import"
    assert m.calls[-1] == "import_patrols"
    assert load["progress"] == {"patrols_total": 3, "done": 3, "failed": 0, "skipped": 0, "events": 9, "track_points": 300}
    assert "patrol_type_icons" in [f["code"] for f in load["findings"]]
    store = env[0]
    assert store.get_load_file(load["dataset_id"], load["id"], "log.txt") is not None
    assert load["log_tail"]


def test_failed_patrols_need_attention(env):
    m = FakeMigration(failed={"u2": "500 on the track"})
    rc, load, _ = _run(env, "run", m, "queued")
    assert load["status"] == "needs_attention"
    f = [f for f in load["findings"] if f["code"] == "patrols_failed"][0]
    assert f["affected"]["patrols"] == ["u2"] and "P-2: 500 on the track" in f["detail"]
    assert load["progress"]["failed"] == 1


def test_the_soft_deadline_stops_and_continues(env, monkeypatch):
    store = env[0]
    starts = []
    monkeypatch.setattr(store, "start_load", lambda id, mode: starts.append((id, mode)) or "exec-2")
    clock = Clock()
    m = FakeMigration(per_patrol_seconds=60, clock=clock)
    rc, load, _ = _run(env, "run", m, "queued", clock=clock)
    assert load["status"] == "continuing" and load["continuations"] == 1
    assert starts == [(load["id"], "run")]
    assert load["progress"]["done"] < 3
    # a continuing load is still live: it keeps the phase it stopped in, so the bar does not drop to the finished count
    assert load["progress"]["phase"] == "events" and load["progress"]["done"] >= 1


def test_too_many_continuations_fail(env, monkeypatch):
    store, load_job, ds, site, tmp = env
    monkeypatch.setattr(store, "start_load", lambda id, mode: "exec-3")
    clock = Clock()
    id = _load(store, ds, site, "queued", continuations=2)
    m = FakeMigration(per_patrol_seconds=60, clock=clock)
    runner = load_job.Runner(store, id, "run", work=tmp / "work", migration_factory=lambda **kw: m,
                             check_token=lambda h, t: "ops", clock=clock,
                             env={"LOAD_SOFT_DEADLINE_SECONDS": "100", "LOAD_MAX_CONTINUATIONS": "2"})
    assert runner.run() == 0
    load = store.get_load(id)
    assert load["status"] == "failed" and "not finishing" in load["error"]


def test_an_exception_in_a_stage_records_failed(env):
    rc, load, _ = _run(env, "run", FakeMigration(raise_in="preflight"), "queued")
    assert load["status"] == "failed" and "boom in preflight" in load["error"] and load["stage"] == "preflight"


def test_a_rejected_token_needs_attention(env):
    import er_site

    def rejected(host, token):
        raise er_site.TokenRejected("401 Unauthorized")

    m = FakeMigration()
    rc, load, _ = _run(env, "run", m, "queued", check_token=rejected)
    assert load["status"] == "needs_attention" and load["findings"][0]["code"] == "site_token_rejected"
    assert m.calls == []


def test_a_missing_site_fails(env):
    store, load_job, ds, site, tmp = env
    id = _load(store, ds, site, "queued")
    store.delete_site(site)
    runner = load_job.Runner(store, id, "run", work=tmp / "work", migration_factory=lambda **kw: FakeMigration(),
                             check_token=lambda h, t: "ops", clock=Clock(), env={})
    assert runner.run() == 0
    assert store.get_load(id)["status"] == "failed" and "site" in store.get_load(id)["error"].lower()


def test_a_missing_load_exits_2(env):
    store, load_job, ds, site, tmp = env
    assert load_job.Runner(store, "nope", "run", work=tmp / "work", migration_factory=lambda **kw: FakeMigration(),
                           check_token=lambda h, t: "ops", clock=Clock(), env={}).run() == 2


def test_a_claimed_slot_is_marked_running_with_a_start_time(env):
    store, load_job, ds, site, tmp = env
    id = _load(store, ds, site, "queued")
    m = FakeMigration()
    seen_running = {}
    real_update = store.update_load

    def spy(load_id, **fields):
        if fields.get("status") == "running":
            seen_running.update(fields)
        real_update(load_id, **fields)

    store.update_load = spy
    load_job.Runner(store, id, "run", work=tmp / "work", migration_factory=lambda **kw: m,
                    check_token=lambda h, t: "ops", clock=Clock(), env={}).run()
    assert seen_running.get("started_at")


def test_a_raising_store_update_in_progress_does_not_abort_the_import(env, monkeypatch):
    store = env[0]
    real_update = store.update_load
    raised = []

    def flaky(load_id, **fields):
        if fields.get("progress") and not raised:
            raised.append(1)
            raise RuntimeError("firestore hiccup")
        real_update(load_id, **fields)

    monkeypatch.setattr(store, "update_load", flaky)
    m = FakeMigration()
    rc, load, _ = _run(env, "run", m, "queued")
    assert raised and rc == 0 and load["status"] == "done"
    assert load["progress"]["done"] == 3
    assert "progress update failed: RuntimeError: firestore hiccup" in load["log_tail"]


def test_library_log_output_reaches_the_log(env):
    import logging

    class Logging(FakeMigration):
        def preflight(self):
            logging.getLogger("er_smart_sync.preflight").info("checked 3 patrols")
            return super().preflight()

    rc, load, _ = _run(env, "run", Logging(), "queued")
    assert "checked 3 patrols" in load["log_tail"]
    store = env[0]
    chunks, _, _ = store.get_load_file(load["dataset_id"], load["id"], "log.txt")
    assert "checked 3 patrols" in b"".join(chunks).decode()
    assert not any(type(h).__name__ == "_RunLogHandler" for h in logging.getLogger().handlers)


def _stored_log(store, load):
    chunks, _, _ = store.get_load_file(load["dataset_id"], load["id"], "log.txt")
    return b"".join(chunks).decode()


def test_the_outcome_line_reaches_the_tail_and_the_log(env):
    rc, load, _ = _run(env, "run", FakeMigration(), "queued")
    line = f"load {load['id']}: done"
    assert line in load["log_tail"] and line in _stored_log(env[0], load)


def test_the_token_never_reaches_the_log(env):
    store, load_job, ds, _, tmp = env
    site = store.create_site({"name": "s2", "url": "y.pamdas.org", "created_at": "2026-10-21T00:00:00+00:00", **OWNER},
                             "SECRET-TOKEN-xyz")
    id = _load(store, ds, site, "queued")
    seen = {}
    m = FakeMigration(failed={"u2": "500 on the track"})
    load_job.Runner(store, id, "run", work=tmp / "work", migration_factory=lambda **kw: seen.update(kw) or m,
                    check_token=lambda h, t: "ops", clock=Clock(), env={}).run()
    load = store.get_load(id)
    assert seen["token"] == "SECRET-TOKEN-xyz"
    assert "SECRET-TOKEN-xyz" not in load["log_tail"] and "SECRET-TOKEN-xyz" not in _stored_log(store, load)
    assert "SECRET-TOKEN-xyz" not in json.dumps(load)


def test_a_store_error_on_the_outcome_keeps_the_failed_patrol_findings(env, monkeypatch):
    store = env[0]
    real_update = store.update_load
    n = {"progress": 0}

    def flaky(load_id, **fields):
        if fields.get("progress"):
            n["progress"] += 1
            if n["progress"] == 9:  # the outcome write, after a start and three patrols in each of the two phases
                raise RuntimeError("store down")
        real_update(load_id, **fields)

    monkeypatch.setattr(store, "update_load", flaky)
    rc, load, _ = _run(env, "run", FakeMigration(checklist=[ICONS], failed={"u2": "500 on the track"}), "queued")
    assert load["status"] == "needs_attention" and "could not be recorded" in load["error"]
    assert [f["code"] for f in load["findings"]] == ["patrol_type_icons", "patrols_failed"]
    assert load["progress"] is None


UNPUSHED = {"blocking": [{"code": "patrol_types", "level": "blocking", "message": "1 patrol type(s) the legs need are missing",
                          "fix": "f", "count": 1, "examples": [], "affected_patrols": ["u1"]},
                         {"code": "teams", "level": "blocking", "message": "1 patrol team(s) are missing or inactive",
                          "fix": "f", "count": 1, "examples": [], "affected_patrols": ["u1"]}], "warnings": []}


def test_a_plan_marks_what_the_run_will_create(env):
    rc, load, _ = _run(env, "plan", FakeMigration(preflight=UNPUSHED), "planning")
    by_code = {f["code"]: f for f in load["findings"]}
    assert load["status"] == "planned"
    assert by_code["patrol_types"]["severity"] == "info"
    assert by_code["patrol_types"]["title"].startswith("Will be created by this load: ")
    assert by_code["teams"]["severity"] == "blocking"


def test_a_run_keeps_preflight_findings_blocking(env):
    rc, load, _ = _run(env, "run", FakeMigration(preflight=UNPUSHED), "queued")
    assert load["status"] == "needs_attention" and load["stage"] == "preflight"
    assert {f["code"]: f["severity"] for f in load["findings"]} == {"patrol_types": "blocking", "teams": "blocking"}


def test_the_event_category_option_reaches_the_migration(env):
    options = {"language": "en", "configurable_model": None, "roster_group": None, "event_category": "lawin050500"}
    rc, load, seen = _run(env, "plan", FakeMigration(), "planning", options=options)
    assert seen["ca_identifier"] == "lawin050500"


def test_a_load_without_the_event_category_option_uses_the_default(env):
    options = {"language": "en", "configurable_model": None, "roster_group": None}   # made before the option existed
    rc, load, seen = _run(env, "plan", FakeMigration(), "planning", options=options)
    assert seen["ca_identifier"] == "smart-050500"


def test_the_log_tail_is_capped(env):
    import logging

    class Loud(FakeMigration):
        def preflight(self):
            for i in range(100):
                logging.getLogger("er_smart_sync.preflight").info("payload %d %s", i, "y" * 5000)
            return super().preflight()

    rc, load, _ = _run(env, "run", Loud(), "queued")
    lines = load["log_tail"].split("\n")
    assert len(lines) == 60 and all(len(line) <= 500 for line in lines)
    assert "y" * 5000 in _stored_log(env[0], load)   # log.txt keeps every line whole


def test_an_outcome_too_big_to_record_still_records_the_status(env, monkeypatch):
    store = env[0]
    real_update = store.update_load
    refused = []

    def limited(load_id, **fields):
        if fields.get("status") == "needs_attention" and fields.get("findings") and not refused:
            refused.append(fields)
            raise RuntimeError("400 Document exceeds the maximum size")
        real_update(load_id, **fields)

    monkeypatch.setattr(store, "update_load", limited)
    rc, load, _ = _run(env, "run", FakeMigration(failed={"u2": "500 on the track"}), "queued")
    assert refused and rc == 0
    assert load["status"] == "needs_attention" and load["stage"] == "import"
    assert [f["code"] for f in load["findings"]] == ["patrols_failed"]   # what the operator acts on survives
    assert load["log_tail"] is None and load["progress"] is None and "see log.txt" in load["error"]
    log = _stored_log(store, load)
    assert "recording the outcome failed: RuntimeError: 400 Document exceeds the maximum size" in log
    assert "needs_attention recorded without the tail, plan and progress" in log


def test_a_failed_run_keeps_its_error_when_the_outcome_is_too_big(env, monkeypatch):
    store = env[0]
    real_update = store.update_load

    def limited(load_id, **fields):
        if fields.get("status") == "failed" and fields.get("log_tail"):
            raise RuntimeError("too big")
        real_update(load_id, **fields)

    monkeypatch.setattr(store, "update_load", limited)
    rc, load, _ = _run(env, "run", FakeMigration(raise_in="preflight"), "queued")
    assert rc == 0 and load["status"] == "failed" and "boom in preflight" in load["error"]


def test_a_deleted_load_stops_the_import(env):
    store, load_job, ds, site, tmp = env
    id = _load(store, ds, site, "queued")
    clock = Clock()

    class Deleting(FakeMigration):
        def import_patrols(self, progress, stop):
            def wrapped(p):
                if p["phase"] == "tracks" and p["done"] == 2:
                    store.delete_load(id)
                progress(p)
            return super().import_patrols(wrapped, stop)

    m = Deleting(per_patrol_seconds=31, clock=clock)   # each patrol crosses the 30 s push cycle
    runner = load_job.Runner(store, id, "run", work=tmp / "work", migration_factory=lambda **kw: m,
                             check_token=lambda h, t: "ops", clock=clock, env={"LOAD_SOFT_DEADLINE_SECONDS": "1000"})
    assert runner.run() == 0
    assert m.done == {"u1", "u2"}             # stopped before the third patrol
    assert store.get_load(id) is None and store.get_load_file(ds, id, "log.txt") is None
    assert "load deleted; stopping" in runner.log_lines
    assert not any(line.startswith("error:") for line in runner.log_lines)


def _updates(env, monkeypatch):
    """Every update_load call the job makes, in order."""
    store = env[0]
    import copy
    calls, real = [], store.update_load
    monkeypatch.setattr(store, "update_load", lambda id, **f: calls.append(copy.deepcopy(f)) or real(id, **f))
    return calls


def test_stages_record_status_times_and_metrics(env):
    m = FakeMigration(checklist=[ICONS])
    rc, load, _ = _run(env, "run", m, "queued")
    assert load["status"] == "done"
    st = load["stages"]
    assert list(st) == ["datamodel", "patrol_datamodel", "preflight", "import"]
    assert all(r["status"] == "done" and r["started_at"] <= r["finished_at"] for r in st.values())
    assert st["datamodel"]["metrics"] == {"event_types_created": 2, "event_types_unchanged": 0, "event_category": "smart_x"}
    assert st["patrol_datamodel"]["metrics"] == {"schema_written": True, "subjects_grouped": 1}
    assert st["preflight"]["metrics"] == {"blocking": 0, "warnings": 0, "patrols": 3}
    assert st["import"]["metrics"] == {"imported": 3, "failed": 0, "skipped": 0, "events_written": 9,
                                       "events_reported_by": 10, "events_reported_by_backfilled": 2}


def test_the_rangers_are_recorded_after_patrol_setup_even_when_the_run_stops(env):
    rc, load, _ = _run(env, "run", FakeMigration(checklist=[TEAM]), "queued")
    assert load["status"] == "needs_attention"
    assert [r["name"] for r in load["rangers"]] == ["Ana Cruz", "Ben Reyes"] and load["rangers"][0]["patrols"] == 3
    assert load["rangers_total"] == 2
    store = env[0]
    assert store.get_load_file(load["dataset_id"], load["id"], "rangers.json") is not None


def test_the_rangers_list_outlives_an_execution_that_stops_before_patrol_setup(env):
    old = [{"name": "Ana Cruz", "patrols": 3}]

    def reject(host, token):
        raise sys.modules["er_site"].TokenRejected("401")
    rc, load, _ = _run(env, "run", FakeMigration(), "queued", check_token=reject, rangers=old, rangers_total=1)
    assert load["status"] == "needs_attention" and load["rangers"] == old   # per site and bundle, not per execution


def test_a_broken_rangers_list_does_not_fail_the_load(env):
    m = FakeMigration()
    m.rangers = lambda: (_ for _ in ()).throw(KeyError("members"))
    rc, load, _ = _run(env, "run", m, "queued")
    assert load["status"] == "done" and not load.get("rangers")
    assert "the rangers list could not be made" in _stored_log(env[0], load)


def test_a_plan_records_its_stages_too(env):
    rc, load, _ = _run(env, "plan", FakeMigration(), "planning")
    assert load["status"] == "planned" and [r["status"] for r in load["stages"].values()] == ["done"] * 4
    assert load["mode"] == "plan"
    assert load["stages"]["import"]["metrics"] == {"planned": 3, "already_done": 0}


def test_a_stop_marks_its_stage_stopped_and_leaves_the_rest_out(env):
    rc, load, _ = _run(env, "run", FakeMigration(checklist=[TEAM]), "queued")
    assert load["status"] == "needs_attention"
    assert [(s, r["status"]) for s, r in load["stages"].items()] == [("datamodel", "done"), ("patrol_datamodel", "stopped")]
    assert load["stages"]["patrol_datamodel"]["finished_at"]


def test_an_exception_marks_its_stage_failed(env):
    rc, load, _ = _run(env, "run", FakeMigration(raise_in="preflight"), "queued")
    assert load["status"] == "failed" and load["stages"]["preflight"]["status"] == "failed"


def test_a_rejected_token_stops_the_first_stage(env):
    def reject(host, token):
        raise sys.modules["er_site"].TokenRejected("401")
    rc, load, _ = _run(env, "run", FakeMigration(), "queued", check_token=reject)
    assert load["stages"] == {"datamodel": {**load["stages"]["datamodel"], "status": "stopped"}}


def test_a_new_execution_starts_its_stages_afresh(env, monkeypatch):
    calls = _updates(env, monkeypatch)
    old = {"datamodel": {"status": "done", "started_at": "x", "finished_at": "y", "metrics": {}}}
    rc, load, _ = _run(env, "plan", FakeMigration(), "planning", stages=old, stage="import", progress={"done": 120, "patrols_total": 500})
    assert load["stages"]["datamodel"]["started_at"] != "x"
    first = next(c for c in calls if c.get("status") == "running")
    assert first["stages"] == {} and first["stage"] is None and first["progress"] is None
    assert load["progress"] is None   # a plan imports nothing: the old run's counts do not show under it


def test_the_log_tail_is_recorded_as_the_job_goes(env, monkeypatch):
    calls = _updates(env, monkeypatch)
    clock = Clock()
    _run(env, "run", FakeMigration(per_patrol_seconds=31, clock=clock), "queued", clock=clock)
    staged = [c for c in calls if c.get("stage")]
    assert staged and all(c.get("log_tail") for c in staged)
    progress = [c for c in calls if "progress" in c]
    assert any(c.get("log_tail") for c in progress)          # with the periodic (30 s) write
    assert not all(c.get("log_tail") for c in progress)      # not with every patrol


def test_failed_patrols_leave_the_import_row_done(env):
    rc, load, _ = _run(env, "run", FakeMigration(failed={"u2": "boom"}), "queued")
    assert load["status"] == "needs_attention"
    assert load["stages"]["import"]["status"] == "done"
    assert {k: load["stages"]["import"]["metrics"][k] for k in ("imported", "failed", "skipped")} == {"imported": 2, "failed": 1, "skipped": 0}


def test_the_import_row_says_what_this_execution_did(env):
    """A fill-only pass (events from an earlier load given a reporter) shows its work with no event written."""
    fill = FakeMigration(counts={"events_reported_by_backfilled": 7})
    rc, load, _ = _run(env, "run", fill, "queued")
    m = load["stages"]["import"]["metrics"]
    assert m["events_written"] == 0 and m["events_reported_by"] == 0 and m["events_reported_by_backfilled"] == 7


def test_a_continuation_leaves_the_import_row_running(env, monkeypatch):
    store = env[0]
    monkeypatch.setattr(store, "start_load", lambda id, mode: "exec-2")
    clock = Clock()
    rc, load, _ = _run(env, "run", FakeMigration(per_patrol_seconds=60, clock=clock), "queued", clock=clock)
    assert load["status"] == "continuing" and load["stages"]["import"]["status"] == "running"


def test_live_progress_names_the_phase(env, monkeypatch):
    calls = _updates(env, monkeypatch)
    _run(env, "run", FakeMigration(), "queued")
    live = [c["progress"] for c in calls if c.get("progress") and c["progress"].get("phase")]
    assert [p["phase"] for p in live][0] == "events" and live[-1]["phase"] == "tracks"
    starts = {p["phase"]: p["phase_started_at"] for p in live}
    assert starts["events"] <= starts["tracks"]
    assert all(p["patrols_total"] == 3 for p in live)


def test_a_phase_change_is_written_at_once(env, monkeypatch):
    calls = _updates(env, monkeypatch)
    _run(env, "run", FakeMigration(), "queued")   # the clock never moves: no periodic write is due
    live = [c["progress"] for c in calls if c.get("progress") and c["progress"].get("phase")]
    first_tracks = next(p for p in live if p["phase"] == "tracks")
    assert first_tracks["done"] == 0


def test_the_final_progress_carries_no_phase(env):
    rc, load, _ = _run(env, "run", FakeMigration(), "queued")
    assert "phase" not in load["progress"] and "phase_started_at" not in load["progress"]


def test_the_network_timeout_is_set(env, monkeypatch):
    load_job = env[1]
    seen = []
    monkeypatch.setattr(load_job, "bound_http_timeouts", seen.append)
    _run(env, "run", FakeMigration(), "queued")
    _run(env, "run", FakeMigration(), "queued", env_vars={"LOAD_NETWORK_TIMEOUT_SECONDS": "42"})
    assert seen == [600.0, 42.0]


@pytest.fixture
def stalled_server():
    """A server that accepts connections and never answers."""
    import socket
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    held = []

    def accept():
        try:
            while True:
                held.append(srv.accept())
        except OSError:   # closed at teardown
            pass

    threading.Thread(target=accept, daemon=True).start()
    yield f"http://127.0.0.1:{srv.getsockname()[1]}"
    for conn, _ in held:
        conn.close()
    srv.close()


@pytest.mark.parametrize("how", ["session", "module"])   # erclient posts JSON on a session and files with requests.post
def test_a_stalled_response_times_out(env, monkeypatch, stalled_server, how):
    import socket
    import time
    import requests
    load_job = env[1]
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", requests.adapters.HTTPAdapter.send)   # restored after the test
    monkeypatch.setattr(socket, "getdefaulttimeout", socket.getdefaulttimeout)
    old = socket.getdefaulttimeout()
    try:
        load_job.bound_http_timeouts(0.5)
        post = requests.Session().post if how == "session" else requests.post
        t0 = time.monotonic()
        with pytest.raises(requests.exceptions.Timeout):
            post(stalled_server + "/api/v1.0/activity/events", data="[]")
        assert time.monotonic() - t0 < 5
    finally:
        socket.setdefaulttimeout(old)


def test_a_caller_s_own_timeout_is_kept(env, monkeypatch):
    import requests
    load_job = env[1]
    seen = []
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", lambda self, request, **kw: seen.append(kw.get("timeout")))
    import socket
    old = socket.getdefaulttimeout()
    try:
        load_job.bound_http_timeouts(30)
        adapter = requests.adapters.HTTPAdapter()
        adapter.send(None, timeout=None)
        adapter.send(None, timeout=7)
        adapter.send(None)
        load_job.bound_http_timeouts(30)   # a second call does not stack another wrapper
        adapter.send(None, timeout=None)
    finally:
        socket.setdefaulttimeout(old)
    assert seen == [30, 7, 30, 30]


def test_load_workers_reach_the_migration(env):
    _, _, seen = _run(env, "run", FakeMigration(), "queued")
    assert seen["workers"] == 1
    _, _, seen = _run(env, "run", FakeMigration(), "queued", env_vars={"LOAD_WORKERS": "3"})
    assert seen["workers"] == 3


def test_live_progress_carries_the_track_points_of_the_tracks_phase(env, monkeypatch):
    calls = _updates(env, monkeypatch)
    m = FakeMigration()
    m.points = 100
    _run(env, "run", m, "queued")
    live = [c["progress"] for c in calls if c.get("progress") and c["progress"].get("phase")]
    tracks = [p for p in live if p["phase"] == "tracks"]
    assert tracks[0]["points_total"] == 100 * len(PATROLS) and tracks[0]["points_done"] == 0
    assert tracks[-1]["points_done"] == 100 * len(PATROLS)
    assert all("points_total" not in p for p in live if p["phase"] == "events")


def test_live_progress_has_no_track_points_from_a_library_that_reports_none(env, monkeypatch):
    calls = _updates(env, monkeypatch)
    _run(env, "run", FakeMigration(), "queued")
    assert all("points_total" not in c["progress"] and "points_done" not in c["progress"] for c in calls if c.get("progress"))


def test_live_progress_carries_the_phase_skipped_count(env, monkeypatch):
    calls = _updates(env, monkeypatch)
    m = FakeMigration()
    m.phase_skipped = {"events": 2}
    _run(env, "run", m, "queued")
    live = [c["progress"] for c in calls if c.get("progress") and c["progress"].get("phase") == "events"]
    assert live[-1]["phase_skipped"] == 2


DM_ONLY = {"language": "en", "configurable_model": None, "roster_group": "Rangers", "scope": "datamodel"}


def test_a_data_model_load_stops_after_patrol_setup(env):
    m = FakeMigration()
    rc, load, _ = _run(env, "run", m, "queued", options=DM_ONLY)
    assert rc == 0 and load["status"] == "done" and load["stage"] == "patrol_datamodel"
    assert m.calls == ["push_datamodel", "patrol_datamodel"]
    assert set(load["stages"]) == {"datamodel", "patrol_datamodel"}
    assert all(r["status"] == "done" for r in load["stages"].values())
    assert load["progress"] is None


def test_a_data_model_plan_has_no_patrols(env):
    m = FakeMigration(checklist=[ICONS])
    rc, load, _ = _run(env, "plan", m, "planning", options=DM_ONLY)
    assert load["status"] == "planned" and load["stage"] == "patrol_datamodel"
    assert m.calls == ["push_datamodel", "patrol_datamodel"]
    assert "patrols" not in load["plan"] and "event_types" in load["plan"]
    assert [f["code"] for f in load["findings"]] == ["patrol_type_icons"]


def test_a_data_model_load_still_stops_on_what_the_site_needs(env):
    m = FakeMigration(checklist=[TEAM])
    rc, load, _ = _run(env, "run", m, "queued", options=DM_ONLY)
    assert load["status"] == "needs_attention" and load["stage"] == "patrol_datamodel"


def test_a_windowed_load_counts_only_its_patrols(env):
    class Windowed(FakeMigration):
        def patrols(self):
            return PATROLS[1:]   # the migration applies the window
    rc, load, _ = _run(env, "plan", Windowed(), "planning")
    assert load["plan"]["patrols"]["total"] == 2 and load["plan"]["patrols"]["first"] == "2019-03-05"


# ---- independent incidents: imported after the patrols' events, their files fetched from the site
INCIDENTS = [{"uuid": f"1c1de47e-0000-4000-8000-00000000000{i}", "id": f"INC-{i}"} for i in range(1, 4)]
CA = "c4f7afbfe5a146f3ac36f65d52117fc8"


class WithIncidents(FakeMigration):
    incident_rows = INCIDENTS

    def __init__(self, incidents_failed=None, patrols=True, **kw):
        super().__init__(**kw)
        self.incidents_failed, self.with_patrols, self.seen = incidents_failed or {}, patrols, []

    def patrols(self):
        return PATROLS if self.with_patrols else []

    def counts(self):
        return {"observations": 9 if self.with_patrols else 0, "track_points": 300, "incidents": 3, "incident_observations": 4}

    def import_patrols(self, progress, stop):
        out = super().import_patrols(progress, stop) if self.with_patrols else {"imported": [], "failed": {}, "stopped_early": False, "counts": dict(self.import_counts)}
        progress({"phase": "incidents", "total": 3, "done": 0, "failed": 0, "already_imported": 0, "phase_skipped": 0})
        progress({"phase": "incidents", "total": 3, "done": 3, "failed": len(self.incidents_failed), "already_imported": 0, "phase_skipped": 0})
        out["counts"].update(attachments_posted=5, attachments_missing=1)
        return {**out, "incidents_imported": [w["uuid"] for w in INCIDENTS if w["uuid"] not in self.incidents_failed],
                "incidents_failed": dict(self.incidents_failed)}


def test_incidents_are_counted_in_the_progress_and_the_import_row(env):
    rc, load, _ = _run(env, "run", WithIncidents(), "queued")
    p = load["progress"]
    assert load["status"] == "done" and (p["incidents_total"], p["incidents_done"], p["incidents_failed"]) == (3, 3, 0)
    assert p["patrols_total"] == len(PATROLS) and p["done"] == len(PATROLS), "the patrols' own count is as it was"
    assert p["events"] == 13, "the incidents' observations are events too"
    m = load["stages"]["import"]["metrics"]
    assert (m["incidents_imported"], m["incidents_failed"], m["attachments_posted"], m["attachments_missing"]) == (3, 0, 5, 1)


def test_a_load_with_no_incidents_says_nothing_of_them(env):
    rc, load, _ = _run(env, "run", FakeMigration(), "queued")
    assert "incidents_total" not in load["progress"] and "incidents_imported" not in load["stages"]["import"]["metrics"]


def test_an_area_of_incidents_alone_is_loaded(env):
    rc, load, _ = _run(env, "run", WithIncidents(patrols=False), "queued")
    p = load["progress"]
    assert load["status"] == "done" and p["patrols_total"] == 0 and (p["incidents_total"], p["incidents_done"]) == (3, 3) and p["events"] == 4


UNCONFIGURED = {"code": "roster_group_unconfigured", "title": "Add the `Rangers` subject group to the patrol configuration",
                "steps": ["Django admin > Patrol configuration > member subject groups: add `Rangers`."]}


def test_incidents_alone_are_loaded_though_the_roster_group_is_not_in_the_patrol_configuration(env):
    """An incident's observer needs a subject, not a place on the patrol roster. The same holds for a
    date window that selects only incidents: the window acts through patrols(), which is empty here."""
    m = WithIncidents(patrols=False, checklist=[UNCONFIGURED])
    rc, load, _ = _run(env, "run", m, "queued")
    (f,) = [f for f in load["findings"] if f["code"] == "roster_group_unconfigured"]
    assert load["status"] == "done" and f["severity"] == "warning" and load["progress"]["incidents_done"] == 3
    rc, load, _ = _run(env, "plan", WithIncidents(patrols=False, checklist=[UNCONFIGURED]), "planning")
    assert [f["severity"] for f in load["findings"] if f["code"] == "roster_group_unconfigured"] == ["warning"]


def test_patrols_stop_at_patrol_setup_when_the_roster_group_is_not_in_the_patrol_configuration(env):
    m = WithIncidents(checklist=[UNCONFIGURED])
    rc, load, _ = _run(env, "run", m, "queued")
    (f,) = [f for f in load["findings"] if f["code"] == "roster_group_unconfigured"]
    assert load["status"] == "needs_attention" and load["stage"] == "patrol_datamodel" and f["severity"] == "blocking"
    assert "preflight" not in m.calls and "import_patrols" not in m.calls


def test_the_data_model_alone_stops_for_a_roster_group_not_in_the_patrol_configuration(env):
    m = WithIncidents(patrols=False, checklist=[UNCONFIGURED])
    rc, load, _ = _run(env, "run", m, "queued", options=DM_ONLY)
    assert load["status"] == "needs_attention", "a data model is loaded so a team can patrol: the roster matters whatever the history holds"


def test_an_incident_that_failed_is_a_finding_and_the_load_needs_attention(env):
    rc, load, _ = _run(env, "run", WithIncidents(incidents_failed={INCIDENTS[1]["uuid"]: "RuntimeError: rejected"}), "queued")
    assert load["status"] == "needs_attention"
    (f,) = [f for f in load["findings"] if f["code"] == "incidents_failed"]
    assert "INC-2: RuntimeError: rejected" in f["detail"] and load["progress"]["incidents_failed"] == 1 and load["progress"]["incidents_done"] == 3


def test_while_incidents_are_written_the_progress_counts_incidents(env):
    store, load_job, ds, site, tmp = env
    id = _load(store, ds, site, "queued")
    live = []

    class Watching(WithIncidents):
        def import_patrols(self, progress, stop):
            def spy(p):
                progress(p)
                live.append(dict(store.get_load(id)["progress"]))
            return super().import_patrols(spy, stop)
    load_job.Runner(store, id, "run", work=tmp / "work", migration_factory=lambda **kw: Watching(), check_token=lambda h, t: "ops",
                    clock=Clock(), env={"LOAD_SOFT_DEADLINE_SECONDS": "100"}).run()
    inc = [p for p in live if p.get("phase") == "incidents"]
    assert inc and inc[-1]["done"] == 3 and inc[-1]["phase_total"] == 3 and inc[-1]["incidents_total"] == 3
    assert all("phase_total" not in p for p in live if p.get("phase") != "incidents") and all(p["incidents_total"] == 3 for p in live)


def test_a_plan_says_how_many_incidents_it_would_import(env):
    rc, load, _ = _run(env, "plan", WithIncidents(), "planning")
    assert load["status"] == "planned" and load["plan"]["incidents"] == {"total": 3, "already_done": 0, "events": 4}
    m = load["stages"]["import"]["metrics"]
    assert (m["incidents_planned"], m["incidents_already_done"]) == (3, 0)
    rc, plain, _ = _run(env, "plan", FakeMigration(), "planning")
    assert "incidents" not in plain["plan"]


def test_a_file_the_bundle_does_not_hold_is_fetched_from_where_the_extraction_stored_it(env):
    store, load_job, ds, site, tmp = env
    wp = "0012644f-626b-4c52-bb22-3fa8ff36aa0e"
    store.put_site_file(ds, f"attachments/{CA}/incidents/{wp.replace('-', '')}/ct_photo_0.png", b"the photo")
    asked = {}

    class Fetching(WithIncidents):
        def import_patrols(self, progress, stop):
            fetch = asked["fetch"]
            a = {"uuid": "aaaaaaaa-0000-4000-8000-000000000001", "filename": "ct_photo_0.png", "path": f"attachments/{wp}/ct_photo_0.png"}
            got = fetch(a)
            asked["name"], asked["bytes"] = got.name, got.read_bytes()
            asked["none"] = [fetch({**a, "path": p}) for p in (f"attachments/{wp}/absent.png", "attachments/not-a-uuid/x.png",
                                                             f"attachments/{wp}/../../x", "elsewhere/x.png", None)]
            return super().import_patrols(progress, stop)
    id = _load(store, ds, site, "queued")
    m = Fetching()
    load_job.Runner(store, id, "run", work=tmp / "work", migration_factory=lambda **kw: asked.update(fetch=kw["attachment_fetcher"]) or m,
                    check_token=lambda h, t: "ops", clock=Clock(), env={"LOAD_SOFT_DEADLINE_SECONDS": "100"}).run()
    assert asked["name"] == "ct_photo_0.png" and asked["bytes"] == b"the photo", "named as SMART names it: EarthRanger takes the name from the file"
    assert asked["none"] == [None] * 5
    assert not (tmp / "work").exists() or not any(p.is_file() for p in (tmp / "work").rglob("ct_photo_0.png")), "the work folder goes with the run"


# ---- a load of a model dataset: the data model stage alone, on a migration built without a bundle
MODEL_ONLY = {"language": "en", "configurable_model": "abc", "event_type_set": "Mobile", "roster_group": None,
              "event_category": "smart-mobile", "existing_event_types": "keep", "scope": "datamodel", "since": None,
              "until": None, "model_only": True}


def test_the_stages_of_a_load(env):
    lj = env[1]
    assert lj.stages_of(MODEL_ONLY) == ("datamodel",)
    assert lj.stages_of({**MODEL_ONLY, "model_only": False}) == lj.STAGES
    assert lj.stages_of({"scope": "datamodel"}) == lj.STAGES   # a backup's data model load still sets up patrolling


def test_a_model_only_plan_stops_after_the_data_model(env):
    m = FakeMigration(checklist=[TEAM])
    m.dry_calls.append(("post_event_type", (), {"event_type": {"value": "smart-ca-import_x_animals", "display": "Animals"}}))
    rc, load, _ = _run(env, "plan", m, "planning", options=MODEL_ONLY)
    assert rc == 0 and load["status"] == "planned", load.get("error")
    assert load["stage"] == "datamodel" and list(load["stages"]) == ["datamodel"]
    assert load["stages"]["datamodel"]["status"] == "done"
    assert m.calls == ["push_datamodel"]
    plan = load["plan"]
    assert [e["value"] for e in plan["event_types"]["create"]] == ["smart-ca-import_x_animals"]
    assert "patrols" not in plan and plan["patrol_types"]["create"] == [] and plan["subjects"]["create"] == []
    assert plan["event_type_set"]["category"] == "smart_x"
    assert load["findings"] == []   # the checklist is patrol setup's, which never ran
    store = env[0]
    assert store.get_load_file(load["dataset_id"], load["id"], "plan.json") is not None
    assert store.get_load_file(load["dataset_id"], load["id"], "checklist.json") is None


def test_a_model_only_run_is_done_after_the_data_model(env):
    m = FakeMigration(checklist=[TEAM])
    rc, load, _ = _run(env, "run", m, "queued", options=MODEL_ONLY)
    assert rc == 0 and load["status"] == "done", load.get("error")
    assert load["stage"] == "datamodel" and list(load["stages"]) == ["datamodel"]
    assert m.calls == ["push_datamodel"]   # no patrol setup, no preflight, no import
    assert load["progress"] is None and load["findings"] == []
    assert load["log_tail"].splitlines()[0].startswith("run: Albay (050500) -> x.pamdas.org")


def test_a_model_only_run_needs_attention_on_a_blocking_finding(env):
    store, load_job, ds, site, tmp = env
    id = _load(store, ds, site, "queued", options=MODEL_ONLY)
    m = FakeMigration()
    runner = load_job.Runner(store, id, "run", work=tmp / "work", migration_factory=m.build,
                             check_token=lambda h, t: "ops", clock=Clock(), env={})
    blocking = load_job.F.finding("datamodel", "some_block", "blocking", "Something on the site blocks")
    runner.findings = [blocking]   # what the data model stage found, whichever finding it is
    assert runner.run() == 0
    load = store.get_load(id)
    assert load["status"] == "needs_attention" and load["stage"] == "datamodel"
    assert [f["code"] for f in load["findings"]] == ["some_block"] and m.calls == ["push_datamodel"]


def test_the_factory_gets_no_bundle_for_a_model_only_load(env):
    store, _, ds, _, _ = env
    m = FakeMigration()
    rc, load, seen = _run(env, "plan", m, "planning", options=MODEL_ONLY)
    assert "bundle_dir" in seen and seen["bundle_dir"] is None
    assert seen["export_dir"] == store._p(ds) / "export" / "ALPHA"   # the export folder, fetched as before
    assert m.built_with == seen


def test_a_backup_load_still_gets_its_bundle(env):
    rc, load, seen = _run(env, "plan", FakeMigration(), "planning")
    assert seen["bundle_dir"] == seen["export_dir"] / "bundle"
    assert load["status"] == "planned" and list(load["stages"]) == list(env[1].STAGES)


# ---- a load of several configurable models
class ModelFake(FakeMigration):
    """One model's migration, as the job's factory builds one per model: it answers with that model's set."""
    def __init__(self, differences=(), **kw):
        super().__init__(**kw)
        self.differences = list(differences)

    def resolve_set(self):
        o = self.built_with["options"]
        return {"name": o.get("event_type_set"), "prefix": f"smart-ca-import_{o.get('configurable_model')}", "old": False}

    def push_datamodel(self):
        self._call("push_datamodel")
        cm = self.built_with["options"]["configurable_model"]
        if self.built_with["dry_run"]:
            self.dry_calls.append(("post_event_type", ({"value": f"{cm}_snare", "display": f"Snare {cm}"},), {}))
        return {"event_types_created": 2, "event_types_unchanged": 1, "event_category": f"smart_{cm}"}


MORE = [{"configurable_model": "def", "event_type_set": "Rangers East", "event_category": "SMART"},
        {"configurable_model": "ghi", "event_type_set": "Science", "event_category": "mine"}]


def _several(env, mode, status, differences=(), first=("abc", "Mobile", "SMART"), more=MORE):
    store, load_job, ds, site, tmp = env
    doc = store.get(ds)
    doc["export"][0]["configurable_models"] = [{"uuid": "abc", "label": "Mobile"}, {"uuid": "def", "label": "Rangers East"}, {"uuid": "ghi", "label": "Research"}]
    store.update(ds, export=doc["export"])
    id = _load(store, ds, site, status)
    store.update_load(id, options={"language": "en", "configurable_model": first[0], "event_type_set": first[1], "event_category": first[2],
                                   "roster_group": "Rangers", "more_models": more})
    built = []

    def factory(**kw):
        m = ModelFake(differences=differences if kw["options"]["configurable_model"] == "ghi" else ())
        built.append(m)
        return m.build(**kw)
    load_job.Runner(store, id, mode, work=tmp / "work", migration_factory=factory, check_token=lambda h, t: "ops", clock=Clock(),
                    env={"LOAD_SOFT_DEADLINE_SECONDS": "100", "LOAD_MAX_CONTINUATIONS": "2"}).run()
    return store.get_load(id), built


def test_a_load_of_several_models_pushes_each_into_its_own_set_and_category(env):
    load, built = _several(env, "run", "queued")
    assert load["status"] == "done", load.get("error")
    assert [m.built_with["options"]["configurable_model"] for m in built] == ["abc", "def", "ghi"]
    assert [m.built_with["options"]["event_type_set"] for m in built] == ["Mobile", "Rangers East", "Science"]
    assert [m.built_with["ca_identifier"] for m in built] == ["SMART", "SMART", "mine"]
    # the first model has the bundle: patrol setup, preflight and the import run once, against it
    assert built[0].built_with["bundle_dir"] is not None and all(m.built_with["bundle_dir"] is None for m in built[1:])
    assert all(m.built_with["options"].get("model_only") is True and not m.built_with["options"].get("more_models") for m in built[1:])
    assert built[0].calls.count("patrol_datamodel") == 1 and "import_patrols" in built[0].calls
    assert [m.calls for m in built[1:]] == [["push_datamodel"], ["push_datamodel"]]
    assert load["event_type_set"]["name"] == "Mobile" and load["event_type_set"]["category"] == "smart_abc"
    assert [(s["configurable_model"], s["label"], s["name"], s["category"]) for s in load["more_event_type_sets"]] == [
        ("def", "Rangers East", "Rangers East", "smart_def"), ("ghi", "Research", "Science", "smart_ghi")]
    # the stage's counters are the three pushes added up; the category stays the first model's
    assert load["stages"]["datamodel"]["metrics"]["event_types_created"] == 6
    assert load["stages"]["datamodel"]["metrics"]["event_category"] == "smart_abc"


def test_a_plan_of_several_models_shows_each_model_and_names_it_on_its_findings(env):
    differ = [{"value": "ghi_snare", "display": "Snare", "site_only": ["notes"], "smart_only": [], "changed": []}]
    load, built = _several(env, "plan", "planning", differences=differ)
    assert load["status"] == "planned", load.get("error")
    plan = load["plan"]
    assert plan["event_type_set"]["name"] == "Mobile" and [e["value"] for e in plan["event_types"]["create"]] == ["abc_snare"]
    assert [(p["configurable_model"], p["label"], p["event_type_set"]["name"]) for p in plan["more_models"]] == [
        ("def", "Rangers East", "Rangers East"), ("ghi", "Research", "Science")]
    assert [[e["value"] for e in p["event_types"]["create"]] for p in plan["more_models"]] == [["def_snare"], ["ghi_snare"]]
    assert [d["value"] for d in plan["more_models"][1]["event_types"]["differ"]] == ["ghi_snare"]
    overwritten = [f for f in load["findings"] if f["code"] == "event_types_overwritten"]
    assert len(overwritten) == 1 and overwritten[0]["model"] == "Research"


WHOLE = {"configurable_model": None, "event_type_set": None, "event_category": "smart-alpha"}


def test_a_plan_takes_the_whole_data_model_beside_a_configurable_model(env):
    load, built = _several(env, "plan", "planning", more=[WHOLE, MORE[1]])
    assert load["status"] == "planned", load.get("error")
    assert [m.built_with["options"]["configurable_model"] for m in built] == ["abc", None, "ghi"]
    assert [m.built_with["ca_identifier"] for m in built] == ["SMART", "smart-alpha", "mine"]
    whole = load["plan"]["more_models"][0]
    # it has no name of its own: the pages name it
    assert whole["configurable_model"] is None and whole["label"] is None and whole["event_type_set"]["name"] is None
    assert [e["value"] for e in whole["event_types"]["create"]] == ["None_snare"]


def test_the_whole_data_model_first_has_the_patrols_and_the_other_models_beside_it(env):
    load, built = _several(env, "plan", "planning", first=(None, None, "smart-alpha"), more=[MORE[0]])
    assert load["status"] == "planned", load.get("error")
    assert [m.built_with["options"]["configurable_model"] for m in built] == [None, "def"]
    assert built[0].built_with["bundle_dir"] is not None and built[0].calls.count("patrol_datamodel") == 1
    assert load["plan"]["event_type_set"]["name"] is None and load["plan"]["more_models"][0]["label"] == "Rangers East"


def test_findings_of_the_whole_data_model_as_another_model_are_marked(env):
    differ = [{"value": "None_snare", "display": "Snare", "site_only": ["notes"], "smart_only": [], "changed": []}]
    store, load_job, ds, site, tmp = env
    doc = store.get(ds)
    doc["export"][0]["configurable_models"] = [{"uuid": "abc", "label": "Mobile"}]
    store.update(ds, export=doc["export"])
    id = _load(store, ds, site, "planning")
    store.update_load(id, options={"language": "en", "configurable_model": "abc", "event_type_set": "Mobile", "event_category": "SMART",
                                   "roster_group": "Rangers", "more_models": [WHOLE]})

    def factory(**kw):
        return ModelFake(differences=differ if kw["options"]["configurable_model"] is None else ()).build(**kw)
    load_job.Runner(store, id, "plan", work=tmp / "work", migration_factory=factory, check_token=lambda h, t: "ops", clock=Clock(),
                    env={"LOAD_SOFT_DEADLINE_SECONDS": "100", "LOAD_MAX_CONTINUATIONS": "2"}).run()
    load = store.get_load(id)
    overwritten = [f for f in load["findings"] if f["code"] == "event_types_overwritten"]
    assert len(overwritten) == 1 and overwritten[0].get("whole_model") is True and "model" not in overwritten[0]


def test_a_load_of_one_model_has_no_other_models_in_its_plan(env):
    m = FakeMigration()
    rc, load, seen = _run(env, "plan", m, "planning")
    assert "more_models" not in load["plan"] and not load.get("more_event_type_sets")


# ---- history routed by model
ROUTING = {"sets": [{"model": None, "prefix": "smart-ca-import_None", "waypoint_model": 0, "category": 0, "base": 4, "left_out": 1},
                    {"model": "def", "prefix": "smart-ca-import_def", "waypoint_model": 5, "category": 2, "base": 0, "left_out": 0}],
           "without_route": 0, "left_out": 4, "left_out_models": [{"model": "ghi", "observations": 3}],
           "unloaded_models": [{"model": "zzz", "observations": 1, "category": 0, "base": 1, "without_route": 0, "left_out": 0}],
           "patrols_left_out": 2, "incidents_left_out": 0}


class RoutedFake(ModelFake):
    waypoint_models_known = True

    def route_history(self, **kw):
        self.routed = kw

    def waypoint_models(self):
        return self.waypoint_models_known

    def preflight(self):
        report = super().preflight()
        if getattr(self, "routed", None) is None:
            return report
        unloaded = {"code": "observations_of_unloaded_model", "level": "warning", "message": "1 observation(s) were recorded with a configurable model that is not among the event type sets given",
                    "fix": "Nothing to do", "count": 1, "examples": ["zzz: 1 observation(s) (0 by category, 1 to the base data model, 0 without an event type)"], "affected_patrols": []}
        return {**report, "warnings": list(report.get("warnings") or []) + [unloaded], "routing": json.loads(json.dumps(ROUTING))}


def _routed(env, mode, status, *, history="by_model", old_export=False, **options):
    store, load_job, ds, site, tmp = env
    doc = store.get(ds)
    doc["export"][0]["configurable_models"] = [{"uuid": "abc", "label": "Mobile"}, {"uuid": "def", "label": "Rangers East"}, {"uuid": "ghi", "label": "Research"}]
    store.update(ds, export=doc["export"])
    id = _load(store, ds, site, status)
    store.update_load(id, options={"language": "en", "configurable_model": None, "event_type_set": None, "event_category": "SMART", "roster_group": "Rangers",
                                   "more_models": [{"configurable_model": "def", "event_type_set": "Rangers East", "event_category": "east", "skip_categories": ["boma."]}],
                                   **({"history": history, "skip_categories": ["water."], "patrols_without_observations": False} if history else {}), **options})
    built = []

    def factory(**kw):
        m = RoutedFake()
        m.waypoint_models_known = not old_export
        built.append(m)
        return m.build(**kw)
    load_job.Runner(store, id, mode, work=tmp / "work", migration_factory=factory, check_token=lambda h, t: "ops", clock=Clock(),
                    env={"LOAD_SOFT_DEADLINE_SECONDS": "100", "LOAD_MAX_CONTINUATIONS": "2"}).run()
    return store.get_load(id), built


def test_routing_passes_every_set_and_what_to_leave_out(env):
    load, built = _routed(env, "run", "queued")
    assert load["status"] == "done", load.get("error")
    routed = built[0].routed
    assert routed["sets"] == [{"model": None, "prefix": "smart-ca-import_None", "skip_categories": ["water."]},
                              {"model": "def", "prefix": "smart-ca-import_def", "skip_categories": ["boma."]}]
    # the area's models that the load does not take: their observations are left out, not routed elsewhere
    assert routed["skip_models"] == ["abc", "ghi"] and routed["patrols_without_observations"] is False
    assert routed["planned_event_types"] is None, "a run reads the event types the pushes wrote"
    assert not hasattr(built[1], "routed"), "the other models only push their event types"
    # the routing is on the load, with the models named
    assert [(r["model"], r["label"]) for r in load["routing"]["sets"]] == [(None, None), ("def", "Rangers East")]
    assert load["routing"]["left_out_models"] == [{"model": "ghi", "label": "Research", "observations": 3}]
    assert load["routing"]["patrols_left_out"] == 2
    (f,) = [f for f in load["findings"] if f["code"] == "observations_of_unloaded_model"]
    assert f["key"] == "preflight.observations_of_unloaded_model" and f["params"] == {"count": 1}


def test_without_the_option_the_first_model_takes_the_history(env):
    load, built = _routed(env, "run", "queued", history=None)
    assert load["status"] == "done" and not hasattr(built[0], "routed") and "routing" not in load


def test_a_plan_with_routing_shows_preflight_the_event_types_it_would_create(env):
    load, built = _routed(env, "plan", "planning")
    assert load["status"] == "planned", load.get("error")
    planned = built[0].routed["planned_event_types"]
    assert sorted(e["value"] for e in planned) == ["None_snare", "def_snare"], "every model's, not the first's alone"
    assert load["plan"]["routing"]["sets"][1]["label"] == "Rangers East"
    assert load["plan"]["routing"]["left_out"] == 4


def test_routing_on_an_export_without_waypoint_models_warns(env):
    load, _ = _routed(env, "plan", "planning", old_export=True)
    (f,) = [f for f in load["findings"] if f["code"] == "export_without_waypoint_models"]
    assert f["severity"] == "warning" and f["key"] == "datamodel.export_without_waypoint_models"
    load, _ = _routed(env, "plan", "planning")
    assert not [f for f in load["findings"] if f["code"] == "export_without_waypoint_models"]


def test_a_plans_event_types_are_the_sites_as_its_pushes_would_leave_them(env):
    load_job = env[1]
    F = sys.modules["findings"]

    calls = [("post_event_type", ({"value": "x_new", "display": "New", "is_active": True, "category": "c", "schema": {"json": {"properties": {"a": {}}}}},), {}),
             ("patch_event_type", (), {"event_type": {"value": "X_Old", "is_active": True, "display": "Old, renamed", "schema": {"json": {"properties": {"b": {}}}}}}),
             ("patch_event_type", (), {"event_type": {"value": "x_kept", "display": "Kept"}}),   # says nothing of is_active or the schema
             ("post_event_category", ({"value": "c"},), {})]
    planned = F.planned_event_types(calls)
    assert [(e["value"], e["patch"]) for e in planned] == [("x_new", False), ("X_Old", True), ("x_kept", True)]

    class Site:
        def list_event_types(self, version="v2"):
            return [{"value": "x_old", "is_active": False, "display": "Old", "category": "c"}, {"value": "x_kept", "is_active": False, "display": "k"},
                    {"value": "other", "is_active": True}]

        def event_type_schema(self, value, version="v2"):
            return {"properties": {"site": {}}}

        def collection_event_type(self):
            return "incident_collection"
    api = load_job.PlannedEventTypes(Site(), planned)
    by = {e["value"]: e for e in api.list_event_types()}
    assert set(by) == {"x_old", "x_kept", "other", "x_new"}
    assert by["x_old"] == {"value": "x_old", "is_active": True, "display": "Old, renamed", "category": "c"}   # what the patch says, over what the site has
    assert by["x_kept"]["is_active"] is False and by["x_kept"]["display"] == "Kept"
    assert api.event_type_schema("x_old") == {"properties": {"b": {}}} and api.event_type_schema("x_new") == {"properties": {"a": {}}}
    assert api.event_type_schema("x_kept") == {"properties": {"site": {}}} and api.event_type_schema("other") == {"properties": {"site": {}}}
    assert api.collection_event_type() == "incident_collection"
