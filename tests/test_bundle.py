from __future__ import annotations

import json
from datetime import date, time
from zoneinfo import ZoneInfo

from export.bundle import build_patrols, build_reference, leg_day_span
from export.smartdb import SmartDb, hyphenate
from tests.conftest import (CA_A, EMP_LEAD, EMP_TWO, TEAM, TEAM_SEVEN, STATION, TRANSPORT_FOOT, MANDATE_LAW, PATROL_1,
                            LEG_1, DAY_1, WP_1, OBS_1, OBS_2, ATTACH_1)

MANILA = ZoneInfo("Asia/Manila")


def test_reference(smart_parquet):
    ref = build_reference(SmartDb(smart_parquet), CA_A)
    assert ref["patrol_types"] == [{"key": "AIR", "active": False, "max_speed": 500}, {"key": "GROUND", "active": True, "max_speed": 120}]
    assert ref["transports"] == [{"uuid": hyphenate(TRANSPORT_FOOT), "key": "foot", "labels": {"en": "Foot"}, "label": "Foot", "patrol_type": "GROUND", "active": True}]
    assert ref["mandates"][0]["key"] == "law" and ref["stations"][0]["label"] == "HQ"
    # both of SMART's team tables
    assert ref["teams"] == [{"uuid": hyphenate(TEAM), "labels": {"en": "Team One"}, "label": "Team One", "member_uuids": [hyphenate(EMP_LEAD), hyphenate(EMP_TWO)]},
                            {"uuid": hyphenate(TEAM_SEVEN), "labels": {"en": "Team Seven"}, "label": "Team Seven", "member_uuids": []}]
    emps = {e["id"]: e for e in ref["employees"]}
    assert emps["E1"] == {"uuid": hyphenate(EMP_LEAD), "id": "E1", "given_name": "Ana", "family_name": "Cruz",
                          "agency_uuid": ref["agencies"][0]["uuid"], "rank_uuid": ref["ranks"][0]["uuid"],
                          "employment_start": "2017-01-01", "employment_end": None, "active": True, "sex": "F",
                          "has_smart_login": True}
    assert emps["E2"]["active"] is False and emps["E2"]["employment_end"] == "2018-06-30"
    assert emps["E2"]["has_smart_login"] is False  # a blank login is no login
    assert emps["E2"]["sex"] is None
    assert "smartuserid" not in json.dumps(ref) and "birth" not in json.dumps(ref)
    assert ref["ranks"] == [{"uuid": ref["ranks"][0]["uuid"], "agency_uuid": ref["agencies"][0]["uuid"], "labels": {"en": "Ranger"}, "label": "Ranger"}]
    assert ref["patrol_attributes"] == []


def test_leg_day_midnight_and_null_times():
    assert leg_day_span(date(2019, 4, 1), time(22, 0), time(1, 30), MANILA) == ("2019-04-01T22:00:00+08:00", "2019-04-02T01:30:00+08:00")
    assert leg_day_span(date(2019, 4, 1), None, None, MANILA) == (None, None)
    assert leg_day_span(date(2019, 4, 1), time(6, 0), None, MANILA) == ("2019-04-01T06:00:00+08:00", None)


