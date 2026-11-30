"""The extraction job: fetch a dataset's uploaded backup, run ./smart-able all
on it, publish the resulting site, and record the outcome on the dataset.

Runs as a Cloud Run Job (DATASET_ID in the environment) or, with
BACKEND=local, as a subprocess started by the service. Everything it needs
is the smart-able checkout it sits in: Java, DuckDB, OpenSSL, unzip and uv
must be on PATH (see web/Dockerfile.job).

Usage: job.py [dataset_id]
"""
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from store import ROOT, get_store, now, upload_object  # noqa: E402


def describe_export(export_dir: Path) -> list:
    """One entry per conservation area that has a bundle, from its manifest
    and datamodel.json: what the load form needs to offer."""
    out = []
    for manifest_path in sorted(Path(export_dir).glob("*/bundle/manifest.json")):
        ca_dir = manifest_path.parent.parent
        m = json.loads(manifest_path.read_text())
        dmj = json.loads((ca_dir / "datamodel.json").read_text()) if (ca_dir / "datamodel.json").is_file() else {}
        ca = m.get("conservation_area", {})
        out.append({"ca_id": ca.get("id"), "dir": ca_dir.name, "name": ca.get("name"),
                    "languages": [l["code"] for l in m.get("languages", [])],
                    "default_language": m.get("default_language"),
                    "configurable_models": [{"uuid": c.get("uuid"), "label": c.get("label")}
                                            for c in dmj.get("configurable_models", [])],
                    "patrols": (m.get("counts") or {}).get("patrols", 0),
                    "timezone": (m.get("timezone") or {}).get("name")})
    return out


LIVE_TAIL_EVERY = 2.0  # seconds between the running job's log_tail writes


def tail_of(log_lines: list) -> str:
    """The last 60 lines that are not per-table row counts (dropped first, so a long run of counts never empties the tail)."""
    return "\n".join([l for l in log_lines if not l.strip().endswith(" rows")][-60:])


def stop_tree(proc, grace: float = 30.0):
    """Stop the extract and everything it started. `smart-able` is a Bash wrapper around Java, DuckDB
    and Python: stopping only the wrapper leaves those running in the work folder. It was started as
    the leader of its own process group, so the group is the tree: TERM it, give it `grace` seconds,
    KILL what is left, and reap the wrapper."""
    def group(sig) -> bool:   # False once the group has no member left
        try:
            os.killpg(proc.pid, sig)
            return True
        except (ProcessLookupError, PermissionError):
            return False

    group(signal.SIGTERM)
    deadline = time.monotonic() + grace
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    while group(0) and time.monotonic() < deadline:
        time.sleep(0.1)
    group(signal.SIGKILL)
    proc.wait()


# What of a backup's filestore the extraction reads: the same two places extract/decrypt_filestore.sh
# looks in (a test keeps the two the same). The rest of it (incident attachments, reports, maps) is not
# migrated, and can be most of a backup: one of 19.9 GB held 0.1 GB of database and 19.8 GB of incident photos.
FILESTORE_READ = ("/patrol/", "/intelligence2/attachments/")


def is_read(member: str) -> bool:
    """Whether the extraction reads this file of a backup: all of it but the filestore, and of the
    filestore the attachments it decrypts."""
    parts = member.split("/")
    if "filestore" not in parts[:-1]:
        return True
    rest = "/" + "/".join(parts[parts.index("filestore") + 1:])
    return any(place in rest for place in FILESTORE_READ)


def unpack_read(f, dest: Path) -> tuple:
    """Unpack from the zip open at f the files the extraction reads, into dest. The zip is read in
    place: only those files' bytes are fetched, so a backup far larger than this job's disk is extracted
    as long as what is read of it fits. Returns (files unpacked, files left, bytes left)."""
    import zipfile
    dest.mkdir(parents=True, exist_ok=True)
    took = left = left_bytes = 0
    with zipfile.ZipFile(f) as z:
        # in the order they lie in the zip: reading on, not back and forth
        for info in sorted(z.infolist(), key=lambda i: i.header_offset):
            if info.is_dir():
                continue
            if is_read(info.filename):
                z.extract(info, dest)   # extract() keeps a member inside dest, whatever its name says
                took += 1
            else:
                left += 1; left_bytes += info.file_size
    return took, left, left_bytes


