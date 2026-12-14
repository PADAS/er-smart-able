"""Starting an extraction claims the dataset first, so two requests cannot
launch two jobs that write the same site."""
from __future__ import annotations

import importlib
import shutil
import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
pytest.importorskip("fastapi")

OWNER = {"owner_email": "dev@earthranger.com", "owner_uid": "dev_dev_at_earthranger_com", "shared_with": []}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKEND", "local")
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setenv("LOCAL_DIR", str(tmp_path / "data"))
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    for m in ("app", "store", "auth"):
        sys.modules.pop(m, None)
    app = importlib.import_module("app")
    from fastapi.testclient import TestClient

    return app, TestClient(app.app)


def _dataset(store, status="uploaded", updated_at=None, upload=True):
    id = store.create({"name": "x", "source_name": "backup.zip", "status": status,
                       "updated_at": updated_at or datetime.now(timezone.utc).isoformat(timespec="seconds"), **OWNER})
    if upload:
        p = store.upload_path(id, "backup.zip")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"zip")
    return id


@pytest.fixture
def launches(client, monkeypatch):
    app, _ = client
    calls = []
    monkeypatch.setattr(app.get_store(), "start_extract", lambda id: calls.append(id) or "exec-1")
    return calls


def test_a_second_request_while_queued_is_refused(client, launches):
    app, c = client
    id = _dataset(app.get_store())
    assert c.post(f"/api/datasets/{id}/extract").status_code == 200
    r = c.post(f"/api/datasets/{id}/extract")
    assert r.status_code == 409
    assert launches == [id]
    assert app.get_store().get(id)["status"] == "queued"


def test_a_claim_clears_the_previous_runs_log_and_times(client, launches):
    app, c = client
    store = app.get_store()
    id = _dataset(store)
    store.update(id, status="failed", log_tail="old failure", started_at="2026-01-01T00:00:00+00:00", finished_at="2026-01-01T00:05:00+00:00")
    assert c.post(f"/api/datasets/{id}/extract").status_code == 200
    doc = store.get(id)
    assert doc["status"] == "queued" and not doc["log_tail"] and doc["started_at"] is None and doc["finished_at"] is None


