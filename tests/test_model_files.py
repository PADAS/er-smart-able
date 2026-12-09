from __future__ import annotations

import importlib
import io
import re
import sys
import unicodedata
import uuid
import zipfile
from pathlib import Path

import pytest

from export.model_files import (MODEL_NAMESPACE, ModelRefusal, cm_uuid, holds_model_xml, is_backup, local, read_upload)

ROOT = Path(__file__).parent.parent
DM_NS = "http://www.smartconservationsoftware.org/xml/1.1/datamodel"
CM_NS = "http://www.smartconservationsoftware.org/xml/1.0/dataentry"


def dm_xml(langs=("en",), ns=DM_NS, cats=("threats",), attrs=("armed",)):
    x = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    x += f'<DataModel xmlns="{ns}">' if ns else "<DataModel>"
    x += "<languages>" + "".join(f'<languages code="{c}"/>' for c in langs) + "</languages><attributes>"
    x += "".join(f'<attribute key="{a}" isrequired="false" type="BOOLEAN"/>' for a in attrs) + "</attributes><categories>"
    x += "".join(f'<category key="{c}" ismultiple="false" isactive="true"/>' for c in cats)
    return x + "</categories></DataModel>"


def cm_xml(label="Patrol form", default="en", langs=("en",), cat="threats", attr="armed", names=True):
    x = f'<ConfigurableModel xmlns="{CM_NS}" instantGps="false"><languages>'
    x += "".join(f'<language code="{c}" is_default="{"true" if c == default else "false"}"/>' for c in langs)
    x += "</languages>"
    if names and label:
        x += f'<name language_code="{default or langs[0]}" value="{label}" source="CM"/>'
    x += f'<nodes><node categoryKey="{cat}" categoryHkey="{cat}." dmUuid="x"><attribute attributeKey="{attr}" dmUuid="y"/></node></nodes>'
    return x + "</ConfigurableModel>"


def make_zip(tmp_path, files, name="up.zip"):
    p = tmp_path / name
    with zipfile.ZipFile(p, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return p


def test_a_data_model_alone(tmp_path):
    data = dm_xml().encode()
    up = read_upload(make_zip(tmp_path, {"dm.xml": data}))
    assert up.models == [] and up.languages == ["en"] and up.default_language == "en"
    assert up.datamodel.data == data and up.datamodel.name == "dm.xml"


def test_with_configurable_models(tmp_path):
    up = read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "b.xml": cm_xml("Zebra form"), "a.xml": cm_xml("Alpha form")}))
    assert [m.label for m in up.models] == ["Alpha form", "Zebra form"]
    for m in up.models:
        assert m.uuid == cm_uuid(m.label) and re.fullmatch(r"[0-9a-f]{32}", m.uuid)


def test_xml_in_folders_and_a_zip_inside(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("cm.xml", cm_xml("Inner form"))
        deeper = io.BytesIO()
        with zipfile.ZipFile(deeper, "w") as d:
            d.writestr("x.xml", cm_xml("Too deep"))
        z.writestr("deeper.zip", deeper.getvalue())
    up = read_upload(make_zip(tmp_path, {"a/b/dm.xml": dm_xml(), "inner.zip": inner.getvalue()}))
    assert [m.label for m in up.models] == ["Inner form"]
    assert up.ignored == ["inner.zip/deeper.zip"]


def test_mac_and_other_files_are_ignored(tmp_path):
    up = read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "__MACOSX/._x.xml": b"junk", ".DS_Store": b"", "notes.txt": b"hi"}))
    assert sorted(up.ignored) == [".DS_Store", "__MACOSX/._x.xml", "notes.txt"]


def test_a_bom_and_utf16_parse_and_bytes_are_kept(tmp_path):
    bom = b"\xef\xbb\xbf" + dm_xml().encode()
    u16 = cm_xml("Wide form").encode("utf-16")
    up = read_upload(make_zip(tmp_path, {"dm.xml": bom, "cm.xml": u16}))
    assert up.datamodel.data == bom and up.models[0].file.data == u16 and up.models[0].label == "Wide form"


@pytest.mark.parametrize("ns", ["http://www.smartconservationsoftware.org/xml/1.0/datamodel", DM_NS, ""])
def test_roots_match_in_any_namespace(tmp_path, ns):
    assert read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(ns=ns)})).datamodel.name == "dm.xml"


