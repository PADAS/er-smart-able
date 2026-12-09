"""Read the data model files in an uploaded zip: one DataModel and any number of
ConfigurableModels, found by their root element, whatever the file names or folders.

Nothing here re-serialises XML: each ModelFile keeps the uploaded bytes, and the
parsed root is for reading only. `export/` does not import `web/`; the set-name
normalisation below is held equal to `web/findings.py` by a test.
"""
from __future__ import annotations

import io
import json
import lzma
import math
import shutil
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import xml.parsers.expat
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable, List, Optional

MODEL_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/PADAS/er-smart-able/configurable-model")
MAX_KEYS_NAMED = 5


class ModelRefusal(ValueError):
    """str(e) is the message shown to the person."""


@dataclass(frozen=True)
class ModelFile:
    name: str            # the file's base name in the upload
    data: bytes          # exactly as uploaded
    root: ET.Element     # parsed, for reading only


@dataclass(frozen=True)
class ConfigurableModel:
    uuid: str            # 32 hex, from cm_uuid(label)
    label: str
    default_language: Optional[str]
    file: ModelFile


@dataclass(frozen=True)
class ModelUpload:
    datamodel: ModelFile
    models: List[ConfigurableModel]     # sorted by label
    languages: List[str]                # the data model's, in file order
    default_language: str
    ignored: List[str]                  # names of files not read, for the log


def local(tag: str) -> str:
    """'{ns}DataModel' -> 'DataModel'."""
    return tag.rsplit("}", 1)[-1]


def cm_uuid(label: str) -> str:
    normal = " ".join(unicodedata.normalize("NFKC", label).casefold().split())
    return uuid.uuid5(MODEL_NAMESPACE, normal).hex


def _parts(name: str) -> List[str]:
    return [p for p in name.replace("\\", "/").split("/")]


def is_backup(names: Iterable[str]) -> bool:
    """True when the names are those of a SMART backup rather than model files."""
    bases = set()
    folders = set()
    for n in names:
        parts = _parts(n)
        bases.add(parts[-1])
        folders.update(parts[:-1])
    return ("service.properties" in bases and "seg0" in folders) \
        or ("conservationarea.dat" in bases and "database" in folders)


def _is_junk(name: str) -> bool:
    parts = _parts(name)
    return parts[-1].startswith("._") or "__MACOSX" in parts[:-1]


MAX_MODEL_BYTES = 50 * 1024 * 1024   # a model file larger than this is not read to find its root, nor taken in
MAX_TOTAL_BYTES = 4 * MAX_MODEL_BYTES  # what the intake reads of one upload, all files together, uncompressed
MAX_DEPTH = 100                        # element nesting; the builders below walk the trees recursively


def holds_model_xml(source) -> bool:
    """Whether the zip holds at least one .xml file, not macOS metadata, whose root element is a
    DataModel or a ConfigurableModel. `source` is a path, an open seekable file or a ZipFile; only the
    directory and the start of each candidate file are read."""
    try:
        if isinstance(source, zipfile.ZipFile):
            return _lists_model(source)
        with zipfile.ZipFile(source) as z:
            return _lists_model(z)
    except (zipfile.BadZipFile, OSError):
        return False


def _root_is_model(z: zipfile.ZipFile, info: zipfile.ZipInfo) -> bool:
    try:
        with z.open(info) as f:
            _, root = next(ET.iterparse(f, events=("start",)))
        return local(root.tag) in ("DataModel", "ConfigurableModel")
    # an entry that cannot be read or parsed, whatever the reason, is not a model: this check only recognises
    # model files, and must never be what fails a job (a backup's own extraction refuses a bad zip itself)
    except (ET.ParseError, StopIteration, LookupError, ValueError, zipfile.BadZipFile, OSError, EOFError,
            RuntimeError, NotImplementedError, zlib.error, lzma.LZMAError):
        return False


