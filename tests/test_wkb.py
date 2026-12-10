from __future__ import annotations

import struct

import pytest

from export.wkb import parse_track_wkb
from tests.conftest import T0, TRACK_WKB, wkb_line_z


def test_linestring_z():
    parts = parse_track_wkb(TRACK_WKB)
    assert parts == [[(123.72, 13.06, T0), (123.73, 13.07, T0 + 3600000)]]


def test_multilinestring_z():
    a = wkb_line_z([(1.0, 2.0, 10.0)])
    b = wkb_line_z([(3.0, 4.0, 20.0), (5.0, 6.0, 30.0)])
    multi = "00" + "80000005" + struct.pack(">I", 2).hex() + a + b
    assert parse_track_wkb(multi) == [[(1.0, 2.0, 10.0)], [(3.0, 4.0, 20.0), (5.0, 6.0, 30.0)]]


def test_plain_2d_linestring():
    pts = [(1.0, 2.0), (3.0, 4.0)]
    wkb = "00" + "00000002" + struct.pack(">I", 2).hex() + b"".join(struct.pack(">dd", *p) for p in pts).hex()
    assert parse_track_wkb(wkb) == [[(1.0, 2.0, None), (3.0, 4.0, None)]]


def test_little_endian_and_bad_type():
    pts = [(1.0, 2.0, 5.0)]
    wkb = "01" + struct.pack("<I", 0x80000002).hex() + struct.pack("<I", 1).hex() + struct.pack("<ddd", *pts[0]).hex()
    assert parse_track_wkb(wkb) == [[(1.0, 2.0, 5.0)]]
    with pytest.raises(ValueError):
        parse_track_wkb("00" + "00000001" + "00")


def test_null_geometry_is_a_value_error():
    with pytest.raises(ValueError):
        parse_track_wkb(None)
    with pytest.raises(ValueError):
        parse_track_wkb("")


def test_ewkb_srid_flag_is_skipped_and_m_flag_rejected():
    pts = [(1.0, 2.0, 5.0)]
    body = struct.pack(">I", 1).hex() + struct.pack(">ddd", *pts[0]).hex()
    with_srid = "00" + struct.pack(">I", 0x80000002 | 0x20000000).hex() + struct.pack(">I", 4326).hex() + body
    assert parse_track_wkb(with_srid) == [[(1.0, 2.0, 5.0)]]
    with_m = "00" + struct.pack(">I", 0x80000002 | 0x40000000).hex() + body
    with pytest.raises(ValueError, match="M"):
        parse_track_wkb(with_m)
    with pytest.raises(ValueError, match="byte order"):
        parse_track_wkb("02" + "00000002" + "00000000")


def _ring(points, bo=">") -> str:
    return struct.pack(bo + "I", len(points)).hex() + b"".join(struct.pack(bo + "dd", *p) for p in points).hex()


SQUARE = [(25.8, -17.9), (25.9, -17.9), (25.9, -17.8), (25.8, -17.9)]
HOLE = [(25.85, -17.88), (25.86, -17.88), (25.86, -17.87), (25.85, -17.88)]


def test_a_multipolygon_is_read_as_geojson_the_way_smart_stores_an_area():
    from export.wkb import parse_polygon_wkb
    polygon = "00" + "00000003" + struct.pack(">I", 2).hex() + _ring(SQUARE) + _ring(HOLE)
    multi = "00" + "00000006" + struct.pack(">I", 1).hex() + polygon
    assert parse_polygon_wkb(multi) == {"type": "MultiPolygon",
                                        "coordinates": [[[list(p) for p in SQUARE], [list(p) for p in HOLE]]]}


def test_a_polygon_is_read_as_geojson_in_either_byte_order_and_without_its_z():
    from export.wkb import parse_polygon_wkb
    big = "00" + "00000003" + struct.pack(">I", 1).hex() + _ring(SQUARE)
    assert parse_polygon_wkb(big) == {"type": "Polygon", "coordinates": [[list(p) for p in SQUARE]]}
    with_z = struct.pack("<I", len(SQUARE)).hex() + b"".join(struct.pack("<ddd", x, y, 7.0) for x, y in SQUARE).hex()
    little = "01" + struct.pack("<I", 0x80000003).hex() + struct.pack("<I", 1).hex() + with_z
    assert parse_polygon_wkb(little) == {"type": "Polygon", "coordinates": [[list(p) for p in SQUARE]]}


def test_a_geometry_that_is_no_polygon_is_a_value_error():
    from export.wkb import parse_polygon_wkb
    with pytest.raises(ValueError):
        parse_polygon_wkb(TRACK_WKB)
    with pytest.raises(ValueError):
        parse_polygon_wkb(None)