def test_patrols(smart_parquet, tmp_path):
    db = SmartDb(smart_parquet)
    att_root = tmp_path / "site_attachments"
    (att_root / CA_A / "patrol" / PATROL_1).mkdir(parents=True)
    (att_root / CA_A / "patrol" / PATROL_1 / "photo1.jpg").write_bytes(b"\xff\xd8jpg")
    out = tmp_path / "bundle"
    warnings: list = []
    d = build_patrols(db, CA_A, MANILA, att_root, out, warnings)
    assert warnings == []
    p1, p2 = d["patrols"]
    assert p1["uuid"] == hyphenate(PATROL_1) and p1["id"] == "P-0001" and p1["patrol_type"] == "GROUND"
    assert p1["station_uuid"] == hyphenate(STATION) and p1["team_uuid"] == hyphenate(TEAM)
    assert p1["objective"] == "Boundary walk" and p1["comment"] == "Fine weather" and p1["armed"] is False
    assert p1["start_date"] == "2019-03-04" and p1["end_date"] == "2019-03-05" and p1["attributes"] == []
    leg = p1["legs"][0]
    assert leg["uuid"] == hyphenate(LEG_1) and leg["transport_uuid"] == hyphenate(TRANSPORT_FOOT) and leg["mandate_uuid"] == hyphenate(MANDATE_LAW)
    assert leg["members"] == [{"employee_uuid": hyphenate(EMP_LEAD), "leader": True, "pilot": False},
                              {"employee_uuid": hyphenate(EMP_TWO), "leader": False, "pilot": False}]
    day = leg["days"][0]
    assert day == {"uuid": hyphenate(DAY_1), "date": "2019-03-04", "start_time": "06:10:00", "end_time": "14:35:00", "rest_minutes": 0,
                   "start": "2019-03-04T06:10:00+08:00", "end": "2019-03-04T14:35:00+08:00", "has_track": True}
    wp = leg["waypoints"][0]
    assert wp["uuid"] == hyphenate(WP_1) and wp["leg_day_uuid"] == hyphenate(DAY_1) and wp["id"] == "WP-1"
    assert wp["time"] == "2019-03-04T08:12:31+08:00" and wp["location"] == [123.9, 14.1] and wp["comment"] == "Near the river"
    assert wp["source"] == "PATROL" and wp["last_modified_by_uuid"] == hyphenate(EMP_LEAD)
    assert wp["attachments"] == [{"uuid": hyphenate(ATTACH_1), "filename": "photo1.jpg", "path": f"attachments/{hyphenate(WP_1)}/photo1.jpg"}]
    assert (out / "attachments" / hyphenate(WP_1) / "photo1.jpg").read_bytes() == b"\xff\xd8jpg"
    obs = {o["uuid"]: o for o in wp["observation_groups"][0]["observations"]}
    o1, o2 = obs[hyphenate(OBS_1)], obs[hyphenate(OBS_2)]
    assert o1["category_key"] == "animals.liveanimals" and o1["category_hkey"] == "animals.liveanimals." and o1["employee_uuid"] == hyphenate(EMP_LEAD)
    assert o1["attributes"] == [{"key": "count", "type": "NUMERIC", "value": 3.0},
                                {"key": "species", "type": "LIST", "value": "elephant", "label": "Elephant"}]
    assert o2["employee_uuid"] is None
    assert {a["key"]: a for a in o2["attributes"]} == {
        "threattype": {"key": "threattype", "type": "TREE", "value": "snare.wire", "label": "Wire snare"},
        "threat": {"key": "threat", "type": "MLIST", "value": ["snare", "fire"], "labels": ["Snare", "Fire"]},
        "armed": {"key": "armed", "type": "BOOLEAN", "value": True},
        "seen": {"key": "seen", "type": "DATE", "value": "2019-03-01"}}
    assert p2["legs"][0]["days"][0]["end"] == "2019-04-02T01:30:00+08:00" and p2["legs"][0]["days"][0]["has_track"] is False
    assert p2["legs"][0]["days"][0]["rest_minutes"] is None and p2["legs"][0]["waypoints"] == []


def test_missing_attachment_warns(smart_parquet, tmp_path):
    warnings: list = []
    build_patrols(SmartDb(smart_parquet), CA_A, MANILA, tmp_path / "nothing", tmp_path / "bundle", warnings)
    assert warnings == [f"attachment photo1.jpg of waypoint {hyphenate(WP_1)} is not in the extracted filestore"]


def test_empty_attachment_warns_and_is_left_out(smart_parquet, tmp_path):
    att_root = tmp_path / "site_attachments"
    (att_root / CA_A / "patrol" / PATROL_1).mkdir(parents=True)
    (att_root / CA_A / "patrol" / PATROL_1 / "photo1.jpg").write_bytes(b"")  # SMART kept a zero-length photo
    out = tmp_path / "bundle"
    warnings: list = []
    d = build_patrols(SmartDb(smart_parquet), CA_A, MANILA, att_root, out, warnings)
    assert warnings == [f"attachment photo1.jpg of waypoint {hyphenate(WP_1)} is empty; left out"]
    wp = d["patrols"][0]["legs"][0]["waypoints"][0]
    assert wp["attachments"] == []
    assert not (out / "attachments" / hyphenate(WP_1) / "photo1.jpg").exists()


def test_json_is_utf8(smart_parquet, tmp_path):
    d = build_patrols(SmartDb(smart_parquet), CA_A, MANILA, None, None, [])
    s = json.dumps(d, ensure_ascii=False)
    assert "Elephant" in s and "\\u" not in s
    labels = [a.get("label") for p in d["patrols"] for l in p["legs"] for w in l["waypoints"]
              for g in w["observation_groups"] for o in g["observations"] for a in o["attributes"]]
    assert "Elephant" in labels


from export.bundle import build_tracks, check_track_offset, write_bundle  # noqa: E402
from tests.conftest import T0, TRACK_1, PATROL_1 as _P1, wkb_line_z  # noqa: E402,F401


def test_tracks(smart_parquet):
    warnings: list = []
    d = build_tracks(SmartDb(smart_parquet), CA_A, MANILA, warnings)
    assert warnings == []
    t = d["tracks"][0]
    assert t["uuid"] == hyphenate(TRACK_1) and t["leg_day_uuid"] == hyphenate(DAY_1) and t["leg_uuid"] == hyphenate(LEG_1) and t["patrol_uuid"] == hyphenate(PATROL_1)
    assert t["distance_km"] == 1.5
    assert t["start"] == "2019-03-04T06:10:00+08:00" and t["end"] == "2019-03-04T07:10:00+08:00"
    assert t["parts"] == [{"coordinates": [[123.72, 13.06], [123.73, 13.07]],
                           "times": ["2019-03-04T06:10:00+08:00", "2019-03-04T07:10:00+08:00"]}]


