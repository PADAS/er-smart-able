"""Read the data model files in an uploaded zip: one DataModel and any number of
ConfigurableModels, found by their root element, whatever the file names or folders.

Nothing here re-serialises XML: each ModelFile keeps the uploaded bytes, and the
parsed root is for reading only. `export/` does not import `web/`; the set-name
normalisation below is held equal to `web/findings.py` by a test.
"""
from __future__ import annotations

import io
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import zipfile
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


def holds_model_xml(zip_path: Path) -> bool:
    """Whether the zip holds at least one .xml file that is not macOS metadata."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            return any(not i.is_dir() and i.filename.lower().endswith(".xml") and not _is_junk(i.filename)
                       for i in z.infolist())
    except (zipfile.BadZipFile, OSError):
        return False


def _collect(z: zipfile.ZipFile, prefix: str, depth: int, found: List[tuple], ignored: List[str]) -> None:
    for info in z.infolist():
        if info.is_dir():
            continue
        name = info.filename
        shown = prefix + name
        low = name.lower()
        if _is_junk(name):
            ignored.append(shown)
        elif low.endswith(".xml"):
            found.append((_parts(name)[-1], z.read(info)))
        elif low.endswith(".zip") and depth == 0:
            try:
                with zipfile.ZipFile(io.BytesIO(z.read(info))) as inner:
                    _collect(inner, shown + "/", depth + 1, found, ignored)
            except zipfile.BadZipFile:
                raise ModelRefusal(f"{_parts(name)[-1]} is not a readable zip file.")
        else:
            ignored.append(shown)


def _label(root: ET.Element, default: Optional[str], filename: str) -> str:
    names = [e for e in root if local(e.tag) == "name"]
    if default:
        for e in names:
            if e.get("language_code") == default and e.get("value"):
                return e.get("value")
    for e in names:
        if e.get("value"):
            return e.get("value")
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


def read_upload(zip_path: Path) -> ModelUpload:
    try:
        with zipfile.ZipFile(zip_path) as z:
            if is_backup(i.filename for i in z.infolist()):
                raise ModelRefusal("This zip is a SMART backup, not a set of data model files. Upload it as a backup.")
            found: List[tuple] = []
            ignored: List[str] = []
            _collect(z, "", 0, found, ignored)
    except zipfile.BadZipFile:
        raise ModelRefusal("The upload is not a readable zip file.")

    datamodels: List[ModelFile] = []
    cms: List[ModelFile] = []
    for name, data in found:
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            raise ModelRefusal(f"{name} is not well-formed XML.")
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