def _lists_model(z: zipfile.ZipFile) -> bool:
    return any(not i.is_dir() and i.filename.lower().endswith(".xml") and not _is_junk(i.filename)
               and i.file_size <= MAX_MODEL_BYTES and _root_is_model(z, i)
               for i in z.infolist())


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):g}"


def _read(z: zipfile.ZipFile, info: zipfile.ZipInfo, read_so_far: List[int]) -> bytes:
    """The entry's bytes, once its declared size is known to be within the caps. zipfile never returns
    more than the declared size, so the declared sizes bound what is held in memory."""
    base = _parts(info.filename)[-1]
    if info.file_size > MAX_MODEL_BYTES:
        raise ModelRefusal(f"{base} is larger than {_mb(MAX_MODEL_BYTES)} MB uncompressed, "
                           "too large to be a data model file.")
    read_so_far[0] += info.file_size
    if read_so_far[0] > MAX_TOTAL_BYTES:
        raise ModelRefusal(f"The files to read in the zip add up to more than {_mb(MAX_TOTAL_BYTES)} MB "
                           "uncompressed, too large to be a set of data model files.")
    try:
        return z.read(info)
    except NotImplementedError:   # a compression method zipfile cannot read; a RuntimeError, so caught first
        raise ModelRefusal(f"{base} is compressed in a way that cannot be read. "
                           "Make the zip again with ordinary (deflate) compression.")
    except RuntimeError:   # zipfile's refusal of an encrypted entry
        raise ModelRefusal(f"{base} is protected by a password in the zip. Make the zip again without a password.")
    except (zlib.error, lzma.LZMAError, zipfile.BadZipFile, EOFError, OSError):
        raise ModelRefusal(f"{base} is damaged in the zip and cannot be read. Make the zip again.")


def _collect(z: zipfile.ZipFile, prefix: str, depth: int, found: List[tuple], ignored: List[str],
             read_so_far: List[int]) -> None:
    for info in z.infolist():
        if info.is_dir():
            continue
        name = info.filename
        shown = prefix + name
        low = name.lower()
        if _is_junk(name):
            ignored.append(shown)
        elif low.endswith(".xml"):
            found.append((_parts(name)[-1], _read(z, info, read_so_far)))
        elif low.endswith(".zip") and depth == 0:
            data = _read(z, info, read_so_far)
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as inner:
                    _collect(inner, shown + "/", depth + 1, found, ignored, read_so_far)
            except zipfile.BadZipFile:
                raise ModelRefusal(f"{_parts(name)[-1]} is not a readable zip file.")
        else:
            ignored.append(shown)


def _label(root: ET.Element, default: Optional[str], filename: str) -> str:
    names = [e for e in root if local(e.tag) == "name"]
    if default:
        for e in names:
            if e.get("language_code") == default and (e.get("value") or "").strip():
                return e.get("value").strip()
    for e in names:
        if (e.get("value") or "").strip():
            return e.get("value").strip()
    return PurePosixPath(filename).stem


def _model_default(root: ET.Element) -> Optional[str]:
    for langs in (e for e in root if local(e.tag) == "languages"):
        for e in langs:
            if e.get("is_default") == "true" and e.get("code"):
                return e.get("code")
    return None


def _dm_languages(root: ET.Element) -> List[str]:
    out: List[str] = []
    for langs in (e for e in root if local(e.tag) == "languages"):
        for e in langs:
            if e.get("code") and e.get("code") not in out:
                out.append(e.get("code"))
    return out


def _dm_keys(root: ET.Element) -> tuple:
    """Category keys and attribute keys as the export writes them: a plain `key`
    on <category> and <attribute>. The data model carries no hkeys."""
    cats, attrs = set(), set()
    for e in root.iter():
        if e.get("key") is None:
            continue
        if local(e.tag) == "category":
            cats.add(e.get("key"))
        elif local(e.tag) == "attribute":
            attrs.add(e.get("key"))
    return cats, attrs