def test_the_local_store_keeps_changes_made_by_two_processes(client):
    """The job is its own process: its frequent log writes must not undo the web process's changes."""
    import multiprocessing
    app, _ = client
    store = app.get_store()
    a, b = _dataset(store), _dataset(store)
    ctx = multiprocessing.get_context("fork")
    procs = [ctx.Process(target=_bump, args=(store, id)) for id in (a, b)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()
        assert p.exitcode == 0
    assert store.get(a)["n"] == 199 and store.get(b)["n"] == 199


def _bump(store, id):
    for i in range(200):
        store.update(id, n=i)


def test_concurrent_claims_admit_exactly_one(client):
    app, _ = client
    store = app.get_store()
    id = _dataset(store)
    results, start = [], threading.Barrier(16)

    def claim():
        start.wait()
        results.append(store.claim_extract(id))

    threads = [threading.Thread(target=claim) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 1


def test_a_hold_older_than_the_job_timeout_lapses(client, launches):
    app, c = client
    old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(timespec="seconds")
    id = _dataset(app.get_store(), status="running", updated_at=old)
    assert c.post(f"/api/datasets/{id}/extract").status_code == 200
    assert launches == [id]


def test_a_job_that_fails_to_start_releases_the_hold(client, monkeypatch):
    app, c = client
    store = app.get_store()
    id = _dataset(store)

    def broken(id):
        raise RuntimeError("quota")

    monkeypatch.setattr(store, "start_extract", broken)
    assert c.post(f"/api/datasets/{id}/extract").status_code == 502
    assert store.get(id)["status"] == "failed"
    monkeypatch.setattr(store, "start_extract", lambda id: "exec-2")
    assert c.post(f"/api/datasets/{id}/extract").status_code == 200


def test_a_missing_upload_leaves_the_status_alone(client, launches):
    app, c = client
    id = _dataset(app.get_store(), status="uploading", upload=False)
    assert c.post(f"/api/datasets/{id}/extract").status_code == 400
    assert app.get_store().get(id)["status"] == "uploading"
    assert launches == []


def test_the_list_says_when_a_dataset_is_held(client, launches):
    app, c = client
    store = app.get_store()
    fresh = _dataset(store)
    old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(timespec="seconds")
    stale = _dataset(store, status="running", updated_at=old)
    c.post(f"/api/datasets/{fresh}/extract")
    held = {d["id"]: d["extract_held"] for d in c.get("/api/datasets").json()}
    assert held == {fresh: True, stale: False}


@pytest.mark.parametrize("status, anchor", [("running", "started_at"), ("queued", "extract_claimed_at")])
def test_a_metadata_edit_does_not_renew_a_stale_hold(client, launches, status, anchor):
    app, c = client
    store = app.get_store()
    old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(timespec="seconds")
    id = _dataset(store, status=status)
    store.update(id, **{anchor: old})
    # sharing rewrites updated_at; the hold is measured from the claim or the job's start
    assert c.post(f"/api/datasets/{id}/share", json={"email": "colleague@earthranger.com"}).status_code == 200
    assert c.post(f"/api/datasets/{id}/extract").status_code == 200
    assert launches == [id]


def test_a_claim_is_measured_from_its_own_time(client, launches):
    app, c = client
    store = app.get_store()
    id = _dataset(store)
    assert c.post(f"/api/datasets/{id}/extract").status_code == 200
    doc = store.get(id)
    assert doc["extract_claimed_at"] and sys.modules["store"].extract_in_progress(doc)


def test_a_local_run_past_the_timeout_is_killed_with_its_children(client, monkeypatch, tmp_path):
    import os
    import time

    app, _ = client
    store = app.get_store()
    monkeypatch.setattr(sys.modules["store"], "EXTRACT_TIMEOUT", timedelta(seconds=1))
    child_pid = tmp_path / "child.pid"
    worker = ("import subprocess, sys, time; "
              "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
              f"open({str(child_pid)!r}, 'w').write(str(c.pid)); time.sleep(60)")
    monkeypatch.setattr(store, "job_command", lambda id: [sys.executable, "-c", worker])
    id = _dataset(store)
    store.start_extract(id)
    deadline = time.time() + 10
    while time.time() < deadline and store.get(id)["status"] != "failed":
        time.sleep(0.1)
    doc = store.get(id)
    assert doc["status"] == "failed" and "timed out" in doc["error"]
    pid = int(child_pid.read_text())
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the worker's child survived the timeout")


def _fake_export(root: Path, ca="ALPHA"):
    ca_dir = root / ca
    (ca_dir / "bundle").mkdir(parents=True)
    (ca_dir / "bundle" / "manifest.json").write_text(json.dumps({
        "conservation_area": {"id": "050500", "name": "Albay", "uuid": "0c7cbb41-1a60-485d-8513-8255206466a4"},
        "timezone": {"name": "Asia/Manila", "source": "inferred"}, "default_language": "en",
        "languages": [{"code": "en", "default": True}],
        "counts": {"patrols": 3, "waypoints": 40, "observations": 55, "incidents": 7, "incident_observations": 9,
                   "attachments": 3, "incident_attachments": 5}}))
    f = lambda *names: [{"filename": n} for n in names]
    (ca_dir / "bundle" / "patrols.json").write_text(json.dumps({"patrols": [{"legs": [{"waypoints": [
        {"attachments": f("a.JPG", "b.png"), "observation_groups": [{"observations": [{"attachments": f("voice.wav")}, {}]}]}]}]}]}))
    (ca_dir / "bundle" / "incidents.json").write_text(json.dumps({"incidents": [
        {"attachments": f("claim.pdf", "form.docx", "noending", "odd.xyz"), "observation_groups": [{"observations": [{"attachments": f("ct_photo_0.jpeg")}]}]}]}))
    (ca_dir / "datamodel.json").write_text(json.dumps({"configurable_models": [{"uuid": "abc", "label": "Mobile"}]}))
    (ca_dir / "datamodel.xml").write_text("<DataModel/>")
    (root / ".export-staging").mkdir()
    return root


def test_describe_export_reads_each_bundle_manifest(tmp_path):
    sys.path.insert(0, str(ROOT / "web"))
    job = importlib.import_module("job")
    out = job.describe_export(_fake_export(tmp_path / "export"))
    assert out == [{"ca_id": "050500", "dir": "ALPHA", "name": "Albay", "languages": ["en"], "default_language": "en",
                    "configurable_models": [{"uuid": "abc", "label": "Mobile"}], "patrols": 3, "waypoints": 40, "incidents": 7,
                    "observations": 64,   # the patrols' observations and the incidents' together
                    # the files of both, by kind: of a waypoint, an incident and their observations
                    "attachments": 8, "attachment_kinds": {"image": 3, "audio": 1, "pdf": 1, "word": 1, "other": 2},
                    "timezone": "Asia/Manila",
                    # the fake's observations name no category, and its manifest predates waypoint models
                    "history": {"waypoint_models": False, "models": [{"uuid": "abc", "categories": []}], "labels": {}, "observations": [],
                                "patrols": {"total": 1, "without_observations": 1}}}]


def test_describe_export_counts_the_history_by_model_and_category(tmp_path):
    """What the load form needs to say how many observations each model's categories would take."""
    sys.path.insert(0, str(ROOT / "web"))
    job = importlib.import_module("job")
    root = _fake_export(tmp_path / "export")
    b = root / "ALPHA" / "bundle"
    m = json.loads((b / "manifest.json").read_text()); m["counts"]["waypoints_with_model"] = 2
    (b / "manifest.json").write_text(json.dumps(m))
    herders = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
    obs = lambda *hkeys: [{"observations": [{"category_hkey": h} for h in hkeys]}]
    (b / "patrols.json").write_text(json.dumps({"patrols": [
        {"legs": [{"waypoints": [{"configurable_model_uuid": herders, "observation_groups": obs("water.", "boma.", "water.")},
                                 {"configurable_model_uuid": herders, "observation_groups": []}]}]},
        {"legs": [{"waypoints": [{"observation_groups": obs("water.")}]}, {"waypoints": []}]},
        {"legs": [{"waypoints": []}]}]}))
    (b / "incidents.json").write_text(json.dumps({"incidents": [{"configurable_model_uuid": None, "observation_groups": obs("fire.")}]}))
    (root / "ALPHA" / "datamodel.json").write_text(json.dumps({
        "categories": [{"hkey": "water.", "label": "Water", "children": []},
                       {"hkey": "livestock.", "label": "Livestock", "children": [{"hkey": "boma.", "label": "Boma", "children": []}]},
                       {"hkey": "fire.", "label": "Fire", "children": []}, {"hkey": "unused.", "label": "Unused", "children": []}],
        "configurable_models": [{"uuid": "AAAAAAAA11114111811100000000AAAA".lower(), "label": "Herders", "nodes": [
            {"label": "Group", "category": None, "children": [{"label": "Water point", "category": "water.", "children": []}]},
            {"label": "Boma", "category": "boma.", "children": []}]}]}))
    (h,) = [e["history"] for e in job.describe_export(root)]
    assert h == {"waypoint_models": True,
                 "models": [{"uuid": "aaaaaaaa11114111811100000000aaaa", "categories": ["boma.", "water."]}],
                 "labels": {"boma.": "Boma", "fire.": "Fire", "water.": "Water"},   # of the categories observed
                 "observations": [{"model": None, "category": "fire.", "n": 1}, {"model": None, "category": "water.", "n": 1},
                                  {"model": herders, "category": "boma.", "n": 1}, {"model": herders, "category": "water.", "n": 2}],
                 "patrols": {"total": 3, "without_observations": 1}}
    # Firestore, where a dataset's export entry is kept, takes no list straight inside a list
    def no_list_in_a_list(node):
        if isinstance(node, list):
            assert not any(isinstance(x, list) for x in node), node
        for x in (node.values() if isinstance(node, dict) else node if isinstance(node, list) else []):
            no_list_in_a_list(x)
    no_list_in_a_list(job.describe_export(root))


def test_put_export_publishes_every_ca_and_not_the_staging_dir(client, tmp_path):
    app, _ = client
    store = app.get_store()
    id = _dataset(store)
    store.put_export(id, _fake_export(tmp_path / "export"))
    assert store.export_exists(id, "ALPHA") and not store.export_exists(id, ".export-staging")
    got = store.fetch_export(id, "ALPHA", tmp_path / "fetched")
    assert (got / "bundle" / "manifest.json").is_file() and (got / "datamodel.xml").is_file()


# ---- an extraction whose job was killed outright: it recorded nothing, and the job service knows
def test_a_job_that_died_without_reporting_is_marked_failed_when_its_page_is_read(tmp_path, monkeypatch):
    import importlib, sys
    monkeypatch.setenv("BACKEND", "local"); monkeypatch.setenv("AUTH_DISABLED", "true"); monkeypatch.setenv("LOCAL_DIR", str(tmp_path / "data"))
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    for m in ("app", "store", "auth", "er_site"):
        sys.modules.pop(m, None)
    app = importlib.import_module("app")
    from fastapi.testclient import TestClient
    from store import now
    c = TestClient(app.app); store = app.get_store()
    who = {"owner_email": "dev@earthranger.com", "owner_uid": "dev_dev_at_earthranger_com", "shared_with": []}
    new = lambda **k: store.create({"name": "x", "source_name": "b.zip", "status": "running", "started_at": now(),
                                    "created_at": now(), "updated_at": now(), "execution": "jobs/j/executions/e1", **who, **k})
    asked = []
    said = {"jobs/j/executions/e1": "The extraction stopped before it could report why. Cloud Run: killed"}
    monkeypatch.setattr(type(store), "extract_outcome", lambda self, e: asked.append(e) or said.get(e))
    id = new()
    d = c.get(f"/api/datasets/{id}").json()
    assert d["status"] == "failed" and d["extract_held"] is False and "Cloud Run: killed" in d["error"]
    assert store.get(id)["finished_at"], "and it is free to be extracted or uploaded again"
    # one still going, or that ended well and is about to say so, is left as it is
    going = new(execution="jobs/j/executions/e2")
    assert c.get(f"/api/datasets/{going}").json()["status"] == "running"
    # nothing is asked once the dataset has its answer, or before it names a run
    asked.clear()
    c.get(f"/api/datasets/{id}"); c.get(f"/api/datasets/{new(status='ready')}"); c.get(f"/api/datasets/{new(status='queued', execution=None)}")
    assert asked == []
    # the job service not answering does not take the page down
    monkeypatch.setattr(type(store), "extract_outcome", lambda self, e: (_ for _ in ()).throw(RuntimeError("denied")))
    assert c.get(f"/api/datasets/{going}").json()["status"] == "running"


def test_a_run_claimed_since_is_not_failed_for_the_run_before_it(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKEND", "local"); monkeypatch.setenv("LOCAL_DIR", str(tmp_path / "data"))
    import importlib, sys
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    sys.modules.pop("store", None)
    S = importlib.import_module("store")
    store = S.get_store()
    id = store.create({"name": "x", "status": "failed", "execution": "jobs/j/executions/old", "created_at": S.now(), "updated_at": S.now()})
    assert store.claim_extract(id) is True
    assert store.get(id)["execution"] is None, "a new run does not name the run before it"
    assert store.fail_dead_extract(id, "jobs/j/executions/old", "dead") is False and store.get(id)["status"] == "queued"
    store.update(id, execution="jobs/j/executions/new", status="running")
    assert store.fail_dead_extract(id, "jobs/j/executions/old", "dead") is False
    assert store.fail_dead_extract(id, "jobs/j/executions/new", "dead") is True and store.get(id)["status"] == "failed"
    assert store.fail_dead_extract(id, "jobs/j/executions/new", "again") is False, "once"


def test_the_cloud_store_asks_the_job_service_and_fails_the_dataset_in_a_transaction():
    src = (ROOT / "web" / "store.py").read_text()
    gcp = src[src.index("class GcpStore"):]
    ask = gcp[gcp.index("def extract_outcome"):]; ask = ask[:ask.index("\n    def ", 10)]
    assert "get_execution" in ask and "running_count" in ask and "failed_count" in ask and "cancelled_count" in ask
    fail = gcp[gcp.index("def fail_dead_extract"):]; fail = fail[:fail.index("\n    def ", 10)]
    assert "@firestore.transactional" in fail and "_ended(" in fail


def test_publishing_the_site_again_keeps_the_incident_files_and_replaces_the_rest(client, tmp_path):
    """The extraction job stores a backup's incident files itself and goes through them on each run;
    publishing the rebuilt site must not clear them, tens of GB, to have them stored again."""
    app, _ = client
    store = app.get_store()
    id = _dataset(store)
    ca = "c4f7afbfe5a146f3ac36f65d52117fc8"
    site = tmp_path / "site"
    (site / "data").mkdir(parents=True); (site / "data" / "meta.json").write_text("[1]"); (site / "data" / "old.json").write_text("[]")
    (site / "attachments" / ca / "patrol" / "p1").mkdir(parents=True); (site / "attachments" / ca / "patrol" / "p1" / "a.jpg").write_bytes(b"old")
    store.put_site(id, site)
    store.put_site_file(id, f"attachments/{ca}/incidents/w1/photo.jpg", b"the photo")
    store.put_site_file(id, store_mod().INCIDENT_FILES_INDEX, b"{}")
    (site / "data" / "old.json").unlink(); (site / "data" / "meta.json").write_text("[2]")
    shutil.rmtree(site / "attachments")
    store.put_site(id, site)
    assert store.list_site_files(id, "attachments") == {f"attachments/{ca}/incidents/w1/photo.jpg", store_mod().INCIDENT_FILES_INDEX}
    assert store.list_site_files(id, "data") == {"data/meta.json"} and store.open_site_file(id, "data/meta.json") is not None
    store.delete_site_file(id, f"attachments/{ca}/incidents/w1/photo.jpg"); store.delete_site_file(id, "attachments/none")
    assert store.list_site_files(id, "attachments") == {store_mod().INCIDENT_FILES_INDEX} and store.list_site_files(id, "nothing") == set()


def store_mod():
    return importlib.import_module("store")
