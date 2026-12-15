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
from store import INCIDENT_FILES_INDEX, ROOT, get_store, is_incident_site_file, now, upload_object  # noqa: E402

sys.path.insert(0, str(ROOT))   # the export package, which sits beside web/ in the image
from export.model_files import ModelRefusal, holds_model_xml, is_backup, read_upload, write_dataset  # noqa: E402


# what kind of file an attachment is, by its name's ending: the kinds the Overview counts
FILE_KINDS = {"image": ("jpg", "jpeg", "png", "gif", "bmp", "tif", "tiff", "webp", "heic", "heif"), "pdf": ("pdf",),
              "word": ("doc", "docx", "odt", "rtf"), "sheet": ("xls", "xlsx", "ods", "csv"),
              "audio": ("wav", "mp3", "m4a", "aac", "ogg", "amr", "3gp"), "video": ("mp4", "mov", "avi", "mkv", "webm")}
_KIND_OF = {ext: kind for kind, exts in FILE_KINDS.items() for ext in exts}


def attachment_kinds(bundle_dir: Path) -> dict:
    """{kind: how many} over every file the bundle lists, a waypoint's, an incident's and their
    observations' alike; "other" for a name with no ending or one not known here. Kinds with none are left out."""
    out: dict = {}

    def count(waypoints):
        for w in waypoints:
            files = list(w.get("attachments") or []) + [a for g in w.get("observation_groups") or [] for o in g.get("observations") or []
                                                        for a in o.get("attachments") or []]
            for a in files:
                name = str(a.get("filename") or "")
                kind = _KIND_OF.get(name.rsplit(".", 1)[-1].lower(), "other") if "." in name else "other"
                out[kind] = out.get(kind, 0) + 1
    patrols, incidents = Path(bundle_dir) / "patrols.json", Path(bundle_dir) / "incidents.json"
    if patrols.is_file():
        count(w for p in json.loads(patrols.read_text()).get("patrols") or [] for leg in p.get("legs") or [] for w in leg.get("waypoints") or [])
    if incidents.is_file():
        count(json.loads(incidents.read_text()).get("incidents") or [])
    return out


def history_summary(bundle_dir: Path, manifest: dict, dmj: dict) -> dict:
    """What a conservation area's history holds, for the load form to say what each choice would load:
    how many observations each (waypoint's configurable model, category) has, the categories each
    configurable model's forms hold, the names of the categories observed, and how many patrols have
    no observation at all. A waypoint names its model in bundles made from SMART 8 by a current export;
    `waypoint_models` says whether this one could."""
    obs: dict = {}
    total = bare = 0

    def count(waypoints) -> int:
        n = 0
        for w in waypoints:
            for g in w.get("observation_groups") or []:
                for o in g.get("observations") or []:
                    if o.get("category_hkey"):
                        key = (w.get("configurable_model_uuid") or None, o["category_hkey"])
                        obs[key] = obs.get(key, 0) + 1
                        n += 1
        return n
    patrols, incidents = Path(bundle_dir) / "patrols.json", Path(bundle_dir) / "incidents.json"
    if patrols.is_file():
        for p in json.loads(patrols.read_text()).get("patrols") or []:
            total += 1
            bare += not count(w for leg in p.get("legs") or [] for w in leg.get("waypoints") or [])
    if incidents.is_file():
        count(json.loads(incidents.read_text()).get("incidents") or [])

    def node_categories(nodes) -> set:
        return {c for n in nodes or [] for c in ({n["category"]} if n.get("category") else set()) | node_categories(n.get("children"))}

    def names(categories) -> dict:
        return {k: v for c in categories or [] for k, v in ({c.get("hkey"): c.get("label")} | names(c.get("children"))).items()}
    labels, observed = names(dmj.get("categories")), {h for _, h in obs}
    return {"waypoint_models": "waypoints_with_model" in (manifest.get("counts") or {}),
            "models": [{"uuid": c.get("uuid"), "categories": sorted(node_categories(c.get("nodes")))} for c in dmj.get("configurable_models", [])],
            "labels": {h: labels.get(h) or h for h in sorted(observed)},
            # rows as maps: Firestore takes no list straight inside a list
            "observations": [{"model": m, "category": h, "n": n} for (m, h), n in sorted(obs.items(), key=lambda kv: (kv[0][0] or "", kv[0][1]))],
            "patrols": {"total": total, "without_observations": bare}}