def _depth(root: ET.Element) -> int:
    """How deeply elements nest, counted without recursion."""
    deepest, stack = 0, [(root, 1)]
    while stack:
        e, d = stack.pop()
        deepest = max(deepest, d)
        stack.extend((c, d + 1) for c in e)
    return deepest


# what every SMART model export's namespace starts with, whatever its version (xml/1.0/dataentry,
# xml/1.1/datamodel)
SMART_NS = "http://www.smartconservationsoftware.org/xml/"


def _preflight(name: str, data: bytes) -> None:
    """Refuse a file that holds what no SMART model export holds, before anything is built from it.

    A SMART export is elements of one namespace, SMART's own, and nothing else. These files are stored and served
    as they were uploaded, so the three things refused here are the ones that could make a browser, or
    a later reader of the file, do more than read it: a document type (entity definitions), a
    processing instruction (a stylesheet a browser would run), and an element of another namespace
    (XHTML or SVG, which a browser draws and scripts). Comments are harmless and stay.
    A file that is not well-formed, or in an encoding the parser lacks, is left for the parse that
    follows to refuse, with its own message."""
    found: List[str] = []
    root_ns: List[str] = []
    parser = xml.parsers.expat.ParserCreate(namespace_separator=" ")

    def doctype(*_):
        found.append(f"{name} has a document type declaration, which a SMART export never has.")

    def instruction(target, _data):
        found.append(f"{name} has a processing instruction ({target}), which a SMART export never has.")

    def element(tag, _attrs):
        ns, _, bare = tag.rpartition(" ")
        if not root_ns:
            root_ns.append(ns)
            # one namespace throughout is not enough: a root in the XHTML namespace makes every element
            # inside it XHTML. A file with no namespace at all is inert, and is left to the checks after
            if ns and not ns.startswith(SMART_NS):
                found.append(f"{name} is not a SMART export: its root element is in the namespace {ns}, not one of SMART's.")
        elif ns != root_ns[0]:
            found.append(f"{name} has an element that is not part of a SMART data model ({bare}). "
                         "Export the file from SMART again and upload it as it is.")

    parser.StartDoctypeDeclHandler, parser.ProcessingInstructionHandler, parser.StartElementHandler = doctype, instruction, element
    try:
        parser.Parse(data, True)
    except (xml.parsers.expat.ExpatError, LookupError, ValueError):
        pass   # what was found before the error still counts; the parse that follows names the error
    if found:
        raise ModelRefusal(found[0])