def test_track_without_plausible_times(smart_parquet):
    import duckdb
    p = smart_parquet / "track.parquet"
    con = duckdb.connect()
    con.execute(f"CREATE TABLE x AS SELECT * FROM '{p}'")
    con.execute("UPDATE x SET geometry = ?", [wkb_line_z([(1.0, 2.0, 350.0), (1.1, 2.1, 360.0)])])  # Z is an elevation
    con.execute(f"COPY x TO '{p}' (FORMAT PARQUET)")
    con.close()
    warnings: list = []
    d = build_tracks(SmartDb(smart_parquet), CA_A, MANILA, warnings)
    t = d["tracks"][0]
    assert "times" not in t["parts"][0] and t["start"] is None and t["end"] is None
    assert warnings == ["1 track(s) have Z values that are not epoch-millisecond timestamps; their points carry no times"]


def test_track_offset_check(smart_parquet):
    warnings: list = []
    check_track_offset(SmartDb(smart_parquet), CA_A, warnings)
    assert warnings == []   # track first point == leg-day start time: Z is local wall-clock as expected


def test_track_offset_check_flags_shifted_tracks(smart_parquet):
    import duckdb
    p = smart_parquet / "track.parquet"
    con = duckdb.connect()
    con.execute(f"CREATE TABLE x AS SELECT * FROM '{p}'")
    con.execute("UPDATE x SET geometry = ?", [wkb_line_z([(123.72, 13.06, T0 - 8 * 3600000), (123.73, 13.07, T0 - 7 * 3600000)])])  # as if UTC
    con.execute(f"COPY x TO '{p}' (FORMAT PARQUET)")
    con.close()
    warnings: list = []
    check_track_offset(SmartDb(smart_parquet), CA_A, warnings)
    assert warnings == ["track times are 8 h behind the leg-day start times on 1 of 1 leg days with both; SMART normally stores track times as local wall-clock, "
                        "so these tracks may be in UTC or the leg-day times may be wrong (see quirks.html#patrol-times)"]


def test_write_bundle(smart_parquet, tmp_path):
    db = SmartDb(smart_parquet)
    ca = db.cas()[0]
    out = tmp_path / "bundle"
    m = write_bundle(db, ca, out, "Asia/Manila", "inferred", None, {"kind": "backup", "file": "x.zip"})
    assert sorted(p.name for p in out.iterdir()) == ["manifest.json", "patrols.json", "reference.json", "tracks.index.json", "tracks.jsonl"]
    assert m["bundle_schema_version"] == 2 and m["conservation_area"]["uuid"] == hyphenate(CA_A) and m["conservation_area"]["id"] == "ALPHA"
    assert m["source"] == {"kind": "backup", "file": "x.zip", "smart_version": "7.5.4"}
    assert m["timezone"] == {"name": "Asia/Manila", "source": "inferred"}
    assert m["default_language"] == "en" and m["languages"][1] == {"code": "fr", "default": False, "labels": 3, "missing": 24}
    assert m["counts"] == {"patrols": 2, "legs": 2, "leg_days": 2, "waypoints": 1, "observations": 2, "tracks": 1, "track_points": 2, "employees": 2, "attachments": 1,
                           "incidents": 0, "incident_observations": 0, "incident_attachments": 0, "waypoints_with_model": 0}
    # best available time source per leg day: DAY_1 has a timed track, DAY_2 only its start/end times
    assert m["time_coverage"] == {"leg_days": 2, "track": 1, "leg_day_times": 1, "waypoints": 0, "date_only": 0}
    assert m["generator"]["name"] == "smart-able"
    assert any("not in the extracted filestore" in w for w in m["warnings"])
    assert json.loads((out / "manifest.json").read_text()) == m
    assert m["generated_at"].endswith("Z")


def test_placeholder_leg_start_warns(smart_parquet, tmp_path):
    """SMART stores an unset leg start date as 1970-01-01 and then generates a
    leg-day row for every day up to the end date (13 such legs in the
    Camarines Norte export, 93,697 bogus leg days). Flag them."""
    import duckdb
    p = smart_parquet / "patrol_leg.parquet"
    con = duckdb.connect()
    con.execute(f"CREATE TABLE x AS SELECT * FROM '{p}'")
    con.execute("UPDATE x SET start_date = DATE '1970-01-01' WHERE id = 'P-0002-1'")
    con.execute(f"COPY x TO '{p}' (FORMAT PARQUET)")
    con.close()
    warnings: list = []
    d = build_patrols(SmartDb(smart_parquet), CA_A, MANILA, None, None, warnings)
    assert [w for w in warnings if not w.startswith("attachment")] == [
        "1 leg(s) start on 1970-01-01, SMART's placeholder for an unset date, or span more than a year; "
        "their leg days are kept as stored (see quirks.html#patrol-times)"]
    leg = d["patrols"][1]["legs"][0]
    assert leg["start_date"] == "1970-01-01" and leg["placeholder_dates"] is True
    assert d["patrols"][0]["legs"][0]["placeholder_dates"] is False


