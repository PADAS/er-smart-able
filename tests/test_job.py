# tests/test_job.py — the extraction job's run loop, with the store and the child process faked
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
import job  # noqa: E402


class FakeStore:
    def __init__(self, fail_live=False):
        self.doc, self.fail_live, self.live_attempts = {"source_name": "b.zip"}, fail_live, 0

    def get(self, id):
        return self.doc

    def update(self, id, **fields):
        if set(fields) == {"log_tail"}:  # the periodic live-log write
            self.live_attempts += 1
            if self.fail_live:
                raise RuntimeError("firestore unavailable")
        self.doc.update(fields)

    def fetch_upload(self, id, name, dest):
        return dest / name

    def open_upload(self, id, name):   # not a zip: the job falls back to fetching it whole
        import io
        return io.BytesIO(b"not a zip")

    def put_site(self, id, site):
        self.doc["site_published"] = True

    def put_export(self, id, export_dir):
        pass

    def list_site_files(self, id, under):   # no incident file stored
        return set()

    def fetch_site_file(self, id, rel, dest):
        return None

    def delete_site_file(self, id, rel):
        pass


class FakeProc:
    def __init__(self, lines, rc=0, raise_after=None):
        self.lines, self.rc, self.raise_after = lines, rc, raise_after
        self.running, self.terminated = True, False

    @property
    def stdout(self):
        for i, line in enumerate(self.lines):
            if self.raise_after is not None and i == self.raise_after:
                raise OSError("pipe broke")
            yield line + "\n"

    def wait(self, timeout=None):
        self.running = False
        return self.rc

    def poll(self):
        return None if self.running else self.rc

    def terminate(self):
        self.terminated = True


@pytest.fixture
def run(tmp_path, monkeypatch):
    def go(store, proc, every=0, popen=None):
        site = tmp_path / "out" / "site" / "data"
        site.mkdir(parents=True)
        (site / "meta.json").write_text(json.dumps([{"cas": [{"id": "050500", "n": "Albay"}], "db_version": "7.5.4", "patrols": 3}]))
        monkeypatch.setenv("JOB_WORK_DIR", str(tmp_path))
        monkeypatch.setenv("JOB_KEEP_WORK", "1")
        monkeypatch.setattr(job, "get_store", lambda: store)
        monkeypatch.setattr(job, "LIVE_TAIL_EVERY", every)
        monkeypatch.setattr(job.subprocess, "Popen", popen or (lambda *a, **k: proc))
        monkeypatch.setattr(job.signal, "signal", lambda *a: None)   # the handler is the real job's, not the test runner's
        return job.main("d1")
    return go


def test_the_running_job_publishes_its_log_as_it_goes(run):
    store = FakeStore()
    assert run(store, FakeProc(["one", "two"])) == 0
    assert store.live_attempts == 2 and store.doc["status"] == "ready" and store.doc["log_tail"] == "one\ntwo"
    assert store.doc["started_at"] and store.doc["finished_at"] >= store.doc["started_at"]


def test_a_failed_live_log_write_does_not_fail_the_extraction(run, capsys):
    store, proc = FakeStore(fail_live=True), FakeProc(["one", "two", "three"])
    assert run(store, proc) == 0
    assert store.live_attempts >= 3, "each interval tries again"
    assert store.doc["status"] == "ready" and store.doc["site_published"] and store.doc["log_tail"] == "one\ntwo\nthree"
    assert not proc.terminated
    assert "live log not published" in capsys.readouterr().err


