"""坐标解析与读取通道。"""

from __future__ import annotations

import math

from jx3auto.features.flight.coords import Coord, parse_coord_line, read_coords_file


def test_parse_labelled_line():
    c = parse_coord_line("X:123.4 Y:-45.6 Z:78.9")
    assert c is not None
    assert math.isclose(c.x, 123.4) and math.isclose(c.y, -45.6) and math.isclose(c.z, 78.9)


def test_parse_comma_line():
    c = parse_coord_line("123.4,-45.6,78.9")
    assert c is not None
    assert math.isclose(c.x, 123.4) and math.isclose(c.z, 78.9)


def test_parse_no_numbers_returns_none():
    assert parse_coord_line("no numbers here") is None


def test_coord_has_timestamp():
    c = parse_coord_line("1,2,3")
    assert c is not None and c.ts > 0


def test_read_coords_file_missing_returns_none(tmp_path):
    assert read_coords_file(tmp_path / "nope.txt") is None


def test_read_coords_file_reads_last_line(tmp_path):
    p = tmp_path / "coords.txt"
    p.write_text("1,2,3\n4,5,6\n", encoding="utf-8")
    c = read_coords_file(p)
    assert c is not None
    assert math.isclose(c.x, 4) and math.isclose(c.y, 5) and math.isclose(c.z, 6)


def test_coord_logger_appends_jsonl(tmp_path, monkeypatch):
    import json

    import jx3auto.features.flight.coords as C

    monkeypatch.setattr(C, "read_coords", lambda frame=None: Coord(1.0, 2.0, 3.0, 100.0))
    log = tmp_path / "coords.jsonl"
    logger = C.CoordLogger(log)
    coord = logger.run_once()
    assert coord is not None
    lines = log.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["x"] == 1.0 and row["z"] == 3.0


def test_coord_logger_missing_source_writes_nothing(tmp_path, monkeypatch):
    import jx3auto.features.flight.coords as C

    monkeypatch.setattr(C, "read_coords", lambda frame=None: None)
    log = tmp_path / "coords.jsonl"
    assert C.CoordLogger(log).run_once() is None
    assert not log.exists()
