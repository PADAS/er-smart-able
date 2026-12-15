"""smart-able as a web service: sign in, upload a SMART backup or export,
have it extracted, browse the result, share it with colleagues.

Routes:
  GET  /                      the app page (sign-in, dataset list, upload, share)
  GET  /api/config            Firebase web config for the sign-in
  POST /api/session           id token -> session cookie;  POST /api/signout
  GET  /api/me
  GET  /api/help              the help drawer's sections (web/help/*.md and the quirks doc)
  GET  /api/datasets          datasets the user owns or is shared on; ?all=1 from support staff: everyone's
                              (support staff, auth.is_support, may open every GET below on any dataset,
                              site or load, and nothing that writes)
  POST /api/datasets          create one; returns where to PUT the file
  PUT  /api/datasets/{id}/upload    (local backend only; GCS takes signed PUTs)
  POST /api/datasets/{id}/extract   start the extraction job
  GET  /api/datasets/{id}     status, counts, log tail
  GET  /api/datasets/{id}/upload/download   the uploaded backup, to its owner and readers
  DELETE /api/datasets/{id}   owner only
  POST /api/datasets/{id}/share {email};  DELETE /api/datasets/{id}/share/{email}
  GET  /api/sites             sites (EarthRanger targets) the user owns or is shared on; ?all=1 as above
  POST /api/sites             {name, url, token}; checks the token, stores it as a secret
  PATCH  /api/sites/{id}       the owner renames it or replaces its token (checked first)
  DELETE /api/sites/{id}      owner only
  POST /api/sites/{id}/share {email};  DELETE /api/sites/{id}/share/{email}
  GET  /api/datasets/{id}/loads   POST: {ca_id, site_id, options}; starts planning
  GET  /api/loads/{id};  DELETE /api/loads/{id}
  POST /api/loads/{id}/run    confirm a plan / continue a stopped load
  POST /api/loads/{id}/replan plan again
  GET  /api/loads/{id}/files/{name}   a load's log, plan and reports
  GET  /d/{id}/               the browser for that dataset (index.html from this
                              checkout, data and photos from the dataset's store)
"""
from datetime import date
import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import List, Literal, Optional

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from auth import AUTH_DISABLED, allowed_entries, current_user, email_allowed, end_session, start_session
from er_site import HostError, SiteUnreachable, TokenRejected, check_token, normalize_host
from errors import ApiError
from findings import EVENT_CATEGORY, SET_NAME_MAX, ca_identifier, set_category, set_key
from store import (EXTRACT_ACTIVE, LOAD_ACTIVE, load_working, LOAD_FIELDS, ROOT, LocalStore, access, can_read, can_view, extract_in_progress, get_store, is_owner,
                   load_in_progress, now, pending_object, safe_relpath, stored_name, upload_expires_at, upload_object)

logging.basicConfig(level=logging.INFO)
HERE = Path(__file__).resolve().parent
BROWSER = ROOT / "browse" / "index.html"
# The docs page, built into the image (web/Dockerfile) and served instead of
# each dataset's copy, so a docs or style change reaches every dataset like
# the browser page does. Falls back to the dataset's copy when absent.
QUIRKS = ROOT / "browse" / "quirks.html"
APP_VERSION = os.environ.get("APP_VERSION", "dev")
# the page asks for its script and stylesheet by content, so a browser holding the previous
# deploy's copies fetches the new ones
ASSETS = {name: hashlib.sha256((HERE / "static" / name).read_bytes()).hexdigest()[:12] for name in ("app.css", "app.js", "i18n.js", "nav.js", "nav.css", "pages.js", "zipstore.js", "er-tokens.css", "fonts/roboto.css")}
# the language menu and the message files: the registry is read once, and one hash over every message
# file keeps a browser from holding last deploy's messages
LOCALES = HERE / "static" / "locales"
LANGUAGES = json.loads((LOCALES / "languages.json").read_text(encoding="utf-8"))
LOCALES_V = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(LOCALES.glob("*.json")))).hexdigest()[:12]

app = FastAPI(title="smart-able")


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    """422 without the submitted values: a body can carry a token."""
    return JSONResponse(status_code=422, content={"detail": [{k: v for k, v in e.items() if k != "input"}
                                                             for e in exc.errors()], "code": "invalid_request"})


@app.exception_handler(ApiError)
async def _api_error(request: Request, exc: ApiError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail, "code": exc.code, "values": exc.values})
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


class DatasetCreate(BaseModel):
    name: str
    filename: str
    size: int = 0
    content_type: str = "application/zip"
    kind: Optional[Literal["model"]] = None
    ca_id: Optional[str] = None


class DatasetReupload(BaseModel):
    filename: str
    size: int = 0
    content_type: str = "application/zip"


class ShareRequest(BaseModel):
    email: str


class SessionRequest(BaseModel):
    idToken: str = ""


def _public(doc: dict, user: dict) -> dict:
    return {k: doc.get(k) for k in ("id", "name", "owner_email", "shared_with", "status", "created_at", "uploaded_at", "updated_at", "started_at", "finished_at",
                                    "source_name", "source_size", "cas", "db_version", "counts", "error", "export", "kind", "ca_id")} | {
        "mine": is_owner(doc, user), "access": access(doc, user), "extract_held": extract_in_progress(doc)}