def test_an_abandoned_run_stops_the_whole_process_tree_before_the_work_goes(run):
    """smart-able is a wrapper: what it started must be gone too, not only the wrapper."""
    import os
    import subprocess
    import time
    real = subprocess.Popen(["bash", "-c", "sleep 300 & echo $!; wait"], stdout=subprocess.PIPE, text=True, start_new_session=True)
    seen = {}

    class MidRunFailure:   # the real process, with an output stream that breaks after the first line
        pid, wait, poll = real.pid, real.wait, real.poll

        @property
        def stdout(self):
            seen["grandchild"] = int(real.stdout.readline())
            yield "started\n"
            raise OSError("pipe broke")

    store = FakeStore()
    try:
        with pytest.raises(OSError):
            run(store, MidRunFailure())
        assert real.poll() is not None, "the wrapper was stopped and reaped"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.kill(seen["grandchild"], 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            pytest.fail("what the wrapper started outlived the cleanup")
    finally:
        for pid in (seen.get("grandchild"), real.pid):
            try:
                os.kill(pid, 9)
            except (ProcessLookupError, TypeError):
                pass
    assert store.doc["status"] == "failed" and "pipe broke" in store.doc["error"] and store.doc["finished_at"]


def test_the_extract_runs_in_its_own_process_group(run, monkeypatch):
    store, kwargs = FakeStore(), {}
    proc = FakeProc(["one"])
    assert run(store, proc, popen=lambda *a, **k: kwargs.update(k) or proc) == 0
    assert kwargs.get("start_new_session") is True


def test_the_tail_drops_row_counts_before_taking_the_last_lines():
    lines = ["step one"] + [f"table_{i}: {i} rows" for i in range(80)]
    assert job.tail_of(lines) == "step one", "a long run of counts does not empty the live log"
    assert job.tail_of([f"l{i}" for i in range(100)]).split("\n") == [f"l{i}" for i in range(40, 100)]


def test_lines_before_a_quiet_stretch_are_published_without_waiting_for_the_next(run, monkeypatch):
    import threading
    gate, store = threading.Event(), FakeStore()

    class QuietProc(FakeProc):
        @property
        def stdout(self):
            yield "one\n"
            yield "two\n"   # lands within the interval of "one": due only once the child has gone quiet
            assert gate.wait(5), "the live log was not published while the child was quiet"
            yield "three\n"

    update = store.update

    def watching(id, **fields):
        update(id, **fields)
        if fields.get("log_tail") == "one\ntwo":
            gate.set()

    store.update = watching
    assert run(store, QuietProc([]), every=0.1) == 0
    assert store.doc["log_tail"] == "one\ntwo\nthree"


# ---- a backup is unpacked from storage, and only the files the extraction reads
def backup_zip(path, layout):
    import zipfile
    with zipfile.ZipFile(path, "w") as z:
        for name, body in layout.items():
            z.writestr(name, body)
    return path


CA = "c4f7afbfe5a146f3ac36f65d52117fc8"
BACKUP = {
    "smartdb/service.properties": b"x", "smartdb/seg0/c10.dat": b"db", "smartdb/log/log1.dat": b"log",
    f"filestore/{CA}/patrol/p1/wp/photo.jpeg": b"patrol photo",
    f"filestore/{CA}/intelligence2/attachments/a/doc.pdf": b"profile doc",
    f"filestore/{CA}/incidents/i1/big.jpeg": b"I" * 5000, f"filestore/{CA}/reports/r.rptdesign": b"R" * 300,
    f"filestore/{CA}/maps/m.png": b"M" * 200,
}


def files_under(d):
    return sorted(p.relative_to(d).as_posix() for p in Path(d).rglob("*") if p.is_file())


def test_only_the_files_the_extraction_reads_are_unpacked(tmp_path):
    z = backup_zip(tmp_path / "b.zip", BACKUP)
    with open(z, "rb") as f:
        took, left, left_bytes = job.unpack_read(f, tmp_path / "out")
    assert (took, left, left_bytes) == (5, 3, 5500)
    assert files_under(tmp_path / "out") == sorted(k for k in BACKUP if "/incidents/" not in k and "/reports/" not in k and "/maps/" not in k)
    assert (tmp_path / "out" / "filestore" / CA / "patrol/p1/wp/photo.jpeg").read_bytes() == b"patrol photo"


def test_a_conservation_area_export_keeps_its_tables_and_its_patrol_attachments(tmp_path):
    """An export's filestore has no conservation area level: patrol/ sits at its top."""
    layout = {"ca/conservationarea.dat": b"x", "ca/database/smart.patrol.csv": b"t", "ca/filestore/patrol/p/x.jpg": b"p",
              "ca/filestore/incidents/i.jpg": b"i", "ca/filestore/intelligence2/attachments/a.pdf": b"a"}
    with open(backup_zip(tmp_path / "e.zip", layout), "rb") as f:
        assert job.unpack_read(f, tmp_path / "out")[:2] == (4, 1)
    assert "ca/filestore/incidents/i.jpg" not in files_under(tmp_path / "out")


def test_what_is_unpacked_of_the_filestore_is_what_the_decrypt_step_looks_for(tmp_path):
    """extract/decrypt_filestore.sh finds files by two -path patterns; a file it would find must be unpacked."""
    import re
    sh = (ROOT / "extract" / "decrypt_filestore.sh").read_text()
    # each pattern's folder; the incidents' ends "*/*": a file straight under incidents/ is no incident's
    assert tuple(re.findall(r'-path "\*(/[^"*]*/)\*', sh)) == job.FILESTORE_READ + job.FILESTORE_STORED
    assert '-path "*/incidents/*/*"' in sh
    assert job.is_read("smartdb/seg0/patrol.dat") and job.is_read("a file named filestore") and job.is_read("x/filestore")
    assert not job.is_read("filestore/ca/patrolling/x.jpg") and not job.is_read("filestore/ca/intelligence2/other/x")
    assert job.is_read("data/filestore/ca/patrol/x") and job.is_read("filestore/patrol/x")


def test_a_file_named_to_land_outside_the_folder_stays_inside_it(tmp_path):
    with open(backup_zip(tmp_path / "b.zip", {"../../escaped.txt": b"x", "/abs.txt": b"y", "smartdb/a": b"z"}), "rb") as f:
        job.unpack_read(f, tmp_path / "out" / "in")
    assert not (tmp_path / "escaped.txt").exists() and not (tmp_path / "out" / "escaped.txt").exists()
    assert all((tmp_path / "out" / "in") in p.parents for p in (tmp_path / "out").rglob("*") if p.is_file())


class ZipStore(FakeStore):
    def __init__(self, path, **doc):
        super().__init__(); self.path, self.fetched = path, []; self.doc.update(doc)

    def open_upload(self, id, name):
        self.opened = name
        return open(self.path, "rb")

    def fetch_upload(self, id, name, dest):
        self.fetched.append(name)
        return dest / name


def test_the_job_unpacks_a_zip_in_place_under_the_name_it_was_uploaded_by(tmp_path, capsys):
    store = ZipStore(backup_zip(tmp_path / "stored.zip", BACKUP), source_name="SMART backup.zip", source_object="ef96d382-SMART backup.zip")
    src = job.fetch_source(store, "d1", store.doc, tmp_path / "in")
    assert src == tmp_path / "in" / "SMART backup.zip" and src.is_dir(), "the export's manifest names its source by this"
    assert store.opened == "ef96d382-SMART backup.zip" and store.fetched == [], "read where it is stored, and not copied whole"
    assert (src / "smartdb" / "service.properties").is_file() and not (src / "filestore" / CA / "incidents").exists()
    said = capsys.readouterr().out
    assert "unpacked 5 files" in said and "left 3 files (0.0 GB)" in said and "not migrated" in said


def test_a_file_that_is_not_a_zip_is_fetched_as_it_is_for_the_extraction_to_refuse(tmp_path):
    notzip = tmp_path / "x.zip"; notzip.write_bytes(b"junk")
    store = ZipStore(notzip, source_name="x.zip")
    assert job.fetch_source(store, "d1", store.doc, tmp_path / "in") == tmp_path / "in" / "x.zip" and store.fetched == ["x.zip"]
    bak = ZipStore(notzip, source_name="x.bak")
    job.fetch_source(bak, "d1", bak.doc, tmp_path / "in")
    assert bak.fetched == ["x.bak"] and not hasattr(bak, "opened")


# ---- incident attachments: read from the zip one at a time, decrypted and stored
def encrypted(plain: bytes, ca: str, iv: bytes = b"0123456789abcdef") -> bytes:
    """A file as SMART stores it: the IV, then AES-128-CBC under the conservation area's uuid."""
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    p = padding.PKCS7(128).padder()
    e = Cipher(algorithms.AES(bytes.fromhex(ca)), modes.CBC(iv)).encryptor()
    return iv + e.update(p.update(plain) + p.finalize()) + e.finalize()


def test_an_attachment_is_decrypted_as_the_script_decrypts_it(tmp_path):
    """The job's own rule against extract/decrypt_filestore.sh, which uses openssl, on the same files."""
    import subprocess
    secret = b"a document, not an image" * 50
    fs = tmp_path / "filestore" / CA / "incidents" / "w1"
    fs.mkdir(parents=True)
    (fs / "doc.bin").write_bytes(encrypted(secret, CA))
    (fs / "photo.jpg").write_bytes(b"\xff\xd8\xff\xe0 already a jpeg")
    (fs / "tiny").write_bytes(b"short")
    subprocess.run(["bash", str(ROOT / "extract" / "decrypt_filestore.sh"), str(tmp_path / "filestore"), str(tmp_path / "out")], check=True, capture_output=True)
    for name in ("doc.bin", "photo.jpg"):
        assert job.decrypt_attachment((fs / name).read_bytes(), CA) == (tmp_path / "out" / CA / "incidents" / "w1" / name).read_bytes()
    assert job.decrypt_attachment((fs / "doc.bin").read_bytes(), CA) == secret
    assert job.decrypt_attachment(b"short", CA) is None and not (tmp_path / "out" / CA / "incidents" / "w1" / "tiny").exists()
    assert job.decrypt_attachment(encrypted(secret, CA), "0" * 32) != secret, "another area's key does not open it"
    assert job.decrypt_attachment(encrypted(secret, CA)[:-3], CA) is None and job.decrypt_attachment(encrypted(secret, CA), "not-a-uuid") is None


def test_which_files_are_an_incidents(tmp_path):
    assert job.incident_file(f"filestore/{CA}/incidents/w1/a.jpg") == (CA, "incidents/w1/a.jpg")
    assert job.incident_file(f"data/filestore/{CA.upper()}/incidents/w1/sub/a.jpg") == (CA, "incidents/w1/sub/a.jpg")
    assert job.incident_file(f"filestore/{CA}/patrol/p/a.jpg") is None and job.incident_file("smartdb/incidents/x") is None
    assert job.incident_file(f"filestore/{CA}/incidents/../../x") is None and job.incident_file("filestore/notauuid/incidents/w/a") is None
    # an export has no conservation area level: whose it is comes from conservationarea.dat
    assert job.incident_file("ca/filestore/incidents/w1/a.jpg") is None
    assert job.incident_file("ca/filestore/incidents/w1/a.jpg", CA) == (CA, "incidents/w1/a.jpg")
    # SMART's report template sits beside the incidents' folders: no incident's file, so not stored and not a failure
    assert job.incident_file(f"filestore/{CA}/incidents/incidentTemplate.rptdesign") is None
    assert job.incident_file("ca/filestore/incidents/incidentTemplate.rptdesign", CA) is None
    (tmp_path / "x").mkdir(); (tmp_path / "x" / "conservationarea.dat").write_text(CA + "\r\nline 2\r\nName\r\n")
    assert job.export_ca_uuid(tmp_path) == CA and job.export_ca_uuid(tmp_path / "x" / "none") is None


class SiteStore(ZipStore):
    def __init__(self, path, **doc):
        super().__init__(path, **doc); self.site = {}; self.opens = 0; self.puts = []

    def open_upload(self, id, name):
        self.opens += 1
        return open(self.path, "rb")

    def put_site_file(self, id, rel, data):
        self.site[rel] = data; self.puts.append(rel)

    def list_site_files(self, id, under):
        return {rel for rel in self.site if rel.startswith(under + "/")}

    def delete_site_file(self, id, rel):
        self.site.pop(rel, None)

    def fetch_site_file(self, id, rel, dest):
        if rel not in self.site:
            return None
        dest.write_bytes(self.site[rel])
        return dest

    def files(self):   # what is stored, the job's own list of it apart
        return {rel: data for rel, data in self.site.items() if rel != job.INCIDENT_FILES_INDEX}


def test_incident_attachments_are_stored_in_the_clear_where_the_filestore_has_them(tmp_path):
    layout = dict(BACKUP)
    layout[f"filestore/{CA}/incidents/i1/big.jpeg"] = encrypted(b"\xff\xd8\xff the photo", CA)
    layout[f"filestore/{CA}/incidents/i1/ct_photo_0.png"] = b"\x89PNG\r\n\x1a\n plain already"
    layout[f"filestore/{CA}/incidents/i2/broken.bin"] = b"x" * 40   # not a whole number of blocks after the IV
    layout[f"filestore/{CA}/incidents/incidentTemplate.rptdesign"] = b"<report/>"   # SMART's own, beside the folders: left alone
    store = SiteStore(backup_zip(tmp_path / "b.zip", layout))
    said = []
    counts = job.store_incident_files(store, "d1", "b.zip", say=lambda line, **_: said.append(line))
    assert store.files() == {f"attachments/{CA}/incidents/i1/big.jpeg": b"\xff\xd8\xff the photo",
                          f"attachments/{CA}/incidents/i1/ct_photo_0.png": b"\x89PNG\r\n\x1a\n plain already"}
    assert counts["stored"] == 2 and counts["failed"] == 1 and counts["bytes"] == len(b"\xff\xd8\xff the photo") + len(b"\x89PNG\r\n\x1a\n plain already")
    assert any("FAILED to decrypt" in s and "broken.bin" in s for s in said) and "stored: 2" in said[-1]
    # and they are the files the unpacking left: between the two, each is handled once
    with open(tmp_path / "b.zip", "rb") as f:
        job.unpack_read(f, tmp_path / "out")
    assert not (tmp_path / "out" / "filestore" / CA / "incidents").exists()


def test_a_backup_with_no_incident_files_stores_none(tmp_path):
    layout = {k: v for k, v in BACKUP.items() if "/incidents/" not in k}
    store = SiteStore(backup_zip(tmp_path / "b.zip", layout))
    assert job.store_incident_files(store, "d1", "b.zip", say=lambda *a, **k: None) == {"stored": 0, "failed": 0, "bytes": 0, "kept": 0, "removed": 0}
    assert store.site == {}, "and no list of them either"
    notzip = tmp_path / "x.zip"; notzip.write_bytes(b"junk")
    assert job.store_incident_files(SiteStore(notzip), "d1", "x.zip") == {}


# ---- a re-extraction keeps the incident files it already stored
PHOTO, FORM = f"attachments/{CA}/incidents/i1/big.jpeg", f"attachments/{CA}/incidents/i2/form.pdf"


def _incident_backup(tmp_path, name="b.zip", **files):
    layout = {k: v for k, v in BACKUP.items() if "/incidents/" not in k}
    layout.update({f"filestore/{CA}/incidents/{rel}": data for rel, data in files.items()})
    return backup_zip(tmp_path / name, layout)


def _quiet(*a, **k):
    pass


def test_a_second_extraction_of_the_same_backup_stores_no_incident_file_again(tmp_path):
    files = {"i1/big.jpeg": encrypted(b"\xff\xd8\xff the photo", CA), "i2/form.pdf": encrypted(b"%PDF-1.4 the form", CA)}
    store = SiteStore(_incident_backup(tmp_path, **files))
    assert job.store_incident_files(store, "d1", "b.zip", say=_quiet)["stored"] == 2
    store.puts.clear(); said = []
    counts = job.store_incident_files(store, "d1", "b.zip", say=lambda line, **_: said.append(line))
    assert (counts["stored"], counts["kept"], counts["removed"], counts["failed"]) == (0, 2, 0, 0)
    assert [rel for rel in store.puts if rel != job.INCIDENT_FILES_INDEX] == [] and "kept: 2" in said[-1]
    assert store.files() == {PHOTO: b"\xff\xd8\xff the photo", FORM: b"%PDF-1.4 the form"}


def test_another_backup_replaces_the_files_that_differ_and_removes_the_ones_it_lacks(tmp_path):
    photo = encrypted(b"\xff\xd8\xff the photo", CA)
    store = SiteStore(_incident_backup(tmp_path, **{"i1/big.jpeg": photo, "i2/form.pdf": encrypted(b"%PDF-1.4 the form", CA), "i3/gone.png": b"\x89PNG\r\n\x1a\n gone"}))
    job.store_incident_files(store, "d1", "b.zip", say=_quiet)
    # uploaded again: the photo as it was, the form changed, one incident's file gone, one new
    store.path = _incident_backup(tmp_path, "c.zip", **{"i1/big.jpeg": photo, "i2/form.pdf": encrypted(b"%PDF-1.4 the form, signed", CA), "i4/new.png": b"\x89PNG\r\n\x1a\n new"})
    store.puts.clear()
    counts = job.store_incident_files(store, "d1", "c.zip", say=_quiet)
    assert (counts["stored"], counts["kept"], counts["removed"]) == (2, 1, 1)
    assert sorted(rel for rel in store.puts if rel != job.INCIDENT_FILES_INDEX) == [FORM, f"attachments/{CA}/incidents/i4/new.png"]
    assert store.files() == {PHOTO: b"\xff\xd8\xff the photo", FORM: b"%PDF-1.4 the form, signed", f"attachments/{CA}/incidents/i4/new.png": b"\x89PNG\r\n\x1a\n new"}
    # and a backup with no incident files at all leaves none stored
    store.path = _incident_backup(tmp_path, "d.zip")
    assert job.store_incident_files(store, "d1", "d.zip", say=_quiet)["removed"] == 3 and store.files() == {}


def test_a_stored_file_the_list_does_not_vouch_for_is_stored_again(tmp_path):
    files = {"i1/big.jpeg": encrypted(b"\xff\xd8\xff the photo", CA)}
    store = SiteStore(_incident_backup(tmp_path, **files))
    job.store_incident_files(store, "d1", "b.zip", say=_quiet)
    for spoil in (lambda: store.site.pop(job.INCIDENT_FILES_INDEX),                      # stored before the list was kept
                  lambda: store.site.__setitem__(job.INCIDENT_FILES_INDEX, b"not json"),
                  lambda: store.site.__setitem__(job.INCIDENT_FILES_INDEX, json.dumps({"rule": job.INCIDENT_FILES_RULE + 1, "files": json.loads(store.site[job.INCIDENT_FILES_INDEX])["files"]}).encode())):
        spoil(); store.site[PHOTO] = b"something else"
        assert job.store_incident_files(store, "d1", "b.zip", say=_quiet)["stored"] == 1 and store.site[PHOTO] == b"\xff\xd8\xff the photo"
    # a file that was stored and is gone from storage is stored again too
    del store.site[PHOTO]
    assert job.store_incident_files(store, "d1", "b.zip", say=_quiet)["stored"] == 1


def test_a_job_that_dies_part_way_leaves_a_list_of_only_what_it_finished(tmp_path, monkeypatch):
    """The list is cut down to the kept files before any is written over, so a file half replaced is not vouched for."""
    photo = encrypted(b"\xff\xd8\xff the photo", CA)
    store = SiteStore(_incident_backup(tmp_path, **{"i1/big.jpeg": photo, "i2/form.pdf": encrypted(b"%PDF-1.4 the form", CA)}))
    job.store_incident_files(store, "d1", "b.zip", say=_quiet)
    store.path = _incident_backup(tmp_path, "c.zip", **{"i1/big.jpeg": photo, "i2/form.pdf": encrypted(b"%PDF-1.4 the form, signed", CA)})
    real = store.put_site_file

    def dies(id, rel, data):
        if rel == FORM:
            store.site[rel] = b"half"; raise RuntimeError("the job was killed")
        real(id, rel, data)
    monkeypatch.setattr(store, "put_site_file", dies)
    with pytest.raises(RuntimeError):
        job.store_incident_files(store, "d1", "c.zip", say=_quiet)
    assert list(json.loads(store.site[job.INCIDENT_FILES_INDEX])["files"]) == [PHOTO]
    monkeypatch.undo()
    assert job.store_incident_files(store, "d1", "c.zip", say=_quiet)["stored"] == 1 and store.site[FORM] == b"%PDF-1.4 the form, signed"


# ---- review of PR 59
def test_an_export_whose_filestore_has_nothing_to_unpack_is_still_extracted(tmp_path):
    """Its filestore folder is then not there at all, and ./smart-able must take that as no attachments."""
    import re
    import shutil
    import subprocess
    layout = {"ca/conservationarea.dat": b"x", "ca/database/smart.patrol.csv": b"t", "ca/filestore/incidents/w/i.jpg": b"i", "ca/filestore/maps/m.png": b"m"}
    with open(backup_zip(tmp_path / "e.zip", layout), "rb") as f:
        assert job.unpack_read(f, tmp_path / "out")[:2] == (2, 2)
    assert not (tmp_path / "out" / "ca" / "filestore").exists()
    script = (ROOT / "smart-able").read_text()
    declared = re.search(r"^  local db exp (fs\S*) input", script, re.M)
    assert declared and declared.group(1) == "fs=", "fs has a value from the start"
    # the lines that read it, under the shell option the script runs with, in every bash here
    body = 'set -euo pipefail; f() { local db exp fs= input ca_uuid=; exp=$1; [ -d "$exp/filestore" ] && fs=$exp/filestore; echo "filestore: ${fs:-none}"; if [ -n "$fs" ]; then echo decrypt; fi; }; f "$1"'
    for sh in {shutil.which("bash"), "/opt/homebrew/bin/bash", "/usr/local/bin/bash"}:
        if sh and Path(sh).exists():
            r = subprocess.run([sh, "-c", body, "x", str(tmp_path / "out" / "ca")], capture_output=True, text=True)
            assert r.returncode == 0 and r.stdout.strip() == "filestore: none", (sh, r.stderr)


# ---- review of PR 60
def test_an_encrypted_file_whose_iv_begins_as_an_image_does_is_still_decrypted(tmp_path):
    """The first bytes of an encrypted file are its IV. Two of them told plaintext before, which about
    one encrypted file in 16,000 meets: it was stored as it was, unreadable, and counted as stored."""
    import subprocess
    photo, doc = b"\xff\xd8\xff\xe0 a real photograph" * 20, b"%PDF-1.7 a claim form" * 20
    fs = tmp_path / "filestore" / CA / "incidents" / "w1"
    fs.mkdir(parents=True)
    cases = {}
    for n, iv_head in enumerate((b"\xff\xd8", b"\x89\x50", b"\x25\x50", b"\x47\x49", b"\xff\xd8\xff")):   # the two-byte tests, and a whole JPEG start
        iv = iv_head + bytes(range(16 - len(iv_head)))
        for kind, plain in (("photo", photo), ("doc", doc)):
            name = f"{kind}{n}.bin"
            (fs / name).write_bytes(encrypted(plain, CA, iv))
            cases[name] = plain
    for name, plain in cases.items():
        assert job.decrypt_attachment((fs / name).read_bytes(), CA) == plain, name
    # the script too, for the patrol and Profiles attachments it decrypts: all but the IV that is a whole JPEG start
    subprocess.run(["bash", str(ROOT / "extract" / "decrypt_filestore.sh"), str(tmp_path / "filestore"), str(tmp_path / "out")], check=True, capture_output=True)
    for name, plain in cases.items():
        if not name.endswith("4.bin"):
            assert (tmp_path / "out" / CA / "incidents" / "w1" / name).read_bytes() == plain, name
    # and a file that is what it begins as stays as it is
    for plain in (photo, doc, b"\x89PNG\r\n\x1a\n" + b"x" * 40, b"GIF89a" + b"y" * 58):
        assert job.decrypt_attachment(plain, CA) == plain
    assert job.decrypt_attachment(b"\xff\xd8 two bytes are not enough" + b"z" * 13, CA) is None, "not an image, and not a whole number of blocks"


# --- a model dataset: model files read and written out, with no extraction ---

DM = ('<DataModel xmlns="http://www.smartconservationsoftware.org/xml/1.1/datamodel"><languages><languages code="en"/></languages>'
      '<attributes><attribute key="armed" isrequired="false" type="BOOLEAN"/></attributes>'
      '<categories><category key="threats" ismultiple="false" isactive="true"/></categories></DataModel>')


class UploadedZipStore(FakeStore):
    """The fake store, holding a real zip as the upload and listing what is published."""

    def __init__(self, tmp_path, files, doc):
        super().__init__()
        import zipfile
        self.zip = tmp_path / "stored.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            for n, d in files.items():
                z.writestr(n, d)
        self.doc = {"source_name": "m.zip", **doc}
        self.site, self.export = [], []

    def open_upload(self, id, name):
        return open(self.zip, "rb")

    def fetch_upload(self, id, name, dest):
        import shutil
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.zip, dest / name)
        return dest / name

    def put_site(self, id, site):
        self.site = sorted(p.relative_to(site).as_posix() for p in Path(site).rglob("*") if p.is_file())

    def put_export(self, id, export_dir):
        self.export = sorted(p.relative_to(export_dir).as_posix() for p in Path(export_dir).rglob("*") if p.is_file())


