"""A Conservation Area export as SMART 8.1 on Windows writes it: the table name in a .def is lower
case, and every row of a .dat and of db_versions.dat ends in CR LF."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("duckdb") is None, reason="needs the DuckDB CLI")


def _export(tmp_path, table_line, eol):
    db = tmp_path / "export" / "database"
    db.mkdir(parents=True)
    (db / "smart.agency.Agency.def").write_bytes(f"{table_line}\r\nUUID,CA_UUID,KEYID".encode())
    rows = ['"a1","c1","rangers"', '"a2","c1","two\nlines"']
    (db / "smart.agency.Agency.dat").write_bytes("".join(r + eol for r in rows).encode())
    (db / "db_versions.dat").write_bytes(f'"org.wcs.smart","8.1.2"{eol}"org.wcs.smart.plan","4.0"{eol}'.encode())
    return tmp_path / "export"


def _convert(tmp_path, exp):
    csv, pq = tmp_path / "csv", tmp_path / "parquet"
    for script, args in (("export_to_csv.sh", [exp, csv]), ("csv_to_parquet.sh", [csv, pq])):
        r = subprocess.run(["bash", str(ROOT / "extract" / script), *map(str, args)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
    return pq


def _rows(parquet):
    out = subprocess.run(["duckdb", "-csv", "-noheader", "-c", f"select * from '{parquet}' order by 1"],
                         capture_output=True, text=True, check=True).stdout
    return out.replace("\r\n", "\n")


@pytest.mark.parametrize("table_line,eol", [("SMART.AGENCY", "\n"), ("smart.agency", "\r\n")],
                         ids=["smart-7.5", "smart-8.1-windows"])
def test_an_export_converts_whatever_its_line_endings_and_table_name_case(tmp_path, table_line, eol):
    pq = _convert(tmp_path, _export(tmp_path, table_line, eol))
    assert sorted(p.name for p in pq.iterdir()) == ["agency.parquet", "db_version.parquet"]
    assert _rows(pq / "db_version.parquet") == "org.wcs.smart,8.1.2\norg.wcs.smart.plan,4.0\n"
    assert _rows(pq / "agency.parquet") == 'a1,c1,rangers\na2,c1,"two\nlines"\n'