def _rewrite(parquet_path, sql_update):
    import duckdb
    con = duckdb.connect()
    con.execute(f"CREATE TABLE x AS SELECT * FROM '{parquet_path}'")
    con.execute(sql_update)
    con.execute(f"COPY x TO '{parquet_path}' (FORMAT PARQUET)")
    con.close()


def test_null_track_geometry_is_skipped_with_a_warning(smart_parquet):
    _rewrite(smart_parquet / "track.parquet", "UPDATE x SET geometry = NULL")
    warnings: list = []
    d = build_tracks(SmartDb(smart_parquet), CA_A, MANILA, warnings)
    assert d["tracks"] == []
    assert warnings == [f"track {hyphenate(TRACK_1)} has no geometry; left out"]
    check_track_offset(SmartDb(smart_parquet), CA_A, warnings)   # must not raise
    assert len(warnings) == 1


def test_attachment_filename_with_path_parts_is_refused(smart_parquet, tmp_path):
    _rewrite(smart_parquet / "wp_attachments.parquet", "UPDATE x SET filename = '../../escape.jpg'")
    warnings: list = []
    d = build_patrols(SmartDb(smart_parquet), CA_A, MANILA, tmp_path / "att", tmp_path / "bundle", warnings)
    wp = d["patrols"][0]["legs"][0]["waypoints"][0]
    assert wp["attachments"] == []
    assert warnings == [f"attachment '../../escape.jpg' of waypoint {hyphenate(WP_1)} has a path in its name; left out"]
    assert not (tmp_path / "escape.jpg").exists()


def test_attachment_filename_with_windows_path_parts_is_refused(smart_parquet, tmp_path):
    _rewrite(smart_parquet / "wp_attachments.parquet", "UPDATE x SET filename = '..\\\\..\\\\escape.jpg'")
    warnings: list = []
    d = build_patrols(SmartDb(smart_parquet), CA_A, MANILA, tmp_path / "att", tmp_path / "bundle", warnings)
    assert d["patrols"][0]["legs"][0]["waypoints"][0]["attachments"] == []
    assert len(warnings) == 1 and "has a path in its name" in warnings[0]
    _rewrite(smart_parquet / "wp_attachments.parquet", "UPDATE x SET filename = 'C:photo.jpg'")
    warnings = []
    build_patrols(SmartDb(smart_parquet), CA_A, MANILA, tmp_path / "att", tmp_path / "bundle", warnings)
    assert len(warnings) == 1 and "has a path in its name" in warnings[0]


# ---- bundle version 2: the tracks are one per line, a patrol's together, with an index of byte ranges
from export.bundle import write_tracks  # noqa: E402


def _track(patrol: str, day: str, uuid: str, points: int = 2, **extra) -> dict:
    return {"uuid": uuid, "leg_day_uuid": day, "leg_uuid": "leg-" + patrol, "patrol_uuid": patrol, "distance_km": 1.0, "start": None, "end": None,
            "parts": [{"coordinates": [[1.0 + i, 2.0] for i in range(points)]}], **extra}


def _runs(out):
    """(patrol uuid, its index entry, its parsed lines) in file order; asserts the index tiles the file."""
    raw = (out / "tracks.jsonl").read_bytes()
    index = json.loads((out / "tracks.index.json").read_text())["patrols"]
    at, runs = 0, []
    for uuid, e in sorted(index.items(), key=lambda kv: kv[1]["offset"]):
        assert e["offset"] == at
        chunk = raw[at:at + e["length"]]
        assert chunk.endswith(b"\n")
        runs.append((uuid, e, [json.loads(l) for l in chunk[:-1].split(b"\n")]))
        at += e["length"]
    assert at == len(raw)
    return runs


def test_tracks_are_one_per_line_grouped_by_patrol(tmp_path):
    tracks = [_track("p2", "d1", "t5", 3), _track("p1", "d2", "t4"), _track("p2", "d0", "t9"), _track("p1", "d1", "t3", 5), _track("p1", "d1", "t1"),
              _track("p3", "d1", "t0", 0)]
    doc = write_tracks(tracks, tmp_path)
    raw = (tmp_path / "tracks.jsonl").read_bytes()
    assert raw.count(b"\n") == 6 and b": " not in raw and b", " not in raw   # one line each, nothing spent on spacing
    runs = _runs(tmp_path)
    # by patrol, then leg day; a day's tracks stay in the order given (t3 before t1)
    assert [(u, [t["uuid"] for t in lines]) for u, _, lines in runs] == [("p1", ["t3", "t1", "t4"]), ("p2", ["t9", "t5"]), ("p3", ["t0"])]
    assert [(e["tracks"], e["points"]) for _, e, _ in runs] == [(3, 9), (2, 5), (1, 0)]
    assert doc == json.loads((tmp_path / "tracks.index.json").read_text())
    assert sorted((t["uuid"] for _, _, lines in runs for t in lines)) == sorted(t["uuid"] for t in tracks)


