"""Datasets of data model files: created with a kind and the conservation area's code, and uploaded to
again as a .zip only."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
pytest.importorskip("fastapi")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKEND", "local")
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setenv("LOCAL_DIR", str(tmp_path / "data"))
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    for m in ("app", "store", "auth", "er_site"):
        sys.modules.pop(m, None)
    app = importlib.import_module("app")
    from fastapi.testclient import TestClient

    return app, TestClient(app.app)


def _create(c, **body):
    return c.post("/api/datasets", json={"name": "", "filename": "m.zip", "size": 3, **body})


def test_create_a_model_dataset(client):
    app, c = client
    r = _create(c, kind="model", ca_id="DEMO")
    assert r.status_code == 201
    id = r.json()["id"]
    doc = app.get_store().get(id)
    assert doc["kind"] == "model" and doc["ca_id"] == "DEMO"
    got = c.get(f"/api/datasets/{id}").json()
    assert got["kind"] == "model" and got["ca_id"] == "DEMO"


@pytest.mark.parametrize("filename", ["m.xml", "m.bak"])
def test_a_model_upload_must_be_a_zip(client, filename):
    _, c = client
    r = _create(c, kind="model", ca_id="DEMO", filename=filename)
    assert r.status_code == 400 and r.json()["code"] == "upload_not_model"


@pytest.mark.parametrize("ca_id", [None, "A", "A" * 31, "a b"])
def test_ca_id_rules(client, ca_id):
    _, c = client
    r = _create(c, kind="model", ca_id=ca_id)
    assert r.status_code == 400 and r.json()["code"] == "ca_id_invalid"


def test_an_unknown_kind(client):
    _, c = client
    r = _create(c, kind="other", ca_id="DEMO")
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"
    assert all("input" not in e for e in r.json()["detail"])


def test_without_kind_nothing_changed(client):
    app, c = client
    for name in ("x.zip", "x.bak"):
        r = _create(c, filename=name, ca_id="DEMO")
        assert r.status_code == 201
        doc = app.get_store().get(r.json()["id"])
        assert "kind" not in doc and "ca_id" not in doc
    r = _create(c, filename="x.xml")
    assert r.status_code == 400 and r.json()["code"] == "upload_not_zip"


def test_upload_again_to_a_model_dataset(client):
    app, c = client
    id = _create(c, kind="model", ca_id="DEMO").json()["id"]
    app.get_store().update(id, status="ready")
    r = c.post(f"/api/datasets/{id}/upload", json={"filename": "again.zip", "size": 3})
    assert r.status_code == 200
    r = c.post(f"/api/datasets/{id}/upload", json={"filename": "again.bak", "size": 3})
    assert r.status_code == 400 and r.json()["code"] == "upload_not_model"
    assert app.get_store().get(id)["ca_id"] == "DEMO"


def test_an_old_dataset_reads_as_a_backup(client):
    app, c = client
    id = app.get_store().create({"name": "x", "source_name": "b.zip", "status": "ready", "export": [],
                                 "created_at": "2026-10-21T00:00:00+00:00", "updated_at": "2026-10-21T00:00:00+00:00",
                                 "owner_email": "dev@earthranger.com", "owner_uid": "dev_dev_at_earthranger_com", "shared_with": []})
    got = c.get(f"/api/datasets/{id}").json()
    assert got["kind"] is None and got["ca_id"] is None


MODEL_ENTRY = {"ca_id": "ALPHA", "dir": "ALPHA", "name": "ALPHA", "languages": ["en"], "default_language": "en",
               "configurable_models": [{"uuid": "abc", "label": "Mobile"}], "patrols": 0, "waypoints": 0, "incidents": 0,
               "observations": 0, "attachments": 0, "attachment_kinds": {}, "timezone": None, "model_only": True}
OWNER = {"owner_email": "dev@earthranger.com", "owner_uid": "dev_dev_at_earthranger_com", "shared_with": []}
STAMP = "2026-10-21T00:00:00+00:00"


def _seed(app, kind="model", export=None):
    """A ready dataset and a site; a model dataset's export has no bundle folder on disk."""
    store = app.get_store()
    doc = {"name": "x", "source_name": "m.zip", "status": "ready", "export": [export or MODEL_ENTRY],
           "created_at": STAMP, "updated_at": STAMP, **OWNER}
    if kind:
        doc["kind"] = kind
    ds = store.create(doc)
    site = store.create_site({"name": "s", "url": "example.pamdas.org", "created_at": STAMP, **OWNER}, "tok")
    return ds, site


@pytest.fixture
def launches(client, monkeypatch):
    app, _ = client
    calls = []
    monkeypatch.setattr(app.get_store(), "start_load", lambda id, mode: calls.append((id, mode)) or "exec-1")
    return calls


def _load_of(client, options=None, **seed):
    app, c = client
    ds, site = _seed(app, **seed)
    r = c.post(f"/api/datasets/{ds}/loads", json={"ca_id": "ALPHA", "site_id": site, "options": options or {}})
    return app, r