def no_popen(*a, **k):
    raise AssertionError("the extraction script was started")


def test_a_model_dataset_is_taken_in_without_the_script(run, tmp_path):
    store = UploadedZipStore(tmp_path, {"dm.xml": DM, "__MACOSX/._dm.xml": "x"}, {"kind": "model", "ca_id": "ALPHA"})
    assert run(store, None, popen=no_popen) == 0
    assert store.doc["status"] == "ready" and store.doc["db_version"] is None
    assert store.doc["export"][0]["model_only"] is True
    assert "categories" in store.doc["counts"] and "patrols" not in store.doc["counts"]
    assert "data/meta.json" in store.site and "export/ALPHA/datamodel.xml" in store.site
    assert "ALPHA/datamodel.xml" in store.export


def test_a_refused_model_upload_fails_with_its_message(run, tmp_path):
    store = UploadedZipStore(tmp_path, {"a.xml": DM, "b.xml": DM}, {"kind": "model", "ca_id": "ALPHA"})
    assert run(store, None, popen=no_popen) != 0
    assert store.doc["status"] == "failed" and "more than one data model" in store.doc["error"]
    assert store.site == [] and store.export == []


def test_a_backup_uploaded_to_a_model_dataset_fails_with_what_to_do(run, tmp_path):
    store = UploadedZipStore(tmp_path, {"service.properties": "x", "seg0/x": "x", "dm.xml": DM}, {"kind": "model", "ca_id": "ALPHA"})
    assert run(store, None, popen=no_popen) != 0
    assert store.doc["status"] == "failed" and store.doc["error"].endswith("Upload it as a backup, in a new dataset.")