SUPPORT_LOG_EVERY_SECONDS = 600
_support_log = logging.getLogger("support")   # printed by basicConfig's handler, above
_support_log.setLevel(logging.INFO)   # the record is not to be lost to a level someone sets elsewhere
_viewed: dict = {}   # (viewer, kind, id) -> when it was last logged, by this process's clock


def _record_view(user: dict, kind: str, id: str = "", owner: str = ""):
    """The record of a support view: who looked at whose what. Once per viewer, kind and id in ten
    minutes, because the dataset and load pages poll. Never a token, a file's contents or a name from
    the data."""
    key, at = (user["email"].lower(), kind, id), time.monotonic()
    last = _viewed.get(key)
    if last is not None and at - last < SUPPORT_LOG_EVERY_SECONDS:
        return
    if len(_viewed) > 10000:
        _viewed.clear()
    _viewed[key] = at
    _support_log.info("support_view viewer=%s kind=%s id=%s owner=%s", user["email"], kind, id, owner)


def _viewing(doc: dict, user: dict, kind: str, id: str | None = None):
    """Record it if this user reaches the dataset only through support view."""
    if access(doc, user) == "support":
        _record_view(user, kind, id or doc["id"], doc.get("owner_email") or "")


def _load(id: str, user: dict, owner: bool = False, view: bool = False) -> dict:
    """The dataset, if this user may read it. view=True also admits the support staff, who may look and
    nothing else: only routes that read pass it, so a route that writes stays closed to them."""
    doc = get_store().get(id)
    if not doc or not (can_view if view else can_read)(doc, user):
        raise ApiError(404, "dataset_not_found", "Dataset not found")
    if owner and not is_owner(doc, user):
        raise ApiError(403, "owner_only", "Only the owner can do that")
    return doc


# ---------------------------------------------------------------- pages
@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {"version": APP_VERSION, "assets": ASSETS,
                                                                  "languages": LANGUAGES, "locales_v": LOCALES_V})


@app.get("/api/config")
async def config():
    return {"apiKey": os.environ.get("FIREBASE_API_KEY", ""), "authDomain": os.environ.get("FIREBASE_AUTH_DOMAIN", ""),
            "projectId": os.environ.get("FIREBASE_PROJECT_ID", ""), "authDisabled": AUTH_DISABLED,
            "authEmulatorUrl": os.environ.get("FIREBASE_AUTH_EMULATOR_URL", ""),
            "allowed": allowed_entries(), "version": APP_VERSION}


# ---------------------------------------------------------------- session
@app.post("/api/session")
async def session(req: SessionRequest, request: Request, response: Response):
    return start_session(response, request, req.idToken)


@app.post("/api/signout")
async def signout(response: Response):
    end_session(response)
    return {"ok": True}


@app.get("/api/me")
async def me(user=Depends(current_user)):
    return user


@app.get("/api/help")
def help_sections(lang: str = "en", user=Depends(current_user)):   # a plain def: file reads and Markdown off the event loop
    import help_pages
    if lang not in {l["code"] for l in LANGUAGES}:   # checked before it names a folder; anything else is English
        lang = "en"
    return {"sections": help_pages.sections(lang)}


# ---------------------------------------------------------------- datasets
@app.get("/api/datasets")
async def list_datasets(everyone: bool = Query(False, alias="all"), user=Depends(current_user)):
    see = can_view if everyone and user.get("support") else can_read   # ?all=1 means nothing from anyone else
    if see is can_view:
        _record_view(user, "list", "datasets")
    docs = [d for d in get_store().list_datasets() if see(d, user)]
    docs.sort(key=lambda d: d.get("created_at", ""), reverse=True)
    return [_public(d, user) for d in docs]


UPLOAD_NOT_MODEL = "Upload the data model files as one .zip"
CA_ID_INVALID = "The conservation area code must be 2-30 letters, digits, '-' or '_'"


@app.post("/api/datasets", status_code=201)
async def create_dataset(req: DatasetCreate, user=Depends(current_user)):
    name = req.name.strip() or Path(req.filename).stem
    extra = {}
    if req.kind == "model":
        ca_id = (req.ca_id or "").strip()
        if not EVENT_CATEGORY.fullmatch(ca_id):
            raise ApiError(400, "ca_id_invalid", CA_ID_INVALID)
        if not req.filename.lower().endswith(".zip"):
            raise ApiError(400, "upload_not_model", UPLOAD_NOT_MODEL)
        extra = {"kind": "model", "ca_id": ca_id}
    elif not re.search(r"\.(zip|bak)$", req.filename, re.I):
        raise ApiError(400, "upload_not_zip", "Upload a SMART backup or Conservation Area export as a .zip")
    store = get_store()
    id = store.create({"name": name, "owner_uid": user["uid"], "owner_email": user["email"], "shared_with": [],
                       "status": "uploading", "created_at": now(), "updated_at": now(),
                       "source_name": stored_name(req.filename), "source_size": req.size, **extra})
    return {"id": id, "upload": store.upload_target(id, stored_name(req.filename), req.content_type)}