def read_upload(zip_path) -> ModelUpload:
    """`zip_path` is a path, or a file open for reading at any position: the job passes the upload as
    the store opens it, so a zip that turns out to be a backup of many GB is never copied whole."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            if is_backup(i.filename for i in z.infolist()):
                raise ModelRefusal("This zip is a SMART backup, not a set of data model files. Upload it as a backup, in a new dataset.")
            found: List[tuple] = []
            ignored: List[str] = []
            _collect(z, "", 0, found, ignored, [0])
    except zipfile.BadZipFile:
        raise ModelRefusal("The upload is not a readable zip file.")

    datamodels: List[ModelFile] = []
    cms: List[ModelFile] = []
    for name, data in found:
        _preflight(name, data)
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            raise ModelRefusal(f"{name} is not well-formed XML.")
        except (LookupError, ValueError):   # an unknown encoding, or a multi-byte one expat cannot read
            raise ModelRefusal(f"{name} is in a text encoding that cannot be read. Save it as UTF-8.")
        if _depth(root) > MAX_DEPTH:
            raise ModelRefusal(f"{name} is nested too deeply (more than {MAX_DEPTH} levels) to be a data model file.")
        kind = local(root.tag)
        mf = ModelFile(name, data, root)
        if kind == "DataModel":
            datamodels.append(mf)
        elif kind == "ConfigurableModel":
            cms.append(mf)
        else:
            raise ModelRefusal(f"{name} has the root element {kind}; "
                               f"expected DataModel or ConfigurableModel.")
    if not datamodels:
        raise ModelRefusal("The zip holds no data model (an XML file whose root is DataModel).")
    if len(datamodels) > 1:
        raise ModelRefusal("The zip holds more than one data model: "
                           + ", ".join(d.name for d in datamodels) + ".")
    dm = datamodels[0]
    languages = _dm_languages(dm.root)
    if not languages:
        raise ModelRefusal(f"The data model {dm.name} lists no languages.")
    for e in dm.root.iter():
        if local(e.tag) in ("category", "attribute") and e.get("key") is None:
            raise ModelRefusal(f"The data model {dm.name} cannot be read: a {local(e.tag)} has no key.")
    cat_keys, attr_keys = _dm_keys(dm.root)

    models: List[ConfigurableModel] = []
    seen = {}
    for mf in cms:
        default = _model_default(mf.root)
        label = _label(mf.root, default, mf.name)
        u = cm_uuid(label)
        if u in seen:
            first, first_label = seen[u]
            raise ModelRefusal(f"Two configurable models are named {first_label.strip()!r}: {first} and {mf.name}.")
        seen[u] = (mf.name, label)
        missing: List[str] = []
        for e in mf.root.iter():
            for attr, have, what in (("categoryKey", cat_keys, "category"), ("attributeKey", attr_keys, "attribute")):
                k = e.get(attr)
                if k is not None and k not in have and f"{what} {k!r}" not in missing:
                    missing.append(f"{what} {k!r}")
        if missing:
            more = len(missing) - MAX_KEYS_NAMED
            shown = ", ".join(missing[:MAX_KEYS_NAMED]) + (f" and {more} more" if more > 0 else "")
            raise ModelRefusal(f"The model {label!r} ({mf.name}) names keys the data model does not have: {shown}.")
        models.append(ConfigurableModel(u, label, default, mf))
    models.sort(key=lambda m: (m.label.casefold(), m.label))

    wanted = {m.default_language for m in models if m.default_language}
    default_language = next(iter(wanted)) if len(wanted) == 1 and next(iter(wanted)) in languages else languages[0]
    return ModelUpload(dm, models, languages, default_language, ignored)


# datamodel.json fields the model XML cannot give. The table builder's values for them come
# from rows the XML does not carry; this builder returns null or an empty value instead.
NOT_IN_XML = (
    "ca",                    # the conservation area uuid: the files do not carry one
    "ca_name",               # the area's name: the files carry none, so the id stands in
    "languages.labels",      # label coverage: the table builder also counts transports, mandates,
    "languages.missing",     # stations, ranks and teams; this builder counts model elements only
    "languages.default",     # the table's flag is the area's default; the XML's is a guess from the models
    "dir",                   # set by the export step after the build, where the XML is written; never by the builder
    "configurable_models.uuid",   # the table's own uuid; here it is cm_uuid(label), a name-derived one
    "configurable_models.file",   # named after that uuid; models are compared by label
)


def _kids(e: ET.Element, tag: str) -> List[ET.Element]:
    return [c for c in e if local(c.tag) == tag]


def _names(e: ET.Element) -> dict:
    return {n.get("language_code"): n.get("value") for n in _kids(e, "names") + _kids(e, "name")
            if n.get("language_code") and n.get("value") is not None}


def _pick(labels: dict, default: str) -> Optional[str]:
    """The label in the default language, else the first one: as `Labels.get` does."""
    if not labels:
        return None
    return labels[default] if default in labels else next(iter(labels.values()))


def _bare(u: Optional[str]) -> Optional[str]:
    """A uuid as the tables hold it: 32 hex, no hyphens (the XML writes them hyphenated)."""
    return u.replace("-", "").lower() if u else None


def _number(text: Optional[str]) -> Optional[float]:
    """A display-only bound: a value that is not a number is shown as none."""
    try:
        value = float(text) if text is not None and text.strip() else None
    except ValueError:
        return None
    # Infinity and NaN are numbers to Python and not to JSON: written out, the browser refuses the whole file
    return value if value is not None and math.isfinite(value) else None


def _coverage(root: ET.Element, languages: List[str], default: str) -> List[dict]:
    elements = [e for e in root.iter() if local(e.tag) in ("category", "attribute", "values", "tree", "children")
                and e.get("key") is not None]
    out = []
    for code in languages:
        have = sum(1 for e in elements if code in _names(e))
        out.append({"code": code, "default": code == default, "labels": have, "missing": len(elements) - have})
    return out


def _tree_nodes(e: ET.Element, tag: str, default: str) -> list:
    out = []
    for n in _kids(e, tag):
        labels = _names(n)
        out.append({"key": n.get("key"), "hkey": None, "labels": labels, "label": _pick(labels, default),
                    "active": n.get("isactive") == "true", "icon": n.get("iconkey"), "children": _tree_nodes(n, "children", default)})
    return out


def _set_hkeys(nodes: list, prefix: str) -> None:
    for n in nodes:
        n["hkey"] = f"{prefix}{n['key']}."
        _set_hkeys(n["children"], n["hkey"])


def build_datamodel_json(upload: ModelUpload, ca_id: str) -> dict:
    """The Data model tab's document, built from the XML alone. Same keys and shapes as
    `export.datamodel_json.build_datamodel_json`; what the XML cannot give is listed in
    NOT_IN_XML."""
    default = upload.default_language
    root = upload.datamodel.root

    attrs: dict = {}
    for a in (e for e in _kids(root, "attributes") for e in _kids(e, "attribute")):
        labels = _names(a)
        kind = (a.get("type") or "").strip()
        qa = next(iter(_kids(a, "qa_minmax")), None)
        lo = _number(next((c.text for c in qa if local(c.tag) == "MinValue"), None)) if qa is not None else None
        hi = _number(next((c.text for c in qa if local(c.tag) == "MaxValue"), None)) if qa is not None else None
        rx = next(iter(_kids(a, "qa_regex")), None)
        if kind == "TREE":
            options = _tree_nodes(a, "tree", default)
            _set_hkeys(options, "")
        else:
            options = []
            for v in _kids(a, "values"):
                vl = _names(v)
                options.append({"key": v.get("key"), "labels": vl, "label": _pick(vl, default),
                                "active": v.get("isactive") == "true", "icon": v.get("iconkey")})
        attrs[a.get("key")] = {"labels": labels, "label": _pick(labels, default), "type": kind,
                               "required": a.get("isrequired") == "true", "icon": a.get("iconkey"),
                               "min": lo, "max": hi, "regex": ((rx.text or "") if rx is not None else None),
                               "aggregations": [g.get("aggregation") for g in _kids(a, "aggregations")],
                               "options": options}
    attrs = dict(sorted(attrs.items()))

    cat_hkeys: dict = {}

    def cnodes(parent: ET.Element, prefix: str) -> list:
        out = []
        for c in _kids(parent, "category"):
            key = c.get("key")
            hkey = f"{prefix}{key}."
            cat_hkeys[key] = hkey
            labels = _names(c)
            out.append({"key": key, "hkey": hkey, "labels": labels, "label": _pick(labels, default),
                        "multiple": c.get("ismultiple") == "true", "active": c.get("isactive") == "true",
                        "icon": c.get("iconkey"),
                        "attributes": [{"key": r.get("attributekey"), "active": r.get("isactive") == "true", "order": i}
                                       for i, r in enumerate(_kids(c, "attributes"))],
                        "children": cnodes(c, hkey)})
        return out

    categories: list = []
    for holder in _kids(root, "categories"):
        categories += cnodes(holder, "")

    models = []
    for m in upload.models:
        cm = m.file.root
        configs = {}
        for c in _kids(cm, "attributeConfig"):
            kept = [i.get("keyRef") for i in _kids(c, "listItem") if i.get("isActive") == "true"]

            def walk(e: ET.Element, tag: str) -> None:
                for t in _kids(e, tag):
                    if t.get("isActive") == "true":
                        kept.append(t.get("hkeyRef"))
                    walk(t, "children")
            walk(c, "treeNode")
            configs[c.get("id")] = kept

        def nnodes(parent: ET.Element) -> list:
            out = []
            for n in _kids(parent, "node"):
                key = n.get("categoryKey")
                label = _pick(_names(n), default)
                out.append({"label": label, "category": n.get("categoryHkey") if key else None,
                            "attributes": [{"key": a.get("attributeKey"), "config": _bare(a.get("configId")),
                                            "options": configs.get(a.get("configId"), [])}
                                           for a in _kids(n, "attribute")],
                            "children": nnodes(n)})
            return out

        holder = next(iter(_kids(cm, "nodes")), None)
        models.append({"uuid": m.uuid, "label": m.label, "file": f"configurable_model_{m.uuid}.xml",
                       "nodes": nnodes(holder) if holder is not None else []})

    return {"ca": None, "ca_id": ca_id, "ca_name": ca_id, "dir": None, "default_language": default,
            "languages": _coverage(root, upload.languages, default),
            "categories": categories, "attributes": attrs, "configurable_models": models,
            "files": {"datamodel": "datamodel.xml"}}


DATA_FORMAT = 2   # what browse/build_browser_data.sql stamps; a test holds the two equal


def _count_categories(nodes: list) -> int:
    return sum(1 + _count_categories(n["children"]) for n in nodes)


def write_dataset(upload: ModelUpload, ca_id: str, out: Path, index_html: Path) -> dict:
    """Write out/export/<ca_id>/ (the uploaded XML, unchanged, and datamodel.json) and out/site/
    (the page, its data and a copy of the XML). Returns what the job stores: the export entry,
    the conservation areas and the counts."""
    out = Path(out)
    export_dir = out / "export" / ca_id
    site = out / "site"
    site_export = site / "export" / ca_id
    site_data = site / "data"
    for d in (export_dir, site_export, site_data):
        d.mkdir(parents=True, exist_ok=True)

    files = [("datamodel.xml", upload.datamodel.data)]
    files += [(f"configurable_model_{m.uuid}.xml", m.file.data) for m in upload.models]
    for name, data in files:
        (export_dir / name).write_bytes(data)
        (site_export / name).write_bytes(data)

    doc = build_datamodel_json(upload, ca_id)
    doc["dir"] = ca_id
    (export_dir / "datamodel.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    (site_data / "datamodel.json").write_text(json.dumps([doc], ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")

    cas = [{"u": None, "id": ca_id, "n": ca_id}]
    # the keys the page reads from meta before it opens a tab, empty: there is no database behind this
    meta = {"model_only": True, "data_format": DATA_FORMAT, "generated": "", "db_version": None, "cas": cas,
            "patrols": 0, "waypoints": 0, "observations": 0, "employees": 0}
    (site_data / "meta.json").write_text(json.dumps([meta]) + "\n", encoding="utf-8")
    shutil.copyfile(index_html, site / "index.html")

    entry = {"ca_id": ca_id, "dir": ca_id, "name": ca_id, "languages": list(upload.languages),
             "default_language": upload.default_language,
             "configurable_models": [{"uuid": m.uuid, "label": m.label} for m in upload.models],
             "patrols": 0, "waypoints": 0, "incidents": 0, "observations": 0, "attachments": 0,
             "attachment_kinds": {}, "timezone": None, "model_only": True}
    return {"export": [entry], "cas": [{"id": ca_id, "n": ca_id}],
            "counts": {"categories": _count_categories(doc["categories"]), "attributes": len(doc["attributes"]),
                       "configurable_models": len(upload.models)}}