def test_model_files_uploaded_as_a_backup_fail_with_what_to_do(run, tmp_path):
    store = UploadedZipStore(tmp_path, {"dm.xml": DM}, {})
    assert run(store, None, popen=no_popen) != 0
    assert store.doc["status"] == "failed"
    assert store.doc["error"] == "These are data model files. Upload them as data model files, in a new dataset."


def test_a_real_backup_is_not_stopped_by_that_check(run, tmp_path):
    store = UploadedZipStore(tmp_path, {"service.properties": "x", "seg0/x": "x", "notes.xml": "<a/>"}, {})
    assert run(store, FakeProc(["ok"])) == 0
    assert store.doc["status"] == "ready"


def test_the_log_names_ignored_files(run, tmp_path):
    store = UploadedZipStore(tmp_path, {"dm.xml": DM, "readme.txt": "hi"}, {"kind": "model", "ca_id": "ALPHA"})
    assert run(store, None, popen=no_popen) == 0
    assert "readme.txt" in store.doc["log_tail"]


def test_a_zip_of_unrelated_xml_uploaded_as_a_backup_is_not_stopped_by_the_check(run, tmp_path):
    store = UploadedZipStore(tmp_path, {"pom.xml": "<project/>"}, {})
    assert run(store, FakeProc(["ok"])) == 0
    assert store.doc["status"] == "ready"