@app.post("/api/datasets/{id}/upload")
async def reupload(id: str, req: DatasetReupload, user=Depends(current_user)):
    """The owner uploads a backup again for a dataset that has one already: the same file after it was
    deleted, or a newer one. This only says where to send it, and each attempt is sent to a name of its
    own (pending_object), never over a stored file. It is pending until an extraction is asked for and
    finds it stored (extract), so an upload that is abandoned changes nothing."""
    doc = _load(id, user, owner=True)
    if doc.get("kind") == "model":
        if not req.filename.lower().endswith(".zip"):
            raise ApiError(400, "upload_not_model", UPLOAD_NOT_MODEL)
    elif not re.search(r"\.(zip|bak)$", req.filename, re.I):
        raise ApiError(400, "upload_not_zip", "Upload a SMART backup or Conservation Area export as a .zip")
    store = get_store()
    # what the extraction that follows would be refused for: said now, not after the file has been sent
    if any(load_working(l) for l in store.list_loads(id)):
        raise ApiError(409, "load_running", "Wait for the running load to stop first")
    obj = pending_object(req.filename)
    if not store.claim_reupload(id, obj, stored_name(req.filename), req.size):
        raise ApiError(409, "dataset_extracting", "The dataset is being extracted; wait for it to finish")
    _sweep_uploads(store, id)   # the attempt before this one, if it left a file
    return {"id": id, "upload": store.upload_target(id, obj, req.content_type)}


def _sweep_uploads(store, id: str) -> bool:
    """Remove the stored files the dataset no longer names: a backup that was replaced or deleted, an
    upload that was superseded. The claims in the store list them (dropped_objects) as they let go of
    them. Never raises: it runs after a claim, and a failure here must not leave the claim held. A file
    that could not be removed stays listed, for the next sweep. Says whether all of them went."""
    try:
        gone = (store.get(id) or {}).get("dropped_objects") or []
        if not gone:
            return True
        removed = []
        for name in gone:
            try:
                store.delete_upload(id, name)
                removed.append(name)
            except Exception:  # noqa: BLE001
                logging.exception("could not remove %s of dataset %s", name, id)
        # by name and in the store's lock or transaction: one a claim lists meanwhile stays listed, and
        # so does one that did not go
        store.forget_dropped(id, removed)
        return len(removed) == len(gone)
    except Exception:  # noqa: BLE001
        logging.exception("could not clear the dropped files of dataset %s", id)
        return False


@app.put("/api/datasets/{id}/upload")
async def upload(id: str, request: Request, user=Depends(current_user)):
    """Local backend only: in production the browser PUTs straight to GCS."""
    doc = _load(id, user, owner=True)
    store = get_store()
    if not isinstance(store, LocalStore):
        raise ApiError(400, "upload_direct", "Uploads go straight to storage on this deployment")
    pending = doc.get("pending_object")   # a backup uploaded again: the dataset stays as it is until it is extracted
    dest = store.upload_path(id, pending or upload_object(doc))
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")   # under its own name only once it is whole, as in storage
    size = 0
    with open(part, "wb") as f:
        async for chunk in request.stream():
            f.write(chunk)
            size += len(chunk)
    part.replace(dest)
    if pending:
        store.update(id, pending_source_size=size)
    else:
        store.update(id, status="uploaded", source_size=size)
    return {"ok": True, "size": size}


@app.post("/api/datasets/{id}/extract")
async def extract(id: str, user=Depends(current_user)):
    doc = _load(id, user, owner=True)
    store = get_store()
    if any(load_working(l) for l in store.list_loads(id)):   # a load reads the bundle this would replace
        raise ApiError(409, "load_running", "Wait for the running load to stop first")
    if extract_in_progress(doc):
        raise ApiError(409, "extract_active", "An extraction is already queued or running")
    # a backup uploaded again, once it is stored, is what gets extracted. It takes the stored one's place
    # inside the claim, with the extraction's reservation: not before, when the claim may yet be refused
    pending = doc.get("pending_object")
    take = pending if pending and store.upload_exists(id, pending) else None
    missing = ApiError(400, "upload_incomplete", "The upload is missing or incomplete; upload the backup again")
    if not take and (doc.get("upload_deleted_at") or not store.upload_exists(id, upload_object(doc))):
        raise missing
    if not store.claim_extract(id, take=take):   # held by an extraction, or the backup's deletion was reserved meanwhile
        raise missing if (store.get(id) or {}).get("upload_deleted_at") else ApiError(409, "extract_active", "An extraction is already queued or running")
    _sweep_uploads(store, id)   # the backup this one replaced
    try:
        execution = store.start_extract(id)
    except Exception as e:  # noqa: BLE001  the job did not start: say so, and leave the dataset retryable
        logging.exception("could not start extraction for %s", id)
        store.update(id, status="failed", error=f"Could not start the extraction: {type(e).__name__}: {e}")
        raise ApiError(502, "extract_start_failed", "Could not start the extraction job") from e
    # status is not set here: the job may already have marked the dataset running
    store.update(id, execution=execution)
    return {"ok": True, "execution": execution}


