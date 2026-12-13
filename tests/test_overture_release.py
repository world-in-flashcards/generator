"""Another Overture release, measured side by side, never moves what the pinned one wrote.

The agreement and the crosswalk take the release as a parameter so a new one can be compared before the
pin moves. Everything that reads `reports/agreement.json`, `connections.json` or `crosswalk.json` - the
build, `unitcodes`, `keys` - must keep reading the pinned release's reports, byte for byte, until the
pin itself changes; these tests hold the default path to exactly what it was.
"""

from pathlib import Path

import pandas as pd
import pytest

from src import agreement, connections, crosswalk, overture

NEW = "2026-09-23.0"


def test_the_pinned_release_keeps_the_pinned_report_names():
    for name in (agreement.REPORT, agreement.SUMMARY, connections.REPORT, crosswalk.REPORT_FILE):
        assert agreement.report_name(name) == name
        assert agreement.report_name(name, None) == name
        assert agreement.report_name(name, overture.RELEASE) == name


def test_another_release_writes_beside_the_pinned_reports_never_over_them():
    assert NEW != overture.RELEASE
    assert agreement.report_name(agreement.REPORT, NEW) == f"agreement_ovt{NEW}.json"
    assert agreement.report_name(agreement.SUMMARY, NEW) == f"agreement_ovt{NEW}.tsv"
    assert agreement.report_name(connections.REPORT, NEW) == f"connections_ovt{NEW}.json"
    assert agreement.report_name(crosswalk.REPORT_FILE, NEW) == f"crosswalk_ovt{NEW}.json"


def test_the_overture_edition_stamp_is_the_rows_read_never_the_release(monkeypatch, tmp_path: Path):
    """Ruled 2026-10-22 by Jens Nordmark (@nordmarj): a release reports a country stale only where its rows moved."""
    tables = {overture.RELEASE: {"SE": "aaaa", "FI": "bbbb"}, NEW: {"SE": "aaaa", "FI": "cccc"}}
    monkeypatch.setattr(agreement, "_OVT_DIGESTS", {})
    monkeypatch.setattr(agreement, "_overture_world_digests", lambda mirror, release: tables[release])
    pinned = agreement.edition("ovt", "SWE", tmp_path)
    assert overture.RELEASE not in str(pinned) and pinned["rows"] == "aaaa"
    assert agreement.edition("ovt", "SWE", tmp_path, NEW) == pinned
    assert agreement.edition("ovt", "FIN", tmp_path, NEW) != agreement.edition("ovt", "FIN", tmp_path)
    assert agreement.edition("ovt", "NOR", tmp_path)["rows"] == "none"


class _Read(Exception):
    pass


@pytest.mark.parametrize("release, expected", [(None, overture.RELEASE), (NEW, NEW)])
def test_overture_is_read_from_the_pinned_release_unless_told_otherwise(monkeypatch, tmp_path, release, expected):
    seen = []

    def glob(kind, dest=overture.DEST, release=overture.RELEASE, theme=overture.THEME):
        seen.append((kind, Path(dest), release))
        if len(seen) == 2:
            raise _Read
        return "unused"

    monkeypatch.setattr(overture, "parquet_glob", glob)
    with pytest.raises(_Read):
        agreement._read_overture("SWE", tmp_path / "boundaries", None, release)
    assert seen == [("division_area", tmp_path / "overture", expected),
                    ("division", tmp_path / "overture", expected)]


def test_a_country_run_passes_no_release_by_default(monkeypatch, tmp_path):
    passed = []

    def read(dataset, iso3, data_dir, overture_release=None):
        passed.append(overture_release)
        raise LookupError("nothing here")

    monkeypatch.setattr(agreement, "_read", read)
    result = agreement.country("SWE", str(tmp_path), "gadm")
    assert passed == [None] * len(agreement.DATASETS)
    assert result["editions"] == {} and set(result["missing"]) == set(agreement.DATASETS)


class _Store:
    def __init__(self, data_dir):
        self.data_dir = data_dir

    def admin1_ne_all(self):
        return pd.DataFrame()


def _reports(tmp_path: Path) -> Path:
    reports = tmp_path / "reports"
    reports.mkdir()
    for name in (agreement.REPORT, agreement.report_name(agreement.REPORT, NEW)):
        (reports / name).write_text('[{"iso3": "XXA", "deck_source": "gadm", "pairs": [], "names": {}}]',
                                    encoding="utf-8")
    return reports


def test_a_side_combine_leaves_the_pinned_reports_byte_identical(tmp_path: Path):
    reports = _reports(tmp_path)
    (reports / connections.REPORT).write_bytes(b"pinned connections")
    (reports / crosswalk.REPORT_FILE).write_bytes(b"pinned crosswalk")
    before = {p.name: p.read_bytes() for p in reports.iterdir()}

    got = crosswalk.combine_from_reports([], _Store(tmp_path / "boundaries"), reports, NEW)
    crosswalk.write_report(got, reports, NEW)

    after = {p.name: p.read_bytes() for p in reports.iterdir()}
    assert {n: after[n] for n in before} == before
    assert set(after) - set(before) == {f"connections_ovt{NEW}.json", f"crosswalk_ovt{NEW}.json"}


def test_the_default_combine_still_writes_the_pinned_names(tmp_path: Path):
    reports = _reports(tmp_path)
    got = crosswalk.combine_from_reports([], _Store(tmp_path / "boundaries"), reports)
    crosswalk.write_report(got, reports)
    assert {p.name for p in reports.iterdir()} == {
        agreement.REPORT, f"agreement_ovt{NEW}.json", connections.REPORT, crosswalk.REPORT_FILE}
    assert connections.load(reports)["countries"]["XXA"]["deck_source"] == "gadm"


@pytest.mark.parametrize("flag", ["--ndlsa", "--attributes", "--dissolve-check"])
def test_a_side_release_is_refused_where_only_the_pinned_report_is_read_or_written(flag):
    with pytest.raises(SystemExit):
        agreement.main([flag, "--overture-release", NEW])