def describe_export(export_dir: Path) -> list:
    """One entry per conservation area that has a bundle, from its manifest
    and datamodel.json: what the load form needs to offer."""
    out = []
    for manifest_path in sorted(Path(export_dir).glob("*/bundle/manifest.json")):
        ca_dir = manifest_path.parent.parent
        m = json.loads(manifest_path.read_text())
        dmj = json.loads((ca_dir / "datamodel.json").read_text()) if (ca_dir / "datamodel.json").is_file() else {}
        ca = m.get("conservation_area", {})
        counts = m.get("counts") or {}
        out.append({"ca_id": ca.get("id"), "dir": ca_dir.name, "name": ca.get("name"),
                    "languages": [l["code"] for l in m.get("languages", [])],
                    "default_language": m.get("default_language"),
                    "configurable_models": [{"uuid": c.get("uuid"), "label": c.get("label")}
                                            for c in dmj.get("configurable_models", [])],
                    "patrols": counts.get("patrols", 0),
                    # what the Overview says the area holds. The observations are the patrols' and the
                    # incidents' together; a bundle written before incidents has none of the last two
                    "waypoints": counts.get("waypoints", 0), "incidents": counts.get("incidents", 0),
                    "observations": counts.get("observations", 0) + counts.get("incident_observations", 0),
                    # the files the database lists, the patrols' and the incidents', and what they are
                    "attachments": counts.get("attachments", 0) + counts.get("incident_attachments", 0),
                    "attachment_kinds": attachment_kinds(manifest_path.parent),
                    "timezone": (m.get("timezone") or {}).get("name"),
                    "history": history_summary(manifest_path.parent, m, dmj)})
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


# What of a backup's filestore is migrated, in the places extract/decrypt_filestore.sh looks in (a test
# keeps these the same as its patterns). Patrol and Profiles attachments are unpacked for ./smart-able
# to decrypt. Incident attachments are not: they can be most of a backup (one of 19.9 GB held 0.1 GB of
# database and 19.8 GB of incident photos), more than this job's disk, which is its memory. They are
# read from the zip one at a time, decrypted and stored (store_incident_files). The rest of the
# filestore (reports, maps) is not migrated.
FILESTORE_READ = ("/patrol/", "/intelligence2/attachments/")
FILESTORE_STORED = ("/incidents/",)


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


# How a file that is not encrypted is told: it begins as a JPEG, PNG, PDF or GIF does. The first bytes of
# an encrypted file are its IV, which is random, so the test must be long enough that an IV does not
# pass it by chance: two bytes would be met by about one encrypted file in 16,000, and a backup has
# held 20,000. These are 3 to 8 bytes, and decrypt_filestore.sh tests the same first four.
PLAIN_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"%PDF-", b"GIF87a", b"GIF89a")


def _is_plain(data: bytes) -> bool:
    return data.startswith(PLAIN_MAGIC)


def decrypt_attachment(data: bytes, ca_uuid: str):
    """One filestore file in the clear, or None when it cannot be decrypted. SMART encrypts an
    attachment with AES-128-CBC: the key is the conservation area's uuid as 16 bytes, the first 16
    bytes of the file are the IV. A file that is already an image or a PDF is left as it is. The rule
    extract/decrypt_filestore.sh applies with openssl, here without a file on disk.

    A file that begins as an image does is still tried as an encrypted one, and taken as that when
    what comes out is itself an image or a PDF: its IV only happened to begin that way."""
    def decrypted():
        if len(data) < 16:
            return None
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        try:
            d = Cipher(algorithms.AES(bytes.fromhex(ca_uuid)), modes.CBC(data[:16])).decryptor()
            padded = d.update(data[16:]) + d.finalize()
            u = padding.PKCS7(128).unpadder()
            return u.update(padded) + u.finalize()
        except ValueError:   # not a whole number of blocks, a wrong key, or a key that is not a uuid
            return None
    if _is_plain(data):
        inner = decrypted()
        return inner if inner is not None and _is_plain(inner) else data
    return decrypted()


def incident_file(member: str, export_ca: str | None = None):
    """(conservation area uuid, path under its folder) for an incident's file in a backup's filestore,
    or None for any other file. A backup has filestore/<ca uuid>/incidents/<waypoint>/<file>; a
    Conservation Area export leaves the <ca uuid> level out, and export_ca is then whose it is.
    A file straight under incidents/ is no incident's: SMART keeps its report template there, in the clear."""
    parts = member.split("/")
    if "filestore" not in parts[:-1]:
        return None
    rest = parts[parts.index("filestore") + 1:]
    if any(p in ("", ".", "..") for p in rest):
        return None
    if len(rest) >= 4 and rest[1] == "incidents":
        ca, rel = rest[0].lower(), rest[1:]
    elif len(rest) >= 3 and rest[0] == "incidents" and export_ca:
        ca, rel = export_ca.lower(), rest
    else:
        return None
    if len(ca) != 32 or any(c not in "0123456789abcdef" for c in ca):
        return None
    return ca, "/".join(rel)