def test_cm_uuid_follows_the_set_name_rule(tmp_path, monkeypatch):
    assert cm_uuid("Mobile  Form") == cm_uuid("mobile form")
    monkeypatch.syspath_prepend(str(ROOT / "web"))
    sys.modules.pop("findings", None)
    findings = importlib.import_module("findings")
    names = ["Mobile  Form", "ÉCOLE Rapport", "Ｆｕｌｌ width", "  padded\tname ", "Straße"]
    for n in names:
        assert " ".join(unicodedata.normalize("NFKC", n).casefold().split()) == findings._normal_set_name(n)
        assert cm_uuid(n) == uuid.uuid5(MODEL_NAMESPACE, findings._normal_set_name(n)).hex


def test_an_unnamed_model_is_named_after_its_file(tmp_path):
    up = read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "patrol_form.xml": cm_xml(names=False)}))
    assert up.models[0].label == "patrol_form"


@pytest.mark.parametrize("dm_langs, models, expected", [
    (("en", "fr"), [("fr", ("en", "fr")), ("fr", ("en", "fr"))], "fr"),
    (("en", "fr"), [("fr", ("en", "fr")), ("en", ("en", "fr"))], "en"),
    (("en", "fr"), [("de", ("en", "de"))], "en"),
    (("fr", "en"), [], "fr"),
])
def test_default_language(tmp_path, dm_langs, models, expected):
    files = {"dm.xml": dm_xml(langs=dm_langs)}
    for i, (d, l) in enumerate(models):
        files[f"m{i}.xml"] = cm_xml(f"Form {i}", default=d, langs=l)
    assert read_upload(make_zip(tmp_path, files)).default_language == expected


def test_refusals_by_content(tmp_path):
    cases = {
        "no data model": {"cm.xml": cm_xml()},
        "more than one data model": {"a.xml": dm_xml(), "b.xml": dm_xml()},
        "broken.xml": {"dm.xml": dm_xml(), "broken.xml": "<DataModel><oops>"},
        "other.xml": {"dm.xml": dm_xml(), "other.xml": "<Other/>"},
        "Same": {"dm.xml": dm_xml(), "a.xml": cm_xml("Same"), "b.xml": cm_xml("same ")},
        "missing_cat": {"dm.xml": dm_xml(), "a.xml": cm_xml("Form A", cat="missing_cat")},
        "Upload it as a backup, in a new dataset.": {"service.properties": "x", "seg0/a.dat": "x", "dm.xml": dm_xml()},
    }
    for word, files in cases.items():
        with pytest.raises(ModelRefusal) as e:
            read_upload(make_zip(tmp_path, files, name=f"{abs(hash(word))}.zip"))
        assert word in str(e.value)
    with pytest.raises(ModelRefusal, match="Other"):
        read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "other.xml": "<Other/>"}, name="o.zip"))
    with pytest.raises(ModelRefusal, match="Form A"):
        read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "a.xml": cm_xml("Form A", attr="nope")}, name="p.zip"))


def test_refusal_names_at_most_five_keys(tmp_path):
    body = "".join(f'<node categoryKey="k{i}"/>' for i in range(8))
    cm = f'<ConfigurableModel><name language_code="en" value="Big"/>{body}</ConfigurableModel>'
    with pytest.raises(ModelRefusal) as e:
        read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "cm.xml": cm}))
    assert "k4" in str(e.value) and "k5" not in str(e.value) and "3 more" in str(e.value)


def test_is_backup():
    assert is_backup(["x/service.properties", "x/seg0/a.dat"])
    assert is_backup(["conservationarea.dat", "database/x"])
    assert not is_backup(["dm.xml", "a/cm.xml"])
    assert not is_backup(["service.properties"])


def test_holds_model_xml(tmp_path):
    assert holds_model_xml(make_zip(tmp_path, {"a/dm.xml": dm_xml()}))
    assert not holds_model_xml(make_zip(tmp_path, {"__MACOSX/._a.xml": dm_xml(), "n.txt": "x"}, name="n.zip"))
    (tmp_path / "bad.zip").write_bytes(b"nope")
    assert not holds_model_xml(tmp_path / "bad.zip")


def test_local():
    assert local("{http://x}DataModel") == "DataModel" and local("DataModel") == "DataModel"