@pytest.mark.parametrize("bad", [
    b'<?xml version="1.0" encoding="no-such-enc"?><a/>',
    '<?xml version="1.0" encoding="Shift_JIS"?><a/>'.encode("shift_jis"),
])
def test_a_zip_of_an_unreadable_xml_without_kind_goes_on_to_the_extraction(run, tmp_path, bad):
    store = UploadedZipStore(tmp_path, {"x.xml": bad}, {})
    started = []

    def popen(*a, **k):
        started.append(a)
        return FakeProc(["ok"])
    assert run(store, None, popen=popen) == 0
    assert started, "the existing extraction was started"
    assert store.doc["status"] == "ready"


# --- a model dataset's upload is read where it is stored ---

class NoDownloadStore(UploadedZipStore):
    """A store whose upload cannot be copied whole: a zip sent as model files may be a backup of many GB."""

    def fetch_upload(self, id, name, dest):
        raise AssertionError("the upload was downloaded whole")


def test_a_model_dataset_is_read_from_storage_without_a_copy(run, tmp_path):
    store = NoDownloadStore(tmp_path, {"dm.xml": DM}, {"kind": "model", "ca_id": "ALPHA"})
    assert run(store, None, popen=no_popen) == 0
    assert store.doc["status"] == "ready"


def test_a_backup_sent_as_model_files_is_refused_without_a_copy(run, tmp_path):
    store = NoDownloadStore(tmp_path, {"service.properties": "x", "seg0/x": "x" * 100000}, {"kind": "model", "ca_id": "ALPHA"})
    assert run(store, None, popen=no_popen) != 0
    assert store.doc["status"] == "failed" and store.doc["error"].endswith("Upload it as a backup, in a new dataset.")


def test_an_upload_that_is_no_zip_is_refused_without_a_copy(run, tmp_path):
    store = NoDownloadStore(tmp_path, {"dm.xml": DM}, {"kind": "model", "ca_id": "ALPHA"})
    store.zip.write_bytes(b"not a zip at all")
    assert run(store, None, popen=no_popen) != 0
    assert store.doc["status"] == "failed" and "not a readable zip" in store.doc["error"]
