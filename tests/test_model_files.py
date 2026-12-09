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
        "Upload it as a backup": {"service.properties": "x", "seg0/a.dat": "x", "dm.xml": dm_xml()},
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
    assert holds_model_xml(make_zip(tmp_path, {"a/dm.xml": "<x/>"}))
    assert not holds_model_xml(make_zip(tmp_path, {"__MACOSX/._a.xml": "x", "n.txt": "x"}, name="n.zip"))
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