def _reap_extract(store, doc: dict) -> dict:
    """A dataset still marked queued or running whose job has in fact ended without finishing is marked
    failed, with what the job service says of it. Such a job was killed outright and recorded nothing, and
    the dataset would otherwise read "running" until the hold lapses (EXTRACT_STALE_AFTER). Asked when the
    dataset's page is read, which is where someone is waiting on it. Returns the dataset as it then is."""
    execution = doc.get("execution")
    if doc.get("status") not in EXTRACT_ACTIVE or not execution:
        return doc
    try:
        why = store.extract_outcome(execution)
        if why and store.fail_dead_extract(doc["id"], execution, why):
            return store.get(doc["id"]) or doc
    except Exception:  # noqa: BLE001  a courtesy: the page is served as the dataset stands
        logging.exception("could not ask after the extraction of %s", doc.get("id"))
    return doc


@app.get("/api/datasets/{id}")
def get_dataset(id: str, user=Depends(current_user)):   # a plain def: the lookups below are off the event loop
    doc = _reap_extract(get_store(), _load(id, user, view=True))
    _viewing(doc, user, "dataset")
    out = _public(doc, user)
    # the uploaded backup is stored apart from what was extracted, and for a limited time: say so (one
    # storage lookup, so on this page only, not for every dataset in the list)
    out["upload"] = {"present": bool(upload_object(doc)) and get_store().upload_exists(id, upload_object(doc)),
                     "expires_at": upload_expires_at(doc), "deleted_at": doc.get("upload_deleted_at")}
    # everyone who reaches the page reads the log: a reader asked to help with a failed extraction needs
    # it, and reads a load's log already
    out["log_tail"] = doc.get("log_tail")
    return out


@app.get("/api/datasets/{id}/upload/download")
def download_upload(id: str, user=Depends(current_user)):   # a plain def: the storage calls are off the event loop
    """The backup as it was uploaded, for the owner and the people the dataset is shared with. Not for
    the support view: it holds the whole SMART database, more than the extracted data the page shows."""
    doc = _load(id, user)
    store, obj = get_store(), upload_object(doc)
    if not obj or doc.get("upload_deleted_at") or not store.upload_exists(id, obj):
        raise ApiError(404, "upload_gone", "The uploaded backup is no longer stored")
    name = doc.get("source_name") or obj
    if not is_owner(doc, user):   # a copy of the owner's backup has left the app: on record, like a support view
        _support_log.info("backup_download user=%s id=%s owner=%s", user["email"], id, doc.get("owner_email") or "")
    url = store.upload_download_url(id, obj, name)
    if url:
        return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})
    return FileResponse(store.upload_path(id, obj), filename=name, media_type="application/zip")


@app.delete("/api/datasets/{id}/upload")
def delete_upload(id: str, user=Depends(current_user)):   # a plain def: the storage call is off the event loop
    """The owner removes the uploaded backup ahead of its expiry. The extracted data, bundles and loads stay."""
    _load(id, user, owner=True)
    store = get_store()
    # reserved first, atomically with claiming an extraction: an extraction cannot start between this
    # check and the file going, and this cannot go ahead while one is reading the file
    if not store.claim_upload_delete(id):
        raise ApiError(409, "dataset_extracting", "The dataset is being extracted; wait for it to finish")
    # the claim named the files to go: the backup as it was then, and an upload on its way. Not the
    # backup the dataset names now, which may be one uploaded again and being extracted
    if not _sweep_uploads(store, id):
        raise ApiError(502, "upload_delete_failed", "Could not delete the backup; try again")
    return {"ok": True}


@app.delete("/api/datasets/{id}")
async def delete_dataset(id: str, user=Depends(current_user)):
    _load(id, user, owner=True)
    store = get_store()
    if any(load_in_progress(l) for l in store.list_loads(id)):
        raise ApiError(409, "load_running_delete", "Wait for the running load to stop (or delete it) first")
    store.delete_storage(id)
    store.delete(id)
    return {"ok": True}


@app.post("/api/datasets/{id}/share")
async def share(id: str, req: ShareRequest, user=Depends(current_user)):
    doc = _load(id, user, owner=True)
    email = req.email.strip().lower()
    if not email_allowed(email):
        raise ApiError(400, "share_not_allowed", "Can only share with allowed addresses")
    shared = sorted(set(doc.get("shared_with", [])) | {email})
    get_store().update(id, shared_with=shared)
    return {"shared_with": shared}


@app.delete("/api/datasets/{id}/share/{email}")
async def unshare(id: str, email: str, user=Depends(current_user)):
    doc = _load(id, user, owner=True)
    shared = [e for e in doc.get("shared_with", []) if e.lower() != email.strip().lower()]
    get_store().update(id, shared_with=shared)
    return {"shared_with": shared}


# ---------------------------------------------------------------- sites


class SiteCreate(BaseModel):
    name: str
    url: str
    token: str


class SiteEdit(BaseModel):
    """What can change on a site: its name and its token. Not its host: another host is another site."""
    model_config = {"extra": "forbid"}
    name: Optional[str] = None
    token: Optional[str] = None


def _site_public(doc: dict, user: dict) -> dict:
    out = {k: doc.get(k) for k in ("id", "name", "url", "owner_email", "shared_with", "token_hint", "checked_at",
                                   "checked_as", "created_at")} | {"mine": is_owner(doc, user), "access": access(doc, user)}
    if out["access"] == "support":
        out["token_hint"] = None   # a viewer has no use for any part of the token
    return out


