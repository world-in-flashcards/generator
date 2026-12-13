"""Rulings that a region has no flag or emblem: the table, the readings, and that a file always wins."""

from pathlib import Path

import pytest

from src import assets, noimage
from src import datasets
from src.config import DEFAULT_NOTES_FILE


def write(path, *rows):
    path.write_text("\t".join(noimage.COLUMNS) + "\n" + "".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")


def test_a_ruling_needs_a_role_a_reason_and_a_source(tmp_path):
    table = tmp_path / "no_image.tsv"
    write(table, ("TUR.1_1", "flag", "national flag by law", "https://example.org", ""))
    assert noimage.load(table) == {("TUR.1_1", "flag"): "national flag by law"}
    for bad, message in ((("X.1_1", "banner", "r", "https://e", ""), "role"),
                         (("X.1_1", "flag", "", "https://e", ""), "no reason"),
                         (("X.1_1", "flag", "r", "a book", ""), "no source URL")):
        write(table, bad)
        with pytest.raises(noimage.NoImageProblem, match=message):
            noimage.load(table)
    write(table, ("X.1_1", "flag", "r", "https://e", ""), ("X.1_1", "flag", "r", "https://e", ""))
    with pytest.raises(noimage.NoImageProblem, match="twice"):
        noimage.load(table)


def test_readings_skip_named_exceptions_and_units_that_have_a_flag():
    units = {
        "CG": [("COG.1_1", "CG-11"), ("COG.2_1", "CG-16"), ("COG.3_1", ""), ("COG.4_1", "CG-2")],
        "TR": [("TUR.1_1", "TR-01"), ("TUR.2_1", "")],
        "PK": [("PK-IS", "PK-IS"), ("PK-PB", "PK-PB")],
    }
    rows, conflicts = noimage.rows_from_readings(units, lambda code: code == "COG.4_1", "2026-09-14",
                                                 overturned={})
    ruled = {r["code"] for r in rows}
    # CG-16 has a flag by the note; an unmapped unit could be CG-16; COG.4_1 has a file.
    assert ruled >= {"COG.1_1", "TUR.1_1", "TUR.2_1", "PK-IS"}
    assert not ruled & {"COG.2_1", "COG.3_1", "COG.4_1", "PK-PB"}
    assert [c[0] for c in conflicts] == ["COG.4_1"]
    assert all(r["role"] == "flag" and noimage.ISO3166_FLAGS_COMMIT in r["source"] for r in rows)


def test_merge_never_rewrites_a_ruling(tmp_path):
    table = tmp_path / "no_image.tsv"
    write(table, ("TUR.1_1", "flag", "read by a person", "https://example.org", ""))
    added = noimage.merge(table, [{"code": "TUR.1_1", "role": "flag", "reason": "other", "source": "https://x",
                                   "#note": ""},
                                  {"code": "TUR.2_1", "role": "flag", "reason": "r", "source": "https://x",
                                   "#note": ""}])
    assert added == 1
    assert noimage.load(table)[("TUR.1_1", "flag")] == "read by a person"


def test_the_committed_rulings_never_contradict_a_checked_asset():
    """A file outranks a ruling: no row may stand where assets/media holds that role."""
    table = noimage.table_path(datasets.resolve(DEFAULT_NOTES_FILE))
    ruled = noimage.load(table)
    contradicted = sorted((code, role) for code, role in ruled
                          if any(r == role for r, _, _ in assets.find(datasets.resolve("assets/media"), code)))
    assert not contradicted, f"ruled to have none, but assets/media has one: {contradicted}"


def test_a_ruling_dropped_on_evidence_is_not_seeded_again():
    """The readings still cover Turkey, Trinidad and the Maldives; the dropped codes get no row."""
    units = {"TR": [("TR-34", "TR-34"), ("TR-41", "TR-41")],
             "TT": [("TT-CHA", "TT-CHA")],
             "MV": [("MV-01", "MV-01"), ("MV-02", "MV-02")]}
    rows, conflicts = noimage.rows_from_readings(units, lambda code: code == "TT-CHA", "2026-09-27")
    ruled = {r["code"] for r in rows}
    assert ruled == {"TR-41", "MV-02"}
    # An overturned code is skipped before the file test, so it is not reported as a conflict either.
    assert not conflicts
    # Without the table the old behaviour comes back - which is what the table exists to stop.
    rows, _ = noimage.rows_from_readings(units, lambda code: False, "2026-09-27", overturned={})
    assert {"TR-34", "TT-CHA", "MV-01"} <= {r["code"] for r in rows}


def test_every_overturned_ruling_says_when_and_why_and_is_not_in_the_table():
    table = noimage.table_path(datasets.resolve(DEFAULT_NOTES_FILE))
    ruled = noimage.load(table)
    # + Cat Island, Inagua, New Providence (2026-10-13); - ZWE.2_1 (2026-10-18, its overturn's basis reversed);
    # + GM-W (2026-10-20: the Brikama Area Council's flag on FOTW)
    assert len(noimage.OVERTURNED) == 19 + 93 + 3 + 1 + 3 - 1 + 1
    rows = {(r["code"], r["role"]): r for r in noimage._existing(table)}
    for code, overturned in noimage.OVERTURNED.items():
        assert overturned.date in ("2026-09-17", "2026-09-27", "2026-10-11", "2026-10-13", "2026-10-20"), code
        assert len(overturned.why) > 40, code   # the evidence that dropped it (no_image_overturned.tsv)
        # What stays dropped is the seed's reading. A later ruling on the unit itself - the provisional,
        # tier or dropped-by-ruling rows ruled 2026-10-18 by Jens Nordmark (@nordmarj) - may rule the role.
        row = rows.get((code, "flag"))
        assert row is None or row["source"] != noimage.ISO3166_FLAGS_NOTES, \
            f"{code} is overturned but no_image.tsv still rules it on the seed's reading"


def test_the_seed_dry_run_adds_no_dropped_ruling_and_changes_nothing(monkeypatch):
    """The real seed over the real regions: none of the dropped codes would be written back."""
    from src import cli
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if not (Path(cfg.reports_dir) / "crosscheck.json").exists():
        pytest.skip("reports/crosscheck.json is not on disk")
    table = noimage.table_path(cfg.notes_file)
    before = table.read_bytes()
    rows, conflicts, skipped = cli._seed_no_image_rows(cfg)
    monkeypatch.setattr(cli, "_seed_no_image_rows", lambda _: (rows, conflicts, skipped))  # 20 s once is enough
    assert cli._seed_no_image(cfg, apply=False) == 0
    assert table.read_bytes() == before
    written = {r["code"] for r in noimage.new_rows(table, rows)}
    assert not written & set(noimage.OVERTURNED)
    assert not {r["code"] for r in rows} & set(noimage.OVERTURNED)
    assert not {c for c, _, _ in conflicts} & set(noimage.OVERTURNED)
    assert set(skipped) == set(noimage.OVERTURNED)


def test_the_small_territories_rulings_stand_and_the_seed_cannot_touch_them():
    """Ruled 2026-09-28 by Jens Nordmark (@nordmarj): 55 flag slots in ten small countries and
    territories, each naming its evidence tier. The seed covers none of these countries, and
    `merge` never rewrites a row it holds, so no rerun of `--seed-no-image` can add or overwrite one."""
    import csv

    table = noimage.table_path(datasets.resolve(DEFAULT_NOTES_FILE))
    with open(table, encoding="utf-8-sig", newline="") as fh:
        rows = [r for r in csv.DictReader(fh, delimiter="\t")
                if "research into small territories' first-level units" in r["#note"]]
    from src.notedata import country_of

    counts = {}
    for r in rows:
        counts[country_of(r["code"])] = counts.get(country_of(r["code"]), 0) + 1
        assert r["role"] == "flag"
        assert "ruled 2026-09-28 by Jens Nordmark (@nordmarj)" in r["#note"], r["code"]
        assert r["#note"].startswith(("TIER A", "TIER B", "TIER C")), r["code"]
    assert counts == {"KOS": 7, "CYN": 5, "VIR": 3, "ATF": 4, "CYM": 6, "MSR": 3, "WSM": 11,
                      "TON": 5, "VGB": 5, "TCA": 6}
    assert not {country_of(code) for code in noimage.OVERTURNED} & set(counts)
    assert noimage.new_rows(table, [{"code": r["code"], "role": "flag"} for r in rows]) == []