def fetch_source(store, dataset_id: str, doc: dict, dest_dir: Path) -> Path:
    """What ./smart-able is run on. A zip is not copied here and unzipped whole: the files the
    extraction reads are unpacked straight from storage, into a folder named as the upload was (the
    export's manifest names its source). Anything else is fetched as it is, for ./smart-able to refuse."""
    import zipfile
    obj = upload_object(doc)
    if str(obj).lower().endswith(".zip"):
        with store.open_upload(dataset_id, obj) as f:
            if zipfile.is_zipfile(f):
                f.seek(0)
                dest = Path(dest_dir) / Path(doc.get("source_name") or obj).name
                took, left, left_bytes = unpack_read(f, dest)
                print(f"unpacked {took} files of the backup" + (
                    f"; left {left} files ({left_bytes / 1e9:.1f} GB) of its filestore that are not migrated "
                    "(only patrol and Profiles attachments are)" if left else ""), flush=True)
                return dest
    return store.fetch_upload(dataset_id, obj, dest_dir)


def main(dataset_id: str) -> int:
    # a TERM (the local backend's timeout, Cloud Run's) unwinds through the finally below, which stops the tree
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    store = get_store()
    doc = store.get(dataset_id)
    if not doc:
        print(f"no dataset {dataset_id}", file=sys.stderr)
        return 2
    # log_tail is cleared, so the Overview's live log is this run's, never the previous run's error
    store.update(dataset_id, status="running", error=None, started_at=now(), finished_at=None, log_tail="")
    work = Path(os.environ.get("JOB_WORK_DIR") or tempfile.mkdtemp(prefix="smart-able-"))
    log_lines = []
    proc = None
    try:
        src = fetch_source(store, dataset_id, doc, work / "in")
        env = {**os.environ, "SMART_ABLE_WORK": str(work / "out")}
        print(f"extracting {src} -> {work / 'out'}", flush=True)
        proc = subprocess.Popen([str(ROOT / "smart-able"), "all", str(src)], cwd=str(ROOT), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                start_new_session=True)  # its own process group, so stop_tree reaches every descendant
        # a thread reads the child's output, so the live log is also published while the child is quiet
        # (a long step prints nothing): the lines before the silence must not wait for the next one
        lines = queue.Queue()

        def pump():
            try:
                for line in proc.stdout:
                    lines.put(line)
                lines.put(None)
            except BaseException as e:  # noqa: BLE001  handed to the main loop, which raises it
                lines.put(e)

        threading.Thread(target=pump, daemon=True).start()
        flushed, unpublished = time.monotonic(), False
        while True:
            try:
                line = lines.get(timeout=max(LIVE_TAIL_EVERY, 0.05))
            except queue.Empty:
                line = ""  # quiet: nothing new, but what is unpublished may now be due
            if line is None:
                break
            if isinstance(line, BaseException):
                raise line
            if line:
                print(line, end="", flush=True)
                log_lines.append(line.rstrip("\n"))
                if len(log_lines) > 400:
                    del log_lines[:-400]
                unpublished = True
            if unpublished and time.monotonic() - flushed >= LIVE_TAIL_EVERY:  # the Overview polls; it shows the run so far
                try:
                    store.update(dataset_id, log_tail=tail_of(log_lines))
                    unpublished = False
                except Exception as e:  # noqa: BLE001  the live log is a courtesy: the extraction goes on
                    print(f"live log not published ({type(e).__name__}: {e}); will retry", file=sys.stderr, flush=True)
                flushed = time.monotonic()  # either way, the next attempt is one interval on
        rc = proc.wait()
        tail = tail_of(log_lines)
        if rc != 0:
            store.update(dataset_id, status="failed", error=f"smart-able exited with {rc}", log_tail=tail, finished_at=now())
            return rc
        site = work / "out" / "site"
        meta = json.loads((site / "data" / "meta.json").read_text())
        meta = meta[0] if isinstance(meta, list) and meta else meta  # the SQL writes a one-element array
        if not isinstance(meta, dict):
            raise RuntimeError("site/data/meta.json has an unexpected shape")
        print("publishing site", flush=True)
        store.put_site(dataset_id, site)
        export_dir = work / "out" / "export"
        export = describe_export(export_dir) if export_dir.is_dir() else []
        if export:
            print("publishing export", flush=True)
            store.put_export(dataset_id, export_dir)
        store.update(dataset_id, status="ready", log_tail=tail, export=export, finished_at=now(),
                     cas=[{"id": c.get("id"), "n": c.get("n")} for c in meta.get("cas", [])],
                     db_version=meta.get("db_version"),
                     counts={k: meta.get(k) for k in ("patrols", "waypoints", "observations", "employees")})
        print("done", flush=True)
        return 0
    except Exception as e:  # noqa: BLE001
        store.update(dataset_id, status="failed", error=f"{type(e).__name__}: {e}", log_tail=tail_of(log_lines), finished_at=now())
        raise
    finally:
        if proc is not None and proc.poll() is None:  # abandoned mid-run: stop it, and all it started, before its files go
            stop_tree(proc)
        if not os.environ.get("JOB_KEEP_WORK"):
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else os.environ["DATASET_ID"]))