def _load_site(id: str, user: dict, owner: bool = False) -> dict:
    doc = get_store().get_site(id)
    if not doc or not can_read(doc, user):
        raise ApiError(404, "site_not_found", "Site not found")
    if owner and not is_owner(doc, user):
        raise ApiError(403, "owner_only", "Only the owner can do that")
    return doc


@app.get("/api/sites")
async def list_sites(everyone: bool = Query(False, alias="all"), user=Depends(current_user)):
    see = can_view if everyone and user.get("support") else can_read
    if see is can_view:
        _record_view(user, "list", "sites")
    docs = [d for d in get_store().list_sites() if see(d, user)]
    docs.sort(key=lambda d: d.get("created_at", ""), reverse=True)
    return [_site_public(d, user) for d in docs]


@app.post("/api/sites", status_code=201)
def create_site(req: SiteCreate, user=Depends(current_user)):
    try:
        host = normalize_host(req.url)
    except HostError as e:
        raise ApiError(400, e.code, str(e))
    except ValueError as e:   # urlparse's own refusal of a malformed bracketed host
        raise ApiError(400, "site_host_missing", str(e))
    token = req.token.strip()
    if not token:
        raise ApiError(400, "token_required", "A token is required")
    checked_as = _checked_token(host, token)
    store = get_store()
    id = store.create_site({"name": req.name.strip() or host, "url": host, "owner_uid": user["uid"],
                            "owner_email": user["email"], "shared_with": [], "token_hint": token[-4:],
                            "checked_at": now(), "checked_as": checked_as, "created_at": now(), "updated_at": now()},
                           token)
    return _site_public(store.get_site(id), user)


def _checked_token(host: str, token: str) -> str:
    """The user the token works as on the site, or the error the site form shows."""
    try:
        return check_token(host, token)
    except TokenRejected as e:
        raise ApiError(400, "token_rejected", f"The token was rejected: {e}", reason=str(e))
    except SiteUnreachable as e:
        raise ApiError(400, "site_unreachable", str(e), reason=str(e))


@app.patch("/api/sites/{id}")
def edit_site(id: str, req: SiteEdit, user=Depends(current_user)):
    """The owner renames a site or replaces its token. A new token is checked against the site before
    anything is stored, and not swapped under a load that is using the old one."""
    doc = _load_site(id, user, owner=True)
    store = get_store()
    fields = {}
    if req.name is not None:
        fields["name"] = req.name.strip() or doc["url"]
    token = (req.token or "").strip()
    if token:
        if any(load_in_progress(l) for l in store.site_loads(id)):
            raise ApiError(409, "site_busy", "Wait for the load into this site to stop before replacing its token")
        checked_as = _checked_token(doc["url"], token)
        store.replace_site_token(id, token)
        fields.update(token_hint=token[-4:], checked_at=now(), checked_as=checked_as)
    if fields:
        store.update_site(id, **fields)
    return _site_public(store.get_site(id), user)


@app.delete("/api/sites/{id}")
def delete_site(id: str, user=Depends(current_user)):
    _load_site(id, user, owner=True)
    get_store().delete_site(id)
    return {"ok": True}


@app.post("/api/sites/{id}/share")
async def share_site(id: str, req: ShareRequest, user=Depends(current_user)):
    doc = _load_site(id, user, owner=True)
    email = req.email.strip().lower()
    if not email_allowed(email):
        raise ApiError(400, "share_not_allowed", "Can only share with allowed addresses")
    shared = sorted(set(doc.get("shared_with", [])) | {email})
    get_store().update_site(id, shared_with=shared)
    return {"shared_with": shared}


@app.delete("/api/sites/{id}/share/{email}")
async def unshare_site(id: str, email: str, user=Depends(current_user)):
    doc = _load_site(id, user, owner=True)
    shared = [e for e in doc.get("shared_with", []) if e.lower() != email.strip().lower()]
    get_store().update_site(id, shared_with=shared)
    return {"shared_with": shared}


# ---------------------------------------------------------------- the browser
LOAD_SCOPES = ("all", "datamodel")   # the data model and patrols, or the data model only


def _window_date(value, which: str) -> str | None:
    """One end of a load's date window: a YYYY-MM-DD day, or None for an open end."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except (AttributeError, TypeError, ValueError):
        raise ApiError(400, "window_not_date", f"The window's {which} must be a date (YYYY-MM-DD)", which=which) from None


class LoadCreate(BaseModel):
    ca_id: str
    site_id: str
    options: dict = {}


LOAD_DETAIL_ONLY = ("plan", "findings", "rangers", "log_tail", "stages")


def _load_public(doc: dict, user: dict, dataset: Optional[dict] = None) -> dict:
    dataset = dataset or get_store().get(doc.get("dataset_id") or "-")
    site = get_store().get_site(doc.get("site_id", "")) if doc.get("site_id") else None
    out = {k: doc.get(k) for k in LOAD_FIELDS}
    # loads made before event_category existed run with the default (load_job's fallback)
    # a load made before existing_event_types ran, or was planned, as an update of what the site has
    out["options"] = {"event_category": None, "event_type_set": None, "existing_event_types": "update", "scope": "all", "since": None,
                      "until": None, **(out.get("options") or {})}
    # a load is reached through its dataset: seen through support view if the dataset is
    reach = "support" if dataset and access(dataset, user) == "support" else "owner" if is_owner(doc, user) else "shared"
    return out | {
        "id": doc["id"], "mine": is_owner(doc, user), "access": reach, "held": load_in_progress(doc),
        "dataset_extracting": bool(dataset and extract_in_progress(dataset)),   # run and plan-again are refused meanwhile
        "site": {"id": site["id"], "name": site.get("name"), "url": site.get("url")} if site else None}


def _load_load(id: str, user: dict, view: bool = False) -> dict:
    doc = get_store().get_load(id)
    if not doc:
        raise ApiError(404, "load_not_found", "Load not found")
    _load(doc["dataset_id"], user, view=view)   # read on the dataset is the permission
    return doc


def _launch(load_id: str, mode: str):
    """Start the job for a load that already holds its slot."""
    store = get_store()
    try:
        execution = store.start_load(load_id, mode)
    except Exception as e:  # noqa: BLE001
        logging.exception("could not start load %s", load_id)
        store.update_load(load_id, status="failed", error=f"Could not start the job: {type(e).__name__}: {e}")
        raise ApiError(502, "load_start_failed", "Could not start the load job") from e
    store.update_load(load_id, execution=execution)


def _not_extracting(dataset: Optional[dict]):
    """A load reads the dataset's bundle, which an extraction rewrites."""
    if dataset and extract_in_progress(dataset):
        raise ApiError(409, "dataset_extracting", "The dataset is being extracted; wait for it to finish")