def _without(doc, paths):
    """A copy of doc with every dotted path removed; a list is walked element by element."""
    def drop(node, parts):
        if isinstance(node, list):
            for item in node:
                drop(item, parts)
        elif isinstance(node, dict) and parts[0] in node:
            if len(parts) == 1:
                del node[parts[0]]
            else:
                drop(node[parts[0]], parts[1:])
    import copy
    out = copy.deepcopy(doc)
    for p in paths:
        drop(out, p.split("."))
    return out


def _exported(smart_parquet):
    import json
    from export.__main__ import main
    work = smart_parquet.parent
    assert main(["--work", str(work), "ALPHA"]) == 0
    d = work / "export" / "ALPHA"
    table = json.loads((d / "datamodel.json").read_text())
    files = {f.name: f.read_bytes() for f in d.glob("*.xml")}
    return table, files


def test_the_xml_builder_agrees_with_the_table_builder(smart_parquet, tmp_path):
    from export.model_files import NOT_IN_XML, build_datamodel_json
    table, files = _exported(smart_parquet)
    up = read_upload(make_zip(tmp_path, files))
    doc = build_datamodel_json(up, ca_id=table["ca_id"])
    assert _without(doc, NOT_IN_XML) == _without(table, NOT_IN_XML)
    assert [m["label"] for m in doc["configurable_models"]] == [m["label"] for m in table["configurable_models"]]
    assert doc["default_language"] == table["default_language"]
    assert [l["code"] for l in doc["languages"]] == [l["code"] for l in table["languages"]]


def test_what_xml_cannot_give(tmp_path):
    from export.model_files import build_datamodel_json
    up = read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(langs=("en", "fr")), "cm.xml": cm_xml("Patrol form")}))
    doc = build_datamodel_json(up, "MYCA")
    assert doc["ca"] is None and doc["dir"] is None and doc["ca_name"] == "MYCA" and doc["ca_id"] == "MYCA"
    # the model's elements only: one category and one attribute, named in neither language
    assert doc["languages"] == [{"code": "en", "default": True, "labels": 0, "missing": 2},
                                {"code": "fr", "default": False, "labels": 0, "missing": 2}]
    assert doc["files"] == {"datamodel": "datamodel.xml"}
    assert doc["configurable_models"][0]["file"] == f"configurable_model_{up.models[0].uuid}.xml"


def _upload_with_models(tmp_path, name="up.zip"):
    return read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(langs=("en", "fr")), "b.xml": cm_xml("Zebra form"),
                                           "a.xml": cm_xml("Alpha form")}, name=name))


def _index(tmp_path):
    p = tmp_path / "index.html"
    p.write_text("<html>page</html>")
    return p


def test_write_dataset_keeps_the_uploaded_bytes(tmp_path):
    from export.model_files import write_dataset
    up = _upload_with_models(tmp_path)
    out = tmp_path / "out"
    write_dataset(up, "MYCA", out, _index(tmp_path))
    want = {"datamodel.xml": up.datamodel.data}
    want.update({f"configurable_model_{m.uuid}.xml": m.file.data for m in up.models})
    for base in (out / "export" / "MYCA", out / "site" / "export" / "MYCA"):
        for name, data in want.items():
            assert (base / name).read_bytes() == data


def test_write_dataset_writes_no_bundle(tmp_path):
    from export.model_files import write_dataset
    write_dataset(_upload_with_models(tmp_path), "MYCA", tmp_path / "out", _index(tmp_path))
    assert not (tmp_path / "out" / "export" / "MYCA" / "bundle").exists()


def test_the_site_has_what_the_tab_reads(tmp_path):
    import json
    from export.model_files import write_dataset
    out = tmp_path / "out"
    idx = _index(tmp_path)
    write_dataset(_upload_with_models(tmp_path), "MYCA", out, idx)
    site = out / "site"
    assert (site / "index.html").read_bytes() == idx.read_bytes()
    meta = json.loads((site / "data" / "meta.json").read_text())
    assert isinstance(meta, list) and len(meta) == 1   # the page reads meta[0]
    assert meta[0]["model_only"] is True and meta[0]["data_format"] == 2
    assert meta[0]["cas"] == [{"u": None, "id": "MYCA", "n": "MYCA"}]
    doc = json.loads((out / "export" / "MYCA" / "datamodel.json").read_text())
    assert doc["dir"] == "MYCA"
    assert json.loads((site / "data" / "datamodel.json").read_text()) == [doc]
    assert sorted(f.name for f in (site / "data").iterdir()) == ["datamodel.json", "meta.json"]


