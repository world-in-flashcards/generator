"""PCGN's factfile centres as R1's fifth opinion (ruled 2026-10-21 by Jens Nordmark (@nordmarj)):
GeoNames > Overture > PCGN > Wikipedia > Natural Earth, joined on codes, less the known-bad rows."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from src import capitalpick as cp
from src import pcgn


def test_pcgn_is_third_in_r1():
    assert cp.PRIORITY == (cp.GEONAMES, cp.OVERTURE, cp.PCGN, cp.WIKIPEDIA, cp.NATURAL_EARTH)
    assert "GeoNames > Overture > PCGN > Wikipedia > Natural Earth" in cp.RULE


def test_pcgn_ranks_below_overture_and_above_wikipedia():
    pts = [cp.Candidate(cp.WIKIPEDIA, 10.0, 10.0, ("Town",), "w", 0.0),
           cp.Candidate(cp.PCGN, 10.001, 10.0, ("Town",), "p", 0.0)]
    assert cp.pick("XX-1", "Town", pts).chosen.source == cp.PCGN
    pts.append(cp.Candidate(cp.OVERTURE, 10.002, 10.0, ("Town",), "o", 0.0))
    assert cp.pick("XX-1", "Town", pts).chosen.source == cp.OVERTURE


def test_a_pcgn_point_naming_another_place_does_not_count():
    pts = [cp.Candidate(cp.PCGN, 10.0, 10.0, ("Elsewhere",), "p", 0.0)]
    assert cp.pick("XX-1", "Town", pts).kind == cp.ANOTHER_PLACE


def test_the_committed_bad_rows_table_reads():
    rows = pcgn.load_bad_rows()
    assert ("Netherlands_Toponymic_Factfile.pdf", "NL-NH") in rows
    assert ("North_Macedonia_Toponymic_Factfile.pdf", "*") in rows
    assert all(r["kind"] in pcgn.BAD_ROW_KINDS for r in rows.values())


def _tsv(path: Path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def test_centre_points_join_on_codes_and_leave_bad_rows_out(tmp_path):
    adm1 = tmp_path / "adm1.tsv"
    cols = ["factfile", "cite", "iso3166_2", "iso_fixed", "name", "centre", "centre_bgn", "centre_script",
            "centre_lat", "centre_lon", "page"]
    _tsv(adm1, cols, [
        ["F.pdf", "web:aaaa", "XX-A", "", "Alpha", "Atown", "", "", "1.0", "2.0", "3"],
        ["F.pdf", "web:aaaa", "XX-B", "", "Beta", "Btown", "", "", "1.5", "2.5", "3"],      # a bad row
        ["F.pdf", "web:aaaa", "", "", "Gamma", "Gtown", "", "", "1.7", "2.7", "3"],         # no code: no join
        ["G.pdf", "web:bbbb", "XX-C", "", "Gamma", "Ctown", "", "", "1.9", "2.9", "4"],      # the whole file bad
    ])
    keys = tmp_path / "keys.tsv"
    _tsv(keys, ["code", "level", "parent", "iso3166_2", "crosswalk_key", "iso_candidate", "former_codes"],
         [["XX.1_1", "1", "XXX", "XX-A", "", "", ""], ["XX.2_1", "1", "XXX", "XX-B", "", "", ""],
          ["XX.3_1", "1", "XXX", "XX-C", "", "", ""], ["Gamma", "1", "XXX", "", "", "", ""]])
    bad = tmp_path / "bad.tsv"
    _tsv(bad, pcgn.BAD_ROW_COLUMNS, [["F.pdf", "XX-B", "factfile-error", "x", "wrong", "web:aaaa p.3", ""],
                                    ["G.pdf", "*", "extraction-error", "x", "misread", "web:bbbb", ""]])
    got = pcgn.centre_points(adm1, keys, bad)
    assert set(got) == {"XX.1_1"}
    assert got["XX.1_1"][0]["cite"] == "web:aaaa (F.pdf p.3, XX-A centre 'Atown')"
    assert "Atown" in got["XX.1_1"][0]["names"]


def test_centre_points_stop_where_the_report_that_joins_them_is_missing(tmp_path, monkeypatch, capsys):
    """Without `reports/keys.tsv` no row joins a card: every PCGN point would be left out, and the pick made without."""
    from src import capitalpick

    adm1 = tmp_path / "adm1.tsv"
    _tsv(adm1, ["factfile", "cite", "iso3166_2", "centre", "centre_lat", "centre_lon", "page"],
         [["F.pdf", "web:aaaa", "XX-A", "Atown", "1.0", "2.0", "3"]])
    gone, bad = tmp_path / "keys.tsv", tmp_path / "bad.tsv"
    with pytest.raises(pcgn.KeysMissing, match="src.keys --write"):
        pcgn.centre_points(adm1, gone, bad)
    assert pcgn.centre_points(tmp_path / "absent.tsv", gone, bad) == {}      # no rows: nothing to join
    monkeypatch.setattr(capitalpick, "run", lambda *a, **kw: pcgn.centre_points(adm1, gone, bad))
    with pytest.raises(SystemExit) as stop:
        capitalpick.main(["--pick"])
    assert stop.value.code == 2 and "keys.tsv is missing" in capsys.readouterr().err


def test_a_bad_row_table_with_an_unknown_kind_is_refused(tmp_path):
    bad = tmp_path / "bad.tsv"
    _tsv(bad, pcgn.BAD_ROW_COLUMNS, [["F.pdf", "XX-B", "typo", "x", "wrong", "web:aaaa", ""]])
    with pytest.raises(pcgn.PcgnProblem):
        pcgn.load_bad_rows(bad)
