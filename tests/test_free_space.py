"""The hosted extraction job's disk is its memory. With SMART_ABLE_FREE_SPACE=1 a run deletes what it
has finished reading, the source's files included: the job sets it, because its source is a copy."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from export.bundle import build_patrols
from export.smartdb import SmartDb
from tests.conftest import CA_A, PATROL_1
from tests.test_bundle import MANILA
from tests.test_export_to_csv import _export
from tests.test_job import CA, encrypted

ROOT = Path(__file__).resolve().parents[1]


def _decrypt(tmp_path, **env):
    fs = tmp_path / "filestore" / CA / "patrol" / "p1"
    fs.mkdir(parents=True)
    (fs / "doc.bin").write_bytes(encrypted(b"a document" * 50, CA))
    (fs / "photo.jpg").write_bytes(b"\xff\xd8\xff\xe0 already a jpeg")
    (fs / "tiny").write_bytes(b"short")   # cannot be decrypted
    r = subprocess.run(["bash", str(ROOT / "extract" / "decrypt_filestore.sh"), str(tmp_path / "filestore"), str(tmp_path / "out")],
                       capture_output=True, text=True, env={**os.environ, **env})
    assert "decrypted: 1, copied plaintext: 1, failed: 1" in r.stdout, r.stdout + r.stderr
    out = tmp_path / "out" / CA / "patrol" / "p1"
    assert (out / "doc.bin").read_bytes() == b"a document" * 50 and (out / "photo.jpg").exists()
    return sorted(p.name for p in fs.iterdir())


def test_decrypting_leaves_the_filestore_as_it_was(tmp_path, monkeypatch):
    monkeypatch.delenv("SMART_ABLE_FREE_SPACE", raising=False)
    assert _decrypt(tmp_path) == ["doc.bin", "photo.jpg", "tiny"]


def test_decrypting_to_free_space_deletes_each_file_it_has_written_in_the_clear(tmp_path):
    assert _decrypt(tmp_path, SMART_ABLE_FREE_SPACE="1") == ["tiny"]   # the one that failed is kept


def test_a_bundle_attachment_is_a_link_to_the_decrypted_file_not_a_second_copy(smart_parquet, tmp_path):
    att_root = tmp_path / "site_attachments"
    src = att_root / CA_A / "patrol" / PATROL_1 / "photo1.jpg"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"\xff\xd8\xff a photo")
    out = tmp_path / "bundle"
    build_patrols(SmartDb(smart_parquet), CA_A, MANILA, att_root, out, [])
    (copy,) = list(out.rglob("photo1.jpg"))
    assert copy.read_bytes() == src.read_bytes() and copy.stat().st_ino == src.stat().st_ino


def test_a_bundle_attachment_is_copied_where_it_cannot_be_linked(smart_parquet, tmp_path, monkeypatch):
    att_root = tmp_path / "site_attachments"
    src = att_root / CA_A / "patrol" / PATROL_1 / "photo1.jpg"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"\xff\xd8\xff a photo")

    def refuse(*a, **k):
        raise OSError("Invalid cross-device link")
    monkeypatch.setattr(os, "link", refuse)
    out = tmp_path / "bundle"
    build_patrols(SmartDb(smart_parquet), CA_A, MANILA, att_root, out, [])
    (copy,) = list(out.rglob("photo1.jpg"))
    assert copy.read_bytes() == src.read_bytes() and copy.stat().st_ino != src.stat().st_ino


def test_the_database_engine_keeps_to_the_memory_it_is_given(smart_parquet, monkeypatch):
    monkeypatch.setenv("SMART_ABLE_DUCKDB_MEMORY", "1GB")
    limit = SmartDb(smart_parquet).con.execute("select current_setting('memory_limit')").fetchone()[0]
    assert limit.replace(" ", "") in ("1.0GB", "1GB", "953.6MiB", "953.7MiB"), limit


needs_duckdb = pytest.mark.skipif(shutil.which("duckdb") is None, reason="needs the DuckDB CLI")


def _extract(tmp_path, **env):
    exp = _export(tmp_path, "smart.agency", "\r\n")
    (exp / "conservationarea.dat").write_bytes(b"0123456789abcdef0123456789abcdef\r\n\r\nA place\r\n")
    work = tmp_path / "work"
    e = {k: v for k, v in os.environ.items() if k not in ("SMART_ABLE_FREE_SPACE", "SMART_ABLE_DUCKDB_MEMORY")}
    r = subprocess.run([str(ROOT / "smart-able"), "extract", str(exp)], capture_output=True, text=True,
                       env={**e, "SMART_ABLE_WORK": str(work), **env})
    assert r.returncode == 0, r.stdout + r.stderr
    assert (work / "parquet" / "agency.parquet").exists()
    return exp, work


@needs_duckdb
def test_an_extraction_keeps_its_source_and_its_csv(tmp_path):
    exp, work = _extract(tmp_path)
    assert (exp / "database" / "smart.agency.Agency.dat").exists() and (work / "csv").is_dir()


@needs_duckdb
def test_an_extraction_to_free_space_deletes_the_tables_it_has_converted(tmp_path):
    exp, work = _extract(tmp_path, SMART_ABLE_FREE_SPACE="1", SMART_ABLE_DUCKDB_MEMORY="4GB")
    assert not (exp / "database").exists() and not (work / "csv").exists()
    assert (exp / "conservationarea.dat").exists()   # the job reads the area's uuid from it afterwards


def test_the_hosted_job_asks_the_extraction_to_free_space_and_caps_the_engine(tmp_path, monkeypatch):
    import json

    from tests import test_job as t
    job = t.job
    seen = {}

    def popen(*a, **k):
        seen.update(k["env"])
        return t.FakeProc(["one"])
    site = tmp_path / "out" / "site" / "data"
    site.mkdir(parents=True)
    (site / "meta.json").write_text(json.dumps([{"cas": [], "db_version": "8.1.2"}]))
    monkeypatch.delenv("SMART_ABLE_DUCKDB_MEMORY", raising=False)
    monkeypatch.setenv("JOB_WORK_DIR", str(tmp_path))
    monkeypatch.setenv("JOB_KEEP_WORK", "1")
    monkeypatch.setattr(job, "get_store", lambda: t.FakeStore())
    monkeypatch.setattr(job.subprocess, "Popen", popen)
    monkeypatch.setattr(job.signal, "signal", lambda *a: None)
    assert job.main("d1") == 0
    assert seen["SMART_ABLE_FREE_SPACE"] == "1" and seen["SMART_ABLE_DUCKDB_MEMORY"] == "4GB"


def test_check_reports_a_missing_duckdb_though_the_script_wraps_it(tmp_path):
    """./smart-able defines a function named duckdb, which `command -v` finds also when there is no
    program of that name."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for tool in ("bash", "java", "uv", "openssl", "unzip", "od", "awk", "dirname", "ls"):
        found = shutil.which(tool)
        if found:
            (bin_ / tool).symlink_to(found)
    r = subprocess.run([shutil.which("bash"), str(ROOT / "smart-able"), "check"], capture_output=True, text=True,
                       env={"PATH": str(bin_), "HOME": str(tmp_path)})
    found = {line.split()[0]: line.split()[1] for line in r.stdout.splitlines() if len(line.split()) == 2}
    assert "missing" in found["duckdb"] and "all required tools found" not in r.stdout, r.stdout + r.stderr
    assert found["openssl"] == str(bin_ / "openssl"), r.stdout