def _start(load_id: str, mode: str, claim_status: str):
    dataset_id = (get_store().get_load(load_id) or {}).get("dataset_id")
    _not_extracting(get_store().get(dataset_id) if dataset_id else None)
    if not get_store().claim_load(load_id, claim_status):
        raise ApiError(409, "load_active_same", "This load, or another load of this conservation area into that site, "
                                                "is already planning or running")
    _launch(load_id, mode)


def _model_set(entry: dict, cm: Optional[str], set_name, category) -> tuple:
    """The event type set name and the event category of one configurable model of a load (cm None: the
    whole data model, which has no set), from what the request gave for them."""
    if set_name is not None and not isinstance(set_name, str):
        raise ApiError(400, "event_type_set_invalid", f"The event type set's name must be 1-{SET_NAME_MAX} characters")
    set_name = (set_name or "").strip() or None
    # the default is the model's name, whole: the job gives a load made before set names the same one, and a
    # name cut short would be another set
    label = (next(c.get("label") for c in entry["configurable_models"] if c["uuid"] == cm) or cm).strip() if cm else None
    if cm and not set_name:
        set_name = label
    if set_name and len(set_name) > SET_NAME_MAX and set_name != label:
        raise ApiError(400, "event_type_set_invalid", f"The event type set's name must be 1-{SET_NAME_MAX} characters")
    if category is None or (isinstance(category, str) and not category.strip()):
        category = set_category(set_name, label) if set_name else ca_identifier(entry.get("ca_id"))
    elif not isinstance(category, str) or not EVENT_CATEGORY.fullmatch(category.strip()):
        raise ApiError(400, "event_category_invalid", "The event category must be 2-30 letters, digits, '-' or '_'")
    return set_name, category.strip()


SKIP_CATEGORIES_MAX = 5000   # far more than a data model has categories