def test_a_model_load_defaults_to_the_data_model(client, launches):
    app, r = _load_of(client)
    assert r.status_code == 201, r.text
    assert r.json()["options"]["scope"] == "datamodel"
    assert app.get_store().get_load(r.json()["id"])["options"]["model_only"] is True
    assert launches


def test_a_model_load_cannot_take_patrols(client, launches):
    _, r = _load_of(client, {"scope": "all"})
    assert r.status_code == 400 and r.json()["code"] == "no_patrols"


def test_a_model_load_drops_the_roster_group(client, launches):
    app, r = _load_of(client, {"roster_group": "Rangers"})
    assert r.status_code == 201, r.text
    assert app.get_store().get_load(r.json()["id"])["options"]["roster_group"] is None


def test_a_model_load_refuses_a_window(client, launches):
    _, r = _load_of(client, {"since": "2026-01-01"})
    assert r.status_code == 400 and r.json()["code"] == "window_without_patrols"


def test_a_model_load_names_its_set_and_category_as_any_load(client, launches):
    from findings import ca_identifier, set_category

    app, r = _load_of(client, {"configurable_model": "abc"})
    assert r.status_code == 201, r.text
    o = app.get_store().get_load(r.json()["id"])["options"]
    assert o["event_type_set"] == "Mobile" and o["event_category"] == set_category("Mobile", "Mobile") == "SMART"
    _, r = _load_of(client)
    assert r.status_code == 201, r.text
    assert app.get_store().get_load(r.json()["id"])["options"]["event_category"] == ca_identifier("ALPHA")


def test_a_backup_load_has_no_model_only_option(client, launches):
    app, r = _load_of(client, kind=None, export={**MODEL_ENTRY, "model_only": False, "patrols": 3})
    assert r.status_code == 201, r.text
    assert "model_only" not in app.get_store().get_load(r.json()["id"])["options"]


# --- a dataset's export files are downloads, never pages ---

SCRIPTED = ('<?xml version="1.0"?><DataModel xmlns="http://www.smartconservationsoftware.org/xml/1.1/datamodel">'
            '<script xmlns="http://www.w3.org/1999/xhtml">fetch("/api/datasets")</script></DataModel>')


def _site_file(app, ds, relpath, text):
    f = app.get_store()._p(ds) / "site" / relpath
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("kind", ["model", None])
def test_an_export_file_is_served_as_a_download(client, kind):
    """The model XML of a model dataset is the uploader's own bytes. Served as a page from the app's
    origin, a script in it would run as whoever opens the link."""
    app, c = client
    ds, _ = _seed(app, kind=kind)
    _site_file(app, ds, "export/ALPHA/datamodel.xml", SCRIPTED)
    r = c.get(f"/d/{ds}/export/ALPHA/datamodel.xml")
    assert r.status_code == 200 and r.text == SCRIPTED   # the bytes are not changed
    assert r.headers["content-disposition"] == 'attachment; filename="datamodel.xml"'
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in r.headers["content-security-policy"]


def test_an_export_file_with_an_odd_name_is_still_a_download(client):
    app, c = client
    ds, _ = _seed(app)
    _site_file(app, ds, 'export/ALPHA/a "b".xml', SCRIPTED)
    r = c.get(f'/d/{ds}/export/ALPHA/a%20%22b%22.xml')
    assert r.status_code == 200 and r.headers["content-disposition"] == "attachment"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_the_browsers_data_files_are_served_as_before(client):
    app, c = client
    ds, _ = _seed(app)
    _site_file(app, ds, "data/meta.json", "[{}]")
    r = c.get(f"/d/{ds}/data/meta.json")
    assert r.status_code == 200 and "content-disposition" not in r.headers


@pytest.mark.parametrize("url", [
    "/d/{ds}/.%2Fexport/ALPHA/datamodel.xml",        # decoded: ./export/...
    "/d/{ds}/%2E%2Fexport/ALPHA/datamodel.xml",
    "/d/{ds}//export/ALPHA/datamodel.xml",
    "/d/{ds}/%5Cexport%5CALPHA%5Cdatamodel.xml",     # backslashes, which the store reads as slashes
    "/d/{ds}/export%2F.%2FALPHA%2Fdatamodel.xml",
    "/d/{ds}/x%2F..%2Fexport/ALPHA/datamodel.xml",   # refused outright: no way out, and no way round
])
def test_no_spelling_of_an_export_path_is_served_as_a_page(client, url):
    """The store reads a path after cleaning it. The download headers must be decided on that same
    cleaned path, or a spelling the store accepts and the check does not serves the file as a page."""
    app, c = client
    ds, _ = _seed(app)
    _site_file(app, ds, "export/ALPHA/datamodel.xml", SCRIPTED)
    r = c.get(url.format(ds=ds))
    if r.status_code == 200:
        assert r.headers.get("content-disposition", "").startswith("attachment"), "served as a page"
        assert r.headers["x-content-type-options"] == "nosniff" and "sandbox" in r.headers["content-security-policy"]
    else:
        assert r.status_code in (400, 404)