def test_the_entry_is_what_the_load_dialog_reads(tmp_path):
    from export.model_files import write_dataset
    up = _upload_with_models(tmp_path)
    got = write_dataset(up, "MYCA", tmp_path / "out", _index(tmp_path))
    assert got["export"] == [{
        "ca_id": "MYCA", "dir": "MYCA", "name": "MYCA", "languages": ["en", "fr"], "default_language": "en",
        "configurable_models": [{"uuid": cm_uuid("Alpha form"), "label": "Alpha form"},
                                {"uuid": cm_uuid("Zebra form"), "label": "Zebra form"}],
        "patrols": 0, "waypoints": 0, "incidents": 0, "observations": 0, "attachments": 0,
        "attachment_kinds": {}, "timezone": None, "model_only": True}]
    assert got["cas"] == [{"id": "MYCA", "n": "MYCA"}]
    assert got["counts"] == {"categories": 1, "attributes": 1, "configurable_models": 2}


def test_the_entry_agrees_with_the_backup_path(smart_parquet, tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / "web"))
    import job
    from export.model_files import write_dataset
    import json
    from export.__main__ import main
    work = smart_parquet.parent
    site_data = work / "site" / "data"
    site_data.mkdir(parents=True)
    (site_data / "timezones.json").write_text(json.dumps({"default": "Asia/Manila", "byCa": {"ALPHA": "Asia/Manila"}}))
    assert main(["--work", str(work), "--site-data", str(site_data), "--source-kind", "backup", "--source-file", "x.zip"]) == 0
    d = work / "export" / "ALPHA"
    assert (d / "bundle" / "manifest.json").is_file()   # the real export, bundle included
    files = {f.name: f.read_bytes() for f in d.glob("*.xml")}
    backup = job.describe_export(work / "export")
    assert len(backup) == 1
    up = read_upload(make_zip(tmp_path, files))
    entry = write_dataset(up, "ALPHA", tmp_path / "out", _index(tmp_path))["export"][0]
    b = backup[0]
    assert entry["languages"] == b["languages"] and entry["default_language"] == b["default_language"]
    assert [c["label"] for c in entry["configurable_models"]] == [c["label"] for c in b["configurable_models"]]


def test_data_format_matches_the_sql():
    from export.model_files import DATA_FORMAT
    sql = (ROOT / "browse" / "build_browser_data.sql").read_text()
    assert DATA_FORMAT == int(re.search(r"(\d+)\s+AS data_format", sql).group(1))


def test_the_same_models_again_keep_their_uuids(tmp_path):
    from export.model_files import write_dataset
    up = _upload_with_models(tmp_path)
    runs = []
    for n in ("one", "two"):
        out = tmp_path / n
        e = write_dataset(up, "MYCA", out, _index(tmp_path))["export"][0]
        runs.append((e["configurable_models"], sorted(f.name for f in (out / "export" / "MYCA").iterdir())))
    assert runs[0] == runs[1]


def test_holds_model_xml_is_decided_by_the_root_element(tmp_path):
    cases = [({"cm.xml": cm_xml()}, True), ({"x/dm.xml": dm_xml(ns=None)}, True),
             ({"p.xml": "<project/>"}, False), ({"bad.xml": "<DataModel"}, False),
             ({"bad.xml": "<DataModel", "ok.xml": dm_xml()}, True), ({"n.txt": "x"}, False)]
    for n, (files, want) in enumerate(cases):
        p = make_zip(tmp_path, files, name=f"c{n}.zip")
        with open(p, "rb") as f:
            assert holds_model_xml(f) is want, files
        with zipfile.ZipFile(p) as z:
            assert holds_model_xml(z) is want, files
        assert holds_model_xml(p) is want, files


def test_holds_model_xml_skips_an_entry_too_large_to_be_a_model(tmp_path, monkeypatch):
    import export.model_files as mf
    monkeypatch.setattr(mf, "MAX_MODEL_BYTES", 10)
    assert not holds_model_xml(make_zip(tmp_path, {"dm.xml": dm_xml()}))


def test_holds_model_xml_is_false_for_a_file_that_is_not_a_zip():
    assert not holds_model_xml(io.BytesIO(b"not a zip"))


# --- what the intake reads is bounded by declared sizes ---

MB = 1024 * 1024