@app.post("/api/datasets/{id}/loads", status_code=201)
def create_load(id: str, req: LoadCreate, user=Depends(current_user)):
    doc = _load(id, user)
    _not_extracting(doc)
    site = _load_site(req.site_id, user)
    entry = next((e for e in doc.get("export") or [] if e.get("dir") == req.ca_id), None)
    if not entry:
        raise ApiError(400, "no_bundle", "No migration bundle for that conservation area; re-extract the dataset")
    model_only = doc.get("kind") == "model"
    scope = req.options.get("scope") or ("datamodel" if model_only else "all")
    if scope not in LOAD_SCOPES:
        raise ApiError(400, "scope_invalid", "What to load must be the data model only, or the data model, patrols and incidents")
    since, until = _window_date(req.options.get("since"), "start"), _window_date(req.options.get("until"), "end")
    if scope == "datamodel" and (since or until):
        raise ApiError(400, "window_without_patrols", "A date window applies to patrols and incidents; a data-model-only load has none")
    if since and until and since > until:
        raise ApiError(400, "window_reversed", "The window's start is after its end")
    if scope == "all" and not entry.get("patrols") and not entry.get("incidents"):   # an area of incidents alone has those to load
        raise ApiError(400, "no_patrols", "That conservation area has no patrols or incidents to load; load the data model only")
    language = req.options.get("language") or entry.get("default_language")
    if language not in entry.get("languages", []):
        raise ApiError(400, "language_not_in_bundle", f"Language {language!r} is not in the bundle", language=language)
    models = [c["uuid"] for c in entry.get("configurable_models", [])]
    cm = req.options.get("configurable_model") or None
    if cm and cm not in models:
        raise ApiError(400, "unknown_model", "Unknown configurable model")
    if req.options.get("event_type_set") is not None and not isinstance(req.options["event_type_set"], str):
        raise ApiError(400, "event_type_set_invalid", f"The event type set's name must be 1-{SET_NAME_MAX} characters")
    if (req.options.get("event_type_set") or "").strip() and not cm:
        raise ApiError(400, "set_without_model", "Only a load with a configurable model has an event type set")
    set_name, category = _model_set(entry, cm, req.options.get("event_type_set"), req.options.get("event_category"))
    # the other models of the load: each one's event types go into a set and a category of its own. The model
    # above is the one the patrols and incidents are recorded against. An entry with no configurable model
    # is the whole data model, which a load takes beside its configurable models, once.
    more = req.options.get("more_models")
    if more is None:
        more = []
    if not isinstance(more, list) or not all(isinstance(x, dict) for x in more) or len(more) > len(models):
        raise ApiError(400, "more_models_invalid", "The other models must be a list of models of this conservation area")
    # history by model: each observation goes to the event types of the model it belongs to, and the load
    # can leave some of it out. Without it the model above takes all the history, as a load always did.
    history = req.options.get("history")
    by_model = history == "by_model"
    if history is not None and not by_model:
        raise ApiError(400, "history_invalid", "History is recorded against one model, or routed by model")
    choices = [req.options] + [x for x in more if "skip_categories" in x]
    keeps_empty = req.options.get("patrols_without_observations")
    if not by_model and (any(x.get("skip_categories") is not None for x in choices) or keeps_empty is not None):
        raise ApiError(400, "history_invalid", "Choosing what history to load needs history routed by model")
    # the base data model is the load's first model: it takes what no other model has, so every observation has an
    # event type to go to
    if by_model and (scope == "datamodel" or model_only or cm or not any(x.get("configurable_model") for x in more)):
        raise ApiError(400, "history_invalid", "History can be routed by model only when the load takes the base data model first, a configurable model, and history")
    if keeps_empty is not None and not isinstance(keeps_empty, bool):
        raise ApiError(400, "history_invalid", "Whether to load patrols with no observations is yes or no")

    def skipped(x) -> list:
        skip = x.get("skip_categories")
        if skip is None:
            return []
        if not isinstance(skip, list) or len(skip) > SKIP_CATEGORIES_MAX or not all(isinstance(h, str) and h.strip() for h in skip):
            raise ApiError(400, "skip_categories_invalid", "The categories to leave out must be a list of category keys")
        return sorted({h.strip() for h in skip})
    first_skip = skipped(req.options) if by_model else []
    more_models, seen_models, seen_sets = [], {cm}, {set_key(set_name)} if set_name else set()
    for x in more:
        other = x.get("configurable_model")
        if other is not None and (not isinstance(other, str) or other not in models):
            raise ApiError(400, "unknown_model", "Unknown configurable model")
        if other in seen_models:
            raise ApiError(400, "model_repeated", "A load takes each model once")
        if other is None and x.get("event_type_set") is not None and (not isinstance(x["event_type_set"], str) or x["event_type_set"].strip()):
            raise ApiError(400, "set_without_model", "Only a load with a configurable model has an event type set")
        other_set, other_category = _model_set(entry, other, x.get("event_type_set"), x.get("event_category"))
        if other_set and set_key(other_set) in seen_sets:
            raise ApiError(400, "event_type_set_repeated", "Each configurable model of a load needs an event type set name of its own",
                           name=other_set)
        seen_models.add(other)
        if other_set:
            seen_sets.add(set_key(other_set))
        more_models.append({"configurable_model": other, "event_type_set": other_set, "event_category": other_category,
                            **({"skip_categories": skipped(x)} if by_model else {})})
    # event types and dropdown options the site already has: left as they are, unless the load is to update them from SMART
    existing = req.options.get("existing_event_types")
    if existing is None:
        existing = "keep"
    if existing not in ("keep", "update"):   # `in` on a tuple of strings: a list or a number is simply not there
        raise ApiError(400, "existing_event_types_invalid", "Event types already on the site are either kept or updated")
    store = get_store()
    load_id = store.create_load({
        "dataset_id": id, "ca_id": req.ca_id, "site_id": site["id"], "owner_uid": user["uid"], "owner_email": user["email"],
        "options": {"language": language, "configurable_model": cm, "event_type_set": set_name,
                    **({"more_models": more_models} if more_models else {}),
                    **({"history": "by_model", "skip_categories": first_skip,
                        "patrols_without_observations": True if keeps_empty is None else keeps_empty} if by_model else {}),
                    "roster_group": None if model_only else (req.options.get("roster_group") or "").strip() or None,
                    "event_category": category, "existing_event_types": existing, "scope": scope, "since": since, "until": until,
                    **({"model_only": True} if model_only else {})},
        "status": "planning", "stage": None, "claimed_at": now(),   # created holding its slot: no claim race
        "created_at": now(), "updated_at": now(), "continuations": 0,
        "plan": None, "findings": [], "progress": None, "log_tail": None, "error": None})
    if load_id is None:
        raise ApiError(409, "load_active", "A load of this conservation area into that site is already active")
    _launch(load_id, "plan")
    return _load_public(store.get_load(load_id), user)


@app.get("/api/datasets/{id}/loads")
async def list_loads(id: str, user=Depends(current_user)):
    dataset = _load(id, user, view=True)
    _viewing(dataset, user, "dataset")
    docs = get_store().list_loads(id)
    docs.sort(key=lambda d: d.get("created_at", ""), reverse=True)
    # the list shows a line per load: the page-sized fields stay with GET /api/loads/{id}
    return [{k: v for k, v in _load_public(d, user, dataset).items() if k not in LOAD_DETAIL_ONLY} for d in docs]