def export_ca_uuid(src: Path):
    """The conservation area of an unpacked Conservation Area export: line 1 of conservationarea.dat."""
    for f in sorted(Path(src).rglob("conservationarea.dat")):
        line = f.read_text(encoding="utf-8", errors="replace").splitlines()[:1]
        if line and len(line[0].strip()) == 32:
            return line[0].strip().lower()
    return None


INCIDENT_WORKERS = int(os.environ.get("INCIDENT_FILE_WORKERS", 8))


# The decryption rule's number, in the list of stored incident files: raise it when a change to
# decrypt_attachment would store a file differently, and every file is stored again.
INCIDENT_FILES_RULE = 1
INDEX_EVERY = 2000   # stored files between two writes of the list, so a job that dies has kept most of its work


def _read_incident_index(store, dataset_id: str) -> dict:
    """{site path: [crc, size]} of the incident files a past extraction stored, by what each was in
    the backup; {} when there is no list, it cannot be read, or it was made under another rule."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            f = store.fetch_site_file(dataset_id, INCIDENT_FILES_INDEX, Path(tmp) / "index.json")
            data = json.loads(f.read_text()) if f else {}
        except (OSError, ValueError):
            return {}
    files = data.get("files") if isinstance(data, dict) and data.get("rule") == INCIDENT_FILES_RULE else None
    return files if isinstance(files, dict) else {}


def store_incident_files(store, dataset_id: str, obj: str, export_ca: str | None = None, say=print) -> dict:
    """Store the backup's incident attachments beside the site's other attachments, in the clear:
    site/attachments/<ca uuid>/incidents/<waypoint>/<file>, the filestore's own layout, which is where
    the browser and the load look for them. Each is read from the zip where it is stored, decrypted
    and written, a few at a time: none of them is on this job's disk, and no more than a few are in its
    memory.

    Publishing the site leaves these files where they are (store.kept_on_publish), so this goes
    through them: a file an earlier extraction stored from the same bytes of a backup is kept, one the
    backup no longer holds is removed, and the rest are stored. What a stored file was in the backup,
    its CRC and size there, is in a list beside them. Returns the counts."""
    import zipfile
    from concurrent.futures import ThreadPoolExecutor
    todo, is_zip = [], False
    with store.open_upload(dataset_id, obj) as f:
        if zipfile.is_zipfile(f):
            is_zip = True
            f.seek(0)
            with zipfile.ZipFile(f) as z:
                for i in sorted(z.infolist(), key=lambda i: i.header_offset):
                    where = None if i.is_dir() else incident_file(i.filename, export_ca)
                    if where:
                        todo.append((i.filename, where, f"attachments/{where[0]}/{where[1]}", [i.CRC, i.file_size]))
    have = {rel for rel in store.list_site_files(dataset_id, "attachments") if is_incident_site_file(rel)}
    known = _read_incident_index(store, dataset_id)
    kept = {rel: was for _, _, rel, was in todo if rel in have and known.get(rel) == was}
    stale = sorted(have - {rel for _, _, rel, _ in todo})
    todo = [t for t in todo if t[2] not in kept]
    counts = {"stored": 0, "failed": 0, "bytes": 0, "kept": len(kept), "removed": len(stale)}
    index, lock = dict(kept), threading.Lock()

    def write_index():
        store.put_site_file(dataset_id, INCIDENT_FILES_INDEX, json.dumps({"rule": INCIDENT_FILES_RULE, "files": index}).encode())

    with ThreadPoolExecutor(max_workers=max(1, INCIDENT_WORKERS)) as pool:
        list(pool.map(lambda rel: store.delete_site_file(dataset_id, rel), stale))
    if have or todo:
        # before any file is written over: the list names only what is kept, so a file half replaced
        # when a job dies is not taken for the one it was
        write_index()
    if not todo:
        if kept or stale:
            say(f"incident attachments stored: 0, kept: {len(kept)}, removed: {len(stale)}", flush=True)
        return counts if is_zip else {}
    say(f"storing {len(todo)} incident attachments" + (f" ({len(kept)} already stored are kept)" if kept else ""), flush=True)
    local = threading.local()

    def one(item):
        name, (ca, _), rel, was = item
        if not hasattr(local, "zip"):   # a reader each: one file handle cannot be read from two places at once
            local.f = store.open_upload(dataset_id, obj)
            local.zip = zipfile.ZipFile(local.f)
        plain = decrypt_attachment(local.zip.read(name), ca)
        if plain is None:
            if rel in have:   # what an earlier backup stored there is not this backup's file
                store.delete_site_file(dataset_id, rel)
            with lock:
                counts["failed"] += 1
            say(f"FAILED to decrypt: {name}", flush=True)
            return
        store.put_site_file(dataset_id, rel, plain)
        with lock:
            index[rel] = was
            counts["stored"] += 1
            counts["bytes"] += len(plain)
            if counts["stored"] % 1000 == 0:
                say(f"  {counts['stored']} of {len(todo)} stored ({counts['bytes'] / 1e9:.1f} GB)", flush=True)
            if counts["stored"] % INDEX_EVERY == 0:
                write_index()

    try:
        with ThreadPoolExecutor(max_workers=max(1, INCIDENT_WORKERS)) as pool:
            list(pool.map(one, todo))   # list(): an error in any of them is raised here
    finally:
        with lock:
            write_index()
    say(f"incident attachments stored: {counts['stored']} ({counts['bytes'] / 1e9:.1f} GB), "
        + (f"kept: {counts['kept']}, " if kept else "") + (f"removed: {counts['removed']}, " if stale else "") + f"failed: {counts['failed']}", flush=True)
    return counts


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
                    f"; left {left} files ({left_bytes / 1e9:.1f} GB) of its filestore: incident attachments, "
                    "stored after the extraction, and files that are not migrated (reports, maps)" if left else ""), flush=True)
                return dest
    return store.fetch_upload(dataset_id, obj, dest_dir)


MODEL_FILES_AS_BACKUP = "These are data model files. Upload them as data model files, in a new dataset."


def upload_is_model_files(store, dataset_id: str, doc: dict) -> bool:
    """Whether the stored zip holds model XML and is not a SMART backup. Only its directory is read,
    from storage: a backup can be many GB."""
    import zipfile
    obj = upload_object(doc)
    if not str(obj).lower().endswith(".zip"):
        return False
    with store.open_upload(dataset_id, obj) as f:
        if not zipfile.is_zipfile(f):
            return False
        with zipfile.ZipFile(f) as z:
            return not is_backup(z.namelist()) and holds_model_xml(z)


def take_in_model(store, dataset_id: str, doc: dict, work: Path) -> int:
    """A model dataset: the uploaded model files are read and written out as an export and a site.
    No extraction runs. A zip that is not model files fails with its message, and nothing is published."""
    # read where it is stored: only the zip's directory and its model files are fetched, each within the
    # intake's size limits. A backup of many GB sent as model files is refused from its directory alone
    try:
        with store.open_upload(dataset_id, upload_object(doc)) as f:
            upload = read_upload(f)
    except ModelRefusal as e:
        store.update(dataset_id, status="failed", error=str(e), finished_at=now())
        return 1
    log = [f"ignored {name}" for name in upload.ignored]
    for line in log:
        print(line, flush=True)
    result = write_dataset(upload, doc["ca_id"], work / "out", ROOT / "browse" / "index.html")
    print("publishing site", flush=True)
    store.put_site(dataset_id, work / "out" / "site")
    print("publishing export", flush=True)
    store.put_export(dataset_id, work / "out" / "export")
    print("done", flush=True)
    store.update(dataset_id, status="ready", log_tail=tail_of(log + ["done"]), export=result["export"], cas=result["cas"],
                 db_version=None, counts=result["counts"], finished_at=now())
    return 0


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
        if doc.get("kind") == "model":
            return take_in_model(store, dataset_id, doc, work)
        if upload_is_model_files(store, dataset_id, doc):
            store.update(dataset_id, status="failed", error=MODEL_FILES_AS_BACKUP, finished_at=now())
            return 1
        src = fetch_source(store, dataset_id, doc, work / "in")
        # incident attachments are not unpacked here (store_incident_files): the export is told not to look for them
        # this job's disk is its memory, and src is its own copy of the upload: the run deletes what it has
        # finished reading (the tables once they are Parquet, each attachment once it is decrypted), and
        # DuckDB keeps to a set amount, where unset it takes up to 80% of the machine's
        env = {**os.environ, "SMART_ABLE_WORK": str(work / "out"), "SMART_ABLE_INCIDENT_FILES": "apart",
               "SMART_ABLE_FREE_SPACE": "1", "SMART_ABLE_DUCKDB_MEMORY": os.environ.get("SMART_ABLE_DUCKDB_MEMORY") or "4GB"}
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
        # after the site: publishing it clears what was there, these files included

        def say(line, **_):
            print(line, flush=True)
            log_lines.append(line)
            try:
                store.update(dataset_id, log_tail=tail_of(log_lines))
            except Exception:  # noqa: BLE001  the live log is a courtesy
                pass
        store_incident_files(store, dataset_id, upload_object(doc), export_ca_uuid(src) if Path(src).is_dir() else None, say)
        tail = tail_of(log_lines)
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