def _zeros_zip(path, files):
    """A deflated zip: large payloads of zeros compress to almost nothing."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items():
            z.writestr(n, d)
    return path


def _inner_zip(files):
    buf = io.BytesIO()
    _zeros_zip(buf, files)
    return buf.getvalue()


@pytest.fixture
def reads(monkeypatch):
    """The names of the zip entries read, with the cap lowered to 1 MB (and the total to 4 MB)."""
    import export.model_files as mf
    monkeypatch.setattr(mf, "MAX_MODEL_BYTES", MB)
    monkeypatch.setattr(mf, "MAX_TOTAL_BYTES", 4 * MB)
    seen = []
    real = zipfile.ZipFile.read

    def spy(self, name, pwd=None):
        seen.append(name.filename if isinstance(name, zipfile.ZipInfo) else name)
        return real(self, name, pwd)
    monkeypatch.setattr(zipfile.ZipFile, "read", spy)
    return seen


def test_the_total_cap_is_four_times_the_file_cap():
    import export.model_files as mf
    assert mf.MAX_TOTAL_BYTES == 4 * mf.MAX_MODEL_BYTES


def test_an_oversized_xml_is_refused_by_its_declared_size_unread(tmp_path, reads):
    p = _zeros_zip(tmp_path / "up.zip", {"dm.xml": dm_xml(), "huge.xml": b"\0" * (2 * MB)})
    with pytest.raises(ModelRefusal, match=r"huge\.xml .*larger than 1 MB"):
        read_upload(p)
    assert "huge.xml" not in reads


def test_an_oversized_inner_zip_is_refused_unread(tmp_path, reads):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:   # stored, not compressed: the inner zip itself is ~2 MB
        z.writestr("pad.bin", b"\0" * (2 * MB))
    inner = buf.getvalue()
    p = make_zip(tmp_path, {"dm.xml": dm_xml(), "inner.zip": inner})
    with pytest.raises(ModelRefusal, match=r"inner\.zip .*larger than 1 MB"):
        read_upload(p)
    assert "inner.zip" not in reads


def test_an_oversized_xml_inside_an_inner_zip_is_refused_unread(tmp_path, reads):
    inner = _inner_zip({"huge.xml": b"\0" * (2 * MB)})
    p = make_zip(tmp_path, {"dm.xml": dm_xml(), "inner.zip": inner})
    with pytest.raises(ModelRefusal, match=r"huge\.xml .*larger than 1 MB"):
        read_upload(p)
    assert "huge.xml" not in reads


def test_files_that_add_up_past_the_total_are_refused(tmp_path, reads):
    # five files each under the 1 MB cap, together past the 4 MB total; one sits in an inner zip
    pad = b"\0" * (900 * 1024)
    inner = _inner_zip({"e.xml": pad})
    p = _zeros_zip(tmp_path / "up.zip", {"a.xml": pad, "b.xml": pad, "c.xml": pad, "d.xml": pad, "inner.zip": inner})
    with pytest.raises(ModelRefusal, match=r"more than 4 MB"):
        read_upload(p)
    assert "e.xml" not in reads


# --- failures inside a file are refusals that name it ---

def _patch(data: bytes, sig: bytes, offset: int, value: bytes) -> bytes:
    """Set bytes at `offset` within the (single) header that starts with `sig`."""
    at = data.index(sig) + offset
    return data[:at] + value + data[at + len(value):]


def test_an_unknown_encoding_is_refused(tmp_path):
    bad = b'<?xml version="1.0" encoding="no-such-enc"?><ConfigurableModel/>'
    with pytest.raises(ModelRefusal, match=r"cm\.xml .*encoding"):
        read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "cm.xml": bad}))


def test_a_multibyte_encoding_expat_cannot_read_is_refused(tmp_path):
    bad = '<?xml version="1.0" encoding="Shift_JIS"?><ConfigurableModel/>'.encode("shift_jis")
    with pytest.raises(ModelRefusal, match=r"cm\.xml .*encoding"):
        read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "cm.xml": bad}))


def test_nesting_too_deep_is_refused(tmp_path):
    deep = "<category key=\"c\">" * 3000 + "</category>" * 3000
    dm = dm_xml().replace("<categories>", "<categories>" + deep)
    with pytest.raises(ModelRefusal, match=r"dm\.xml is nested too deeply"):
        read_upload(make_zip(tmp_path, {"dm.xml": dm}))


def test_an_encrypted_entry_is_refused(tmp_path):
    # Python cannot write an encrypted entry: the encrypted flag (bit 0) is set by hand in the
    # local header (flags at offset 6) and the central directory header (flags at offset 8)
    data = make_zip(tmp_path, {"dm.xml": dm_xml()}).read_bytes()
    data = _patch(data, b"PK\x03\x04", 6, b"\x01\x00")
    data = _patch(data, b"PK\x01\x02", 8, b"\x01\x00")
    (tmp_path / "enc.zip").write_bytes(data)
    with pytest.raises(ModelRefusal, match=r"dm\.xml .*password"):
        read_upload(tmp_path / "enc.zip")


def test_an_unsupported_compression_method_is_refused(tmp_path):
    # method 97 (WavPack), which zipfile cannot read: local header offset 8, central directory offset 10
    data = make_zip(tmp_path, {"dm.xml": dm_xml()}).read_bytes()
    data = _patch(data, b"PK\x03\x04", 8, b"\x61\x00")
    data = _patch(data, b"PK\x01\x02", 10, b"\x61\x00")
    (tmp_path / "odd.zip").write_bytes(data)
    with pytest.raises(ModelRefusal, match=r"dm\.xml .*compress"):
        read_upload(tmp_path / "odd.zip")


def test_a_corrupt_compressed_stream_is_refused(tmp_path):
    p = _zeros_zip(tmp_path / "up.zip", {"dm.xml": dm_xml()})
    data = p.read_bytes()
    start = 30 + len("dm.xml")   # the local header, then the name; writestr adds no extra field
    data = data[:start] + b"\xff" + data[start + 1:]   # a deflate block of the reserved type
    p.write_bytes(data)
    with pytest.raises(ModelRefusal, match=r"dm\.xml .*damaged"):
        read_upload(p)


def test_a_minmax_that_is_not_a_number_is_shown_as_none(tmp_path):
    from export.model_files import build_datamodel_json
    dm = dm_xml().replace('type="BOOLEAN"/>', 'type="NUMERIC"><qa_minmax><MinValue>low</MinValue>'
                                              '<MaxValue>12.5</MaxValue></qa_minmax></attribute>')
    doc = build_datamodel_json(read_upload(make_zip(tmp_path, {"dm.xml": dm})), "MYCA")
    assert doc["attributes"]["armed"]["min"] is None and doc["attributes"]["armed"]["max"] == 12.5


# --- well-formed but malformed ---

def test_a_blank_model_name_falls_back_to_the_file_name(tmp_path):
    up = read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "patrol_form.xml": cm_xml(label="   ")}))
    assert up.models[0].label == "patrol_form"


def test_a_model_name_is_stripped(tmp_path):
    up = read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "cm.xml": cm_xml(label="  Patrol form ")}))
    assert up.models[0].label == "Patrol form"


@pytest.mark.parametrize("what, dm", [
    ("category", dm_xml().replace("<categories>", '<categories><category ismultiple="false"/>')),
    ("attribute", dm_xml().replace("<attributes>", '<attributes><attribute type="TEXT"/>')),
])
def test_a_data_model_element_without_a_key_is_refused(tmp_path, what, dm):
    with pytest.raises(ModelRefusal, match=rf"dm\.xml.* {what} has no key"):
        read_upload(make_zip(tmp_path, {"dm.xml": dm}))


@pytest.mark.parametrize("bad", [
    b'<?xml version="1.0" encoding="no-such-enc"?><DataModel/>',                       # LookupError
    '<?xml version="1.0" encoding="Shift_JIS"?><DataModel/>'.encode("shift_jis"),     # ValueError: multi-byte
])
def test_holds_model_xml_is_false_for_an_xml_it_cannot_parse(tmp_path, bad):
    assert holds_model_xml(make_zip(tmp_path, {"x.xml": bad})) is False


def test_holds_model_xml_is_false_for_a_corrupt_compressed_xml(tmp_path):
    p = _zeros_zip(tmp_path / "up.zip", {"dm.xml": dm_xml()})
    data = p.read_bytes()
    start = 30 + len("dm.xml")
    p.write_bytes(data[:start] + b"\xff" + data[start + 1:])   # zlib.error: invalid block type
    assert holds_model_xml(p) is False


# --- findings of the review of the pull request ---

@pytest.mark.parametrize("bound", ["Infinity", "-inf", "NaN", "1e999"])
def test_a_bound_that_is_not_finite_is_shown_as_none_and_the_json_stays_strict(tmp_path, bound):
    """A bare Infinity or NaN in datamodel.json is not JSON: the browser's parser refuses the whole
    file, and the dataset is ready and cannot be opened."""
    import json
    from export.model_files import build_datamodel_json, write_dataset
    dm = dm_xml().replace('type="BOOLEAN"/>', f'type="NUMERIC"><qa_minmax><MinValue>1</MinValue>'
                                              f'<MaxValue>{bound}</MaxValue></qa_minmax></attribute>')
    upload = read_upload(make_zip(tmp_path, {"dm.xml": dm}))
    doc = build_datamodel_json(upload, "MYCA")
    assert doc["attributes"]["armed"]["max"] is None and doc["attributes"]["armed"]["min"] == 1
    index = tmp_path / "index.html"
    index.write_text("<html></html>")
    write_dataset(upload, "MYCA", tmp_path / "out", index)

    def refuse(token):
        raise AssertionError(f"{token} is not JSON")
    for f in (tmp_path / "out" / "export" / "MYCA" / "datamodel.json", tmp_path / "out" / "site" / "data" / "datamodel.json"):
        json.loads(f.read_text(encoding="utf-8"), parse_constant=refuse)


def test_read_upload_reads_an_open_file_as_it_reads_a_path(tmp_path):
    """The job reads the upload where it is stored, so read_upload takes what the store opens."""
    p = make_zip(tmp_path, {"dm.xml": dm_xml()})
    with open(p, "rb") as f:
        assert read_upload(f).datamodel.data == read_upload(p).datamodel.data


# --- a file is checked for what no SMART export holds, before anything is built from it ---

XHTML = "http://www.w3.org/1999/xhtml"


@pytest.mark.parametrize("what, xml, words", [
    ("a script element", dm_xml().replace("</DataModel>", f'<script xmlns="{XHTML}">alert(1)</script></DataModel>'), "script"),
    ("an element of another namespace deep inside", dm_xml().replace("<attributes>", f'<attributes><x:img xmlns:x="{XHTML}" src="x"/>', 1), "img"),
    ("svg", dm_xml().replace("</DataModel>", '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/></DataModel>'), "svg"),
    ("a stylesheet instruction", dm_xml().replace("<DataModel", '<?xml-stylesheet type="text/xsl" href="x.xsl"?><DataModel', 1), "xml-stylesheet"),
    ("a document type", dm_xml().replace("<DataModel", '<!DOCTYPE DataModel [<!ENTITY a "b">]><DataModel', 1), "document type"),
])
def test_a_file_holding_what_no_smart_export_holds_is_refused(tmp_path, what, xml, words):
    with pytest.raises(ModelRefusal) as e:
        read_upload(make_zip(tmp_path, {"dm.xml": xml}))
    assert "dm.xml" in str(e.value) and words in str(e.value), what


def test_a_configurable_model_is_checked_the_same_way(tmp_path):
    cm = cm_xml().replace("</ConfigurableModel>", f'<script xmlns="{XHTML}">alert(1)</script></ConfigurableModel>')
    with pytest.raises(ModelRefusal, match="script"):
        read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "cm.xml": cm}))


def test_comments_and_a_declared_but_unused_namespace_are_fine(tmp_path):
    dm = dm_xml().replace("<DataModel", '<!-- exported by SMART --><DataModel xmlns:xs="http://www.w3.org/2001/XMLSchema"', 1)
    assert read_upload(make_zip(tmp_path, {"dm.xml": dm})).datamodel.data == dm.encode()


@pytest.mark.parametrize("ns", [XHTML, "http://www.w3.org/2000/svg", "http://example.org/not-smart"])
def test_a_root_in_a_namespace_that_is_not_smarts_is_refused(tmp_path, ns):
    """One namespace throughout is not enough: a DataModel root in the XHTML namespace makes every
    element inside it XHTML, a script element among them."""
    xml = dm_xml(ns=ns).replace("</DataModel>", "<script>alert(1)</script></DataModel>")
    with pytest.raises(ModelRefusal) as e:
        read_upload(make_zip(tmp_path, {"dm.xml": xml}))
    assert "dm.xml" in str(e.value) and "namespace" in str(e.value)


def test_a_configurable_model_root_in_another_namespace_is_refused(tmp_path):
    cm = cm_xml().replace(CM_NS, XHTML)
    with pytest.raises(ModelRefusal, match="namespace"):
        read_upload(make_zip(tmp_path, {"dm.xml": dm_xml(), "cm.xml": cm}))