@app.get("/api/loads/{id}")
async def get_load(id: str, user=Depends(current_user)):
    doc = _load_load(id, user, view=True)
    out = _load_public(doc, user)
    if out["access"] == "support":
        _record_view(user, "load", id, doc.get("owner_email") or "")
    return out


def _stale(doc: dict) -> bool:
    """Its job was killed outright and the hold has lapsed."""
    return doc.get("status") in LOAD_ACTIVE and not load_in_progress(doc)


def _needs_site(doc: dict, user: dict):
    """Run and replan write (or plan writing) with the site owner's token, so
    the site's sharing applies as well as the dataset's."""
    site = get_store().get_site(doc.get("site_id", ""))
    if not site:
        raise ApiError(409, "site_removed", "The site was removed; register it again and start a new load")
    if not can_read(site, user):
        raise ApiError(403, "site_no_access", "You do not have access to that site")


@app.post("/api/loads/{id}/run")
def run_load(id: str, user=Depends(current_user)):
    doc = _load_load(id, user)
    if not (doc.get("status") in ("planned", "needs_attention") or _stale(doc)):
        raise ApiError(409, "load_cannot_run", f"A {doc.get('status')} load cannot be run; plan it again first", status=doc.get("status"))
    _needs_site(doc, user)
    _start(id, "run", "queued")
    return _load_public(get_store().get_load(id), user)


@app.post("/api/loads/{id}/replan")
def replan_load(id: str, user=Depends(current_user)):
    doc = _load_load(id, user)
    if not (doc.get("status") in ("planned", "needs_attention", "failed", "done") or _stale(doc)) or load_in_progress(doc):
        raise ApiError(409, "load_cannot_plan", f"A {doc.get('status')} load cannot be planned again now", status=doc.get("status"))
    _needs_site(doc, user)
    _start(id, "plan", "planning")
    return _load_public(get_store().get_load(id), user)


@app.delete("/api/loads/{id}")
async def delete_load(id: str, user=Depends(current_user)):
    doc = _load_load(id, user)
    if load_in_progress(doc):
        raise ApiError(409, "load_delete_running", "Wait for the load to stop before deleting it")
    get_store().delete_load(id)
    return {"ok": True}


@app.get("/api/loads/{id}/files/{name}")
async def load_file(id: str, name: str, user=Depends(current_user)):
    doc = _load_load(id, user, view=True)
    try:
        found = get_store().get_load_file(doc["dataset_id"], id, name)
    except ValueError:
        raise ApiError(400, "bad_path", "Bad path")
    if not found:
        raise ApiError(404, "not_found", "Not found")
    dataset = get_store().get(doc["dataset_id"])
    if dataset and access(dataset, user) == "support":   # the file as the store resolved it, not as the caller spelled it
        _record_view(user, "load_file", f"{id}/{safe_relpath(name)}", doc.get("owner_email") or "")
    chunks, size, ctype = found
    return StreamingResponse(chunks, media_type=ctype, headers={"Content-Length": str(size)})


@app.get("/d/{id}")
async def site_root_redirect(id: str):
    return RedirectResponse(url=f"/d/{id}/")


@app.get("/d/{id}/")
async def site_index(id: str, user=Depends(current_user)):
    doc = _load(id, user, view=True)
    _viewing(doc, user, "browser")
    if doc.get("status") != "ready":
        raise ApiError(409, "dataset_status", f"Dataset is {doc.get('status')}", status=doc.get("status"))
    return FileResponse(BROWSER, media_type="text/html")


@app.get("/d/{id}/{path:path}")
async def site_file(id: str, path: str, user=Depends(current_user)):
    _viewing(_load(id, user, view=True), user, "browser")
    if path in ("", "index.html"):
        return FileResponse(BROWSER, media_type="text/html")
    if path == "quirks.html" and QUIRKS.is_file():
        return FileResponse(QUIRKS, media_type="text/html")
    # the path is cleaned once, as the store cleans it, and that one spelling is both what is read and
    # what decides the headers: a spelling the store accepts and the check does not (./export/...) would
    # serve an export file as a page
    try:
        rel = safe_relpath(path)
        found = get_store().open_site_file(id, rel)
    except ValueError:
        raise ApiError(400, "bad_path", "Bad path")
    if not found:
        raise ApiError(404, "not_found", "Not found")
    chunks, size, ctype = found
    headers = {"Content-Length": str(size), "Cache-Control": "private, max-age=3600"}
    if rel == "export" or rel.startswith("export/"):
        headers.update(_download_headers(rel))
    return StreamingResponse(chunks, media_type=ctype, headers=headers)


_PLAIN_NAME = re.compile(r"[A-Za-z0-9._-]+")


def _download_headers(path: str) -> dict:
    """A dataset's export files are downloads, never pages. A model dataset's XML is its uploader's own
    bytes: shown as a page from this origin, a script in it would run as whoever opened the link. So the
    browser is told to save the file, not to guess another type for it, and to run nothing in it."""
    name = path.rsplit("/", 1)[-1]
    disposition = f'attachment; filename="{name}"' if _PLAIN_NAME.fullmatch(name) else "attachment"
    return {"Content-Disposition": disposition, "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'"}