def test_write_tracks_counts_bytes_not_characters(tmp_path):
    first = _track("a", "d1", "tré", note="é—ñ")
    doc = write_tracks([_track("b", "d1", "t2"), first], tmp_path)
    line = (json.dumps(first, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    assert len(line) > len(line.decode("utf-8"))
    assert doc["patrols"]["a"] == {"offset": 0, "length": len(line), "tracks": 1, "points": 2}
    assert doc["patrols"]["b"]["offset"] == len(line)
    assert [u for u, _, _ in _runs(tmp_path)] == ["a", "b"]


def test_no_tracks_is_an_empty_file_and_an_empty_index(tmp_path):
    assert write_tracks([], tmp_path) == {"patrols": {}}
    assert (tmp_path / "tracks.jsonl").read_bytes() == b"" and _runs(tmp_path) == []


def test_write_bundle_writes_the_tracks_by_patrol(smart_parquet, tmp_path):
    db = SmartDb(smart_parquet)
    out = tmp_path / "bundle"
    m = write_bundle(db, db.cas()[0], out, "Asia/Manila", "inferred", None, {"kind": "backup", "file": "x.zip"})
    [(uuid, e, lines)] = _runs(out)
    assert uuid == hyphenate(PATROL_1) and e == {"offset": 0, "length": (out / "tracks.jsonl").stat().st_size, "tracks": 1, "points": 2}
    assert lines == build_tracks(db, CA_A, MANILA, [])["tracks"]
    assert m["counts"]["tracks"] == e["tracks"] and m["counts"]["track_points"] == e["points"]
    assert not (out / "tracks.json").exists()


# ---- SMART 8.1: patrol types are a list the conservation area keeps, pointed at by uuid
def _as_smart_8_1(parquet):
    """Rewrite the fixture's tables to the shape SMART 8.1 stores them in."""
    import duckdb
    ground, air = "f" * 31 + "1", "f" * 31 + "2"
    con = duckdb.connect()
    q = lambda name: "'" + str(parquet / f"{name}.parquet") + "'"

    def rewrite(name, select):
        con.execute(f"CREATE OR REPLACE TABLE t AS {select}")
        con.execute(f"COPY t TO {q(name)} (FORMAT parquet)")
    code = f"CASE patrol_type WHEN 'GROUND' THEN '{ground}' WHEN 'AIR' THEN '{air}' END"
    rewrite("patrol", f"SELECT * EXCLUDE (patrol_type, patrol_type_uuid), {code} AS patrol_type_uuid FROM {q('patrol')}")
    rewrite("patrol_transport", f"SELECT * EXCLUDE (patrol_type), {code} AS patrol_type_uuid, 40::BIGINT AS max_speed FROM {q('patrol_transport')}")
    rewrite("patrol_type", f"SELECT ca_uuid, lower(patrol_type) AS keyid, is_active, {code} AS uuid, NULL::VARCHAR AS icon_uuid FROM {q('patrol_type')}")
    rewrite("cm_node", f"SELECT * EXCLUDE (use_single_gps_point) FROM {q('cm_node')}")


def test_a_smart_8_1_database_is_exported_with_its_patrol_types_by_key(smart_parquet, tmp_path):
    before = build_patrols(SmartDb(smart_parquet), CA_A, ZoneInfo("Asia/Manila"), None, None, [])
    _as_smart_8_1(smart_parquet)
    db = SmartDb(smart_parquet)
    ref = build_reference(db, CA_A)
    assert ref["patrol_types"] == [{"key": "air", "active": False, "max_speed": None}, {"key": "ground", "active": True, "max_speed": None}]
    assert [(t["key"], t["patrol_type"]) for t in ref["transports"]] == [("foot", "ground")]
    after = build_patrols(db, CA_A, ZoneInfo("Asia/Manila"), None, None, [])
    assert [p["patrol_type"] for p in after["patrols"]] == ["ground", "ground"]
    strip = lambda d: [{k: v for k, v in p.items() if k != "patrol_type"} for p in d["patrols"]]
    assert strip(after) == strip(before), "nothing else about a patrol changes"


def test_a_smart_8_1_configurable_model_is_written_without_the_attribute_it_no_longer_has(smart_parquet):
    from export.datamodel_xml import build_configurable_model_xml
    from tests.conftest import CM
    with_it, _ = build_configurable_model_xml(SmartDb(smart_parquet), CM)
    assert "useSingleGpsPoint=" in with_it
    _as_smart_8_1(smart_parquet)
    without, _ = build_configurable_model_xml(SmartDb(smart_parquet), CM)
    assert "useSingleGpsPoint" not in without
    import re
    assert re.sub(r' useSingleGpsPoint="[a-z]+"', "", with_it) == without


# ---- independent incidents: waypoints recorded on their own, outside any patrol
INC, INC_GROUP, INC_OBS, INC_TYPE = "e" * 31 + "1", "e" * 31 + "2", "e" * 31 + "3", "e" * 31 + "4"
INC_FILE, INC_OBS_FILE = "e" * 31 + "5", "e" * 31 + "6"


def _with_an_incident(parquet, smart_8_1=True):
    """One independent incident with an observation, a file of its own and a file of the observation's."""
    from tests.conftest import CAT_LIVE
    _rewrite(parquet / "waypoint.parquet", f"INSERT INTO x (uuid, ca_uuid, source, x, y, datetime, wp_comment, last_modified_by, id, incident_type_uuid) "
             f"VALUES ('{INC}', '{CA_A}', 'INDINC', 123.5, 14.5, TIMESTAMP '2021-06-01 09:00:00', 'Crop raid', '{EMP_LEAD}', 'INC-1', {repr(INC_TYPE) if smart_8_1 else 'NULL'})")
    if not smart_8_1:
        _rewrite(parquet / "waypoint.parquet", "ALTER TABLE x DROP COLUMN incident_type_uuid")
    _rewrite(parquet / "wp_observation_group.parquet", f"INSERT INTO x VALUES ('{INC_GROUP}', '{INC}')")
    _rewrite(parquet / "wp_observation.parquet", f"INSERT INTO x VALUES ('{INC_OBS}', '{INC_GROUP}', '{CAT_LIVE}', '{EMP_TWO}')")
    _rewrite(parquet / "wp_attachments.parquet", f"INSERT INTO x VALUES ('{INC_FILE}', '{INC}', 'scene.jpg', NULL)")
    import duckdb
    con = duckdb.connect()
    con.execute(f"COPY (SELECT '{INC_OBS_FILE}' AS uuid, '{INC_OBS}' AS obs_uuid, 'ct_photo_0.png' AS filename, NULL::VARCHAR AS signature_type_uuid) TO '{parquet / 'observation_attachment.parquet'}' (FORMAT parquet)")
    if smart_8_1:
        con.execute(f"COPY (SELECT '{INC_TYPE}' AS uuid, '{CA_A}' AS ca_uuid, 'incident' AS keyid, true AS is_active) TO '{parquet / 'incident_type.parquet'}' (FORMAT parquet)")


def test_an_independent_incident_is_written_as_a_waypoint_without_a_leg_day(smart_parquet, tmp_path):
    from export.bundle import build_incidents, waypoint_builder
    _with_an_incident(smart_parquet)
    files = tmp_path / "attachments" / CA_A / "incidents" / INC
    files.mkdir(parents=True); (files / "scene.jpg").write_bytes(b"scene"); (files / "ct_photo_0.png").write_bytes(b"photo")
    db, warnings, out = SmartDb(smart_parquet), [], tmp_path / "bundle"
    wp = waypoint_builder(db, CA_A, ZoneInfo("Asia/Manila"), tmp_path / "attachments", out, warnings)
    (inc,) = build_incidents(db, CA_A, wp, warnings)["incidents"]
    assert inc["uuid"] == hyphenate(INC) and inc["id"] == "INC-1" and "leg_day_uuid" not in inc
    assert inc["time"] == "2021-06-01T09:00:00+08:00" and inc["location"] == [123.5, 14.5] and inc["comment"] == "Crop raid"
    assert inc["source"] == "INDINC" and inc["incident_type"] == "incident" and inc["configurable_model_uuid"] is None
    assert inc["attachments"] == [{"uuid": hyphenate(INC_FILE), "filename": "scene.jpg", "path": f"attachments/{hyphenate(INC)}/scene.jpg"}]
    (obs,) = inc["observation_groups"][0]["observations"]
    assert obs["employee_uuid"] == hyphenate(EMP_TWO) and obs["category_key"] == "animals.liveanimals"
    assert obs["attachments"] == [{"uuid": hyphenate(INC_OBS_FILE), "filename": "ct_photo_0.png", "path": f"attachments/{hyphenate(INC)}/ct_photo_0.png"}]
    assert (out / "attachments" / hyphenate(INC) / "scene.jpg").read_bytes() == b"scene", "from incidents/<waypoint>, not patrol/<patrol>"
    assert (out / "attachments" / hyphenate(INC) / "ct_photo_0.png").read_bytes() == b"photo"
    assert warnings == []
    # it is not also one of a patrol's waypoints, and a patrol's waypoint is not an incident
    patrols = build_patrols(db, CA_A, ZoneInfo("Asia/Manila"), None, None, [])
    wps = [w for p in patrols["patrols"] for l in p["legs"] for w in l["waypoints"]]
    assert [w["uuid"] for w in wps] == [hyphenate(WP_1)] and wps[0]["leg_day_uuid"]
    assert all(o["attachments"] == [] for g in wps[0]["observation_groups"] for o in g["observations"])


def test_incident_files_the_filestore_lacks_are_said_once(smart_parquet, tmp_path):
    from export.bundle import build_incidents, waypoint_builder
    _with_an_incident(smart_parquet)
    db, warnings = SmartDb(smart_parquet), []
    build_incidents(db, CA_A, waypoint_builder(db, CA_A, ZoneInfo("Asia/Manila"), tmp_path / "none", None, warnings), warnings)
    assert warnings == ["2 of 2 incident attachments are not in the extracted filestore"]


def test_a_database_before_8_1_has_incidents_with_no_type(smart_parquet):
    from export.bundle import build_incidents, waypoint_builder
    _with_an_incident(smart_parquet, smart_8_1=False)
    db = SmartDb(smart_parquet)
    (inc,) = build_incidents(db, CA_A, waypoint_builder(db, CA_A, ZoneInfo("Asia/Manila"), None, None, []), [])["incidents"]
    assert inc["incident_type"] is None and inc["configurable_model_uuid"] is None


def test_a_bundle_with_incidents_says_version_3_and_validates(smart_parquet, tmp_path):
    from export.bundle import validate_bundle_dir
    _with_an_incident(smart_parquet)
    db = SmartDb(smart_parquet); out = tmp_path / "bundle"
    m = write_bundle(db, db.cas()[0], out, "Asia/Manila", "configured", None, {"kind": "backup", "file": "x.zip"})
    assert m["bundle_schema_version"] == 3 and (out / "incidents.json").exists()
    assert (m["counts"]["incidents"], m["counts"]["incident_observations"], m["counts"]["incident_attachments"]) == (1, 1, 2)
    assert m["counts"]["waypoints"] == 1 and m["counts"]["attachments"] == 1, "a patrol's are counted apart"
    assert validate_bundle_dir(out) == []
    doc = json.loads((out / "incidents.json").read_text()); del doc["incidents"][0]["location"]
    (out / "incidents.json").write_text(json.dumps(doc))
    assert any("incidents.json" in e and "location" in e for e in validate_bundle_dir(out))
    (out / "incidents.json").unlink()
    assert any("incidents.json: missing" in e for e in validate_bundle_dir(out)), "version 3 promises the file"


def test_a_bundle_without_incidents_is_as_it_was(smart_parquet, tmp_path):
    from export.bundle import validate_bundle_dir
    db = SmartDb(smart_parquet); out = tmp_path / "bundle"
    (out).mkdir(); (out / "incidents.json").write_text("{}")   # left by an earlier export of other data
    m = write_bundle(db, db.cas()[0], out, "Asia/Manila", "configured", None, {"kind": "backup", "file": "x.zip"})
    assert m["bundle_schema_version"] == 2 and not (out / "incidents.json").exists() and validate_bundle_dir(out) == []


ATT_PLOT = "c" * 31 + "9"
PLOT = [(123.70, 13.05), (123.71, 13.05), (123.71, 13.06), (123.70, 13.05)]


def _with_a_polygon_attribute(parquet, geom):
    """SMART 8 has an attribute type POLYGON: the area drawn is in wp_observation_attributes.geom (a MultiPolygon),
    its perimeter in km in number_value and its area in km² in number_value_2."""
    import duckdb
    import struct
    con = duckdb.connect()
    q = lambda name: "'" + str(parquet / f"{name}.parquet") + "'"

    def rewrite(name, select):
        con.execute(f"CREATE OR REPLACE TABLE t AS {select}")
        con.execute(f"COPY t TO {q(name)} (FORMAT parquet)")
    if geom == "a multipolygon":
        ring = struct.pack(">I", len(PLOT)).hex() + b"".join(struct.pack(">dd", *p) for p in PLOT).hex()
        geom = "00" + "00000006" + struct.pack(">I", 1).hex() + "00" + "00000003" + struct.pack(">I", 1).hex() + ring
    g = "NULL" if geom is None else f"'{geom}'"
    rewrite("dm_attribute", f"SELECT * FROM {q('dm_attribute')} UNION ALL SELECT '{ATT_PLOT}', '{CA_A}', 'plot', true, 'POLYGON', NULL, NULL, NULL, NULL")
    rewrite("wp_observation_attributes",
            f"SELECT *, NULL::VARCHAR AS geom, NULL::DOUBLE AS number_value_2 FROM {q('wp_observation_attributes')} "
            f"UNION ALL SELECT '{OBS_2}', '{ATT_PLOT}', NULL, NULL, 12.5, 'UNKNOWN', '{'a' * 31 + 'f'}', {g}, 48.0")


def _plot(parquet):
    """The polygon attribute as the bundle has it, and what the export warned about geometry."""
    warnings: list = []
    d = build_patrols(SmartDb(parquet), CA_A, MANILA, None, None, warnings)
    obs = [o for p in d["patrols"] for l in p["legs"] for w in l["waypoints"] for g in w["observation_groups"] for o in g["observations"]]
    return next(a for o in obs for a in o["attributes"] if a["key"] == "plot"), [w for w in warnings if "geometry" in w]


def test_a_polygon_attribute_is_written_as_geojson_with_the_size_smart_gave_it(smart_parquet):
    _with_a_polygon_attribute(smart_parquet, "a multipolygon")
    assert _plot(smart_parquet) == ({
        "key": "plot", "type": "POLYGON", "area": 48.0, "perimeter": 12.5,
        "value": {"type": "MultiPolygon", "coordinates": [[[list(p) for p in PLOT]]]}}, [])


def test_a_polygon_attribute_with_no_geometry_has_no_value(smart_parquet):
    _with_a_polygon_attribute(smart_parquet, None)
    plot, warnings = _plot(smart_parquet)
    assert plot["value"] is None and warnings == []


def test_a_polygon_attribute_whose_geometry_cannot_be_read_has_no_value_and_a_warning(smart_parquet):
    _with_a_polygon_attribute(smart_parquet, "00")
    plot, warnings = _plot(smart_parquet)
    assert plot["value"] is None
    assert len(warnings) == 1 and "'plot'" in warnings[0] and "unreadable geometry" in warnings[0]


def test_a_bundle_with_a_polygon_attribute_validates(smart_parquet, tmp_path):
    from export.bundle import validate_bundle_dir, write_bundle
    _with_a_polygon_attribute(smart_parquet, "a multipolygon")
    db = SmartDb(smart_parquet); out = tmp_path / "bundle"
    write_bundle(db, db.cas()[0], out, "Asia/Manila", "configured", None, {"kind": "backup", "file": "x.zip"})
    assert validate_bundle_dir(out) == []


MODEL = "d" * 31 + "7"


def _with_waypoint_models(parquet, model=MODEL):
    """As SMART 8 has it: each waypoint names the configurable model it was recorded with."""
    _rewrite(parquet / "waypoint.parquet", "ALTER TABLE x ADD COLUMN source_cm_uuid VARCHAR")
    if model:
        _rewrite(parquet / "waypoint.parquet", f"UPDATE x SET source_cm_uuid = '{model}'")


def test_a_patrol_waypoint_carries_its_configurable_model(smart_parquet, tmp_path):
    from export.bundle import validate_bundle_dir
    _with_an_incident(smart_parquet)
    _with_waypoint_models(smart_parquet)
    _rewrite(smart_parquet / "waypoint.parquet", f"UPDATE x SET source_cm_uuid = NULL WHERE uuid = '{INC}'")
    db = SmartDb(smart_parquet); out = tmp_path / "bundle"
    m = write_bundle(db, db.cas()[0], out, "Asia/Manila", "configured", None, {"kind": "backup", "file": "x.zip"})
    wps = [w for p in json.loads((out / "patrols.json").read_text())["patrols"] for l in p["legs"] for w in l["waypoints"]]
    assert [w["configurable_model_uuid"] for w in wps] == [hyphenate(MODEL)]
    assert m["counts"]["waypoints_with_model"] == 1, "the incident names none"
    assert validate_bundle_dir(out) == []
    # an incident's model counts too
    _rewrite(smart_parquet / "waypoint.parquet", f"UPDATE x SET source_cm_uuid = '{MODEL}'")
    m = write_bundle(SmartDb(smart_parquet), db.cas()[0], out, "Asia/Manila", "configured", None, {"kind": "backup", "file": "x.zip"})
    assert m["counts"]["waypoints_with_model"] == 2


def test_a_waypoint_recorded_with_no_model_names_none(smart_parquet):
    _with_waypoint_models(smart_parquet, model=None)
    db = SmartDb(smart_parquet)
    wps = [w for p in build_patrols(db, CA_A, MANILA, None, None, [])["patrols"] for l in p["legs"] for w in l["waypoints"]]
    assert wps and all(w["configurable_model_uuid"] is None for w in wps)


def test_a_database_without_the_column_exports_null_and_zero(smart_parquet, tmp_path):
    db = SmartDb(smart_parquet); out = tmp_path / "bundle"
    assert "source_cm_uuid" not in db.cols("waypoint")
    m = write_bundle(db, db.cas()[0], out, "Asia/Manila", "configured", None, {"kind": "backup", "file": "x.zip"})
    wps = [w for p in json.loads((out / "patrols.json").read_text())["patrols"] for l in p["legs"] for w in l["waypoints"]]
    assert wps and all(w["configurable_model_uuid"] is None for w in wps)
    assert m["counts"]["waypoints_with_model"] == 0
