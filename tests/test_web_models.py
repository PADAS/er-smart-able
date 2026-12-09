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
