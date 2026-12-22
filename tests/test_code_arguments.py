"""The code arguments of the picture modes: a country, or a card of any level named for itself.

A country stands for itself and every card under it; a first-level or second-level card named
outright stands for itself alone. A word that is neither is refused before anything is read,
and never reaches the boundary store, which would ask a dataset's download host for it.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src import cli
from src import commons
from src import infobox


class Code:
    def __init__(self, value):
        self.value = value


class Store:
    """Two countries: AAA with two first-level units and two second-level ones, BBB with one unit."""

    UNITS = {"AAA": ["AA-1", "AA-2", "AA-1X", "AA-1Y"], "BBB": ["BB-1"]}

    def __init__(self):
        self.asked: list[str] = []

    def level0_codes(self):
        return list(self.UNITS)

    def subdivision_source(self, iso3):
        return "gadm"

    def adm1_codes(self, iso3, source="gadm"):
        self.asked.append(iso3)
        assert iso3 in self.UNITS, f"{iso3} was handed to the store as a country"
        return [Code(value) for value in self.UNITS[iso3]]


CARDS = {"AAA", "BBB", "AA-1", "AA-2", "AA-1X", "AA-1Y", "BB-1"}


def test_a_country_and_a_card_are_told_apart_and_keep_their_order():
    assert cli._split_words(Store(), ["BBB", "AA-1X", "AAA", "AA-1X"], CARDS) == (["BBB", "AAA"], ["AA-1X"])


def test_every_unknown_word_is_refused_at_once_and_never_reaches_the_store():
    store = Store()
    with pytest.raises(SystemExit) as refusal:
        cli._live_codes(None, store, ["AAA", "AA-9", "ZZZ"], CARDS)
    assert "AA-9, ZZZ" in str(refusal.value)
    assert store.asked == []


def test_a_named_country_is_itself_and_every_card_under_it():
    assert cli._live_codes(None, Store(), ["AAA"], CARDS) == ["AA-1", "AA-1X", "AA-1Y", "AA-2", "AAA"]


def test_a_named_second_level_card_is_that_card_alone():
    store = Store()
    assert cli._live_codes(None, store, ["AA-1X"], CARDS) == ["AA-1X"]
    assert store.asked == []


def test_a_card_and_a_country_named_together_are_both_read():
    assert cli._live_codes(None, Store(), ["AA-1Y", "BBB"], CARDS) == ["AA-1Y", "BB-1", "BBB"]


def test_no_word_is_every_country_with_its_cards():
    assert cli._live_codes(None, Store(), [], CARDS) == sorted(CARDS)


def test_the_commons_fetch_reads_a_country_as_before_and_a_card_alone():
    store = Store()
    assert cli._fetch_commons_codes(store, ["BBB", "AAA"], CARDS) == [
        "BBB", "BB-1", "AAA", "AA-1", "AA-2", "AA-1X", "AA-1Y"]
    assert cli._fetch_commons_codes(store, ["AA-1Y", "AA-1X"], CARDS) == ["AA-1Y", "AA-1X"]
    assert store.asked == ["BBB", "AAA"]


def test_the_asset_passes_visit_the_second_level_cards_the_report_does_not_list():
    reported = ["AA-1", "AA-2", "AAA", "BB-1", "BBB"]
    assert cli._asset_codes(Store(), [], reported, CARDS, second_level={"AA-1X": None, "AA-1Y": None}) == [
        "AA-1", "AA-1X", "AA-1Y", "AA-2", "AAA", "BB-1", "BBB"]


def test_the_asset_passes_take_a_country_from_the_store_and_a_card_alone():
    store = Store()
    assert cli._asset_codes(store, ["BBB"], ["OLD-1"], CARDS) == ["BB-1", "BBB"]
    assert cli._asset_codes(store, ["AA-1X", "AA-2"], [], CARDS) == ["AA-1X", "AA-2"]
    assert store.asked == ["BBB"]


def offer(code, role="flag", state=infobox.STATE_OFFER):
    blank = {name: "" for name in infobox.OFFERS_COLUMNS}
    return infobox.Offer(**{**blank, "code": code, "role": role, "state": state, "country": code[:2]})


def test_a_narrowed_infobox_scan_keeps_every_other_regions_rows(tmp_path):
    path = infobox.write_offers([offer("AA-1"), offer("AA-1X", "arms"), offer("BB-1")], tmp_path)
    merged = cli._merged_offers([offer("AA-1X", "flag")], path, scope=["AA-1X", "AA-1Y"])
    assert [(o.code, o.role) for o in merged] == [("AA-1", "flag"), ("AA-1X", "flag"), ("BB-1", "flag")]


def test_a_scan_of_everything_is_the_whole_list(tmp_path):
    path = infobox.write_offers([offer("AA-1"), offer("BB-1")], tmp_path)
    assert cli._merged_offers([offer("AA-2")], path, scope=None) == [offer("AA-2")]


# --- the Commons fetch, read from the items and as a dry run ---------------------------------


def run_fetch(tmp_path, monkeypatch, records=None, **options):
    """`--fetch-commons AA-1X` over fixtures: one second-level card whose item names a flag and arms."""
    if records is None:
        records = {"AA-1X": SimpleNamespace(code="AA-1X", external="AA-1X", item=("Q7",),
                                             flag=("Flag of X.svg",), arms=("Arms of X.svg",))}
    staging = tmp_path / "commons"
    staging.mkdir()
    (staging / "AA-1X-f1.png").write_bytes(b"an earlier run's file")
    calls: list[str] = []

    def never(name):
        def refuse(*args, **kwargs):
            raise AssertionError(f"{name} was called")
        return refuse

    def items(keys, session=None):
        calls.append("item_statements")
        assert keys == ({"AA-1X": ("Q7",)} if "AA-1X" in records else {})
        return {"AA-1X": [commons.Statement("flag", "Flag of X.svg"),
                          commons.Statement("arms", "Arms of X.svg", end="2001-01-01T00:00:00Z")]} if keys else {}

    monkeypatch.setattr(cli.BoundaryStore, "from_config", classmethod(lambda cls, cfg: Store()))
    monkeypatch.setattr("src.wikidata.load_report", lambda directory: list(records.values()))
    monkeypatch.setattr(cli, "requests_session", lambda: None)
    monkeypatch.setattr(commons, "statements", never("the query service"))
    monkeypatch.setattr(commons, "item_statements", items)
    monkeypatch.setattr(commons, "categories", lambda names, session=None: {n: [] for n in names})
    monkeypatch.setattr(commons, "metadata", lambda names, session=None: {
        n: {"licence": "CC0", "credit": "somebody"} for n in names})
    for name in ("fetch", "store", "write_sources", "write_report"):
        monkeypatch.setattr(commons, name, never(name))
    monkeypatch.setattr(commons, "unstage_duplicate_seals", lambda directory, layers, dry_run=False: (
        [("ZZ-1-e2.png", "ZZ-1-e1.png", 0.0)] if dry_run else never("a removal")()))
    cfg = SimpleNamespace(reports_dir=tmp_path / "reports", notes_file=tmp_path / "regions.tsv",
                          asset_layers=[staging])
    status = cli._fetch_commons(cfg, ["AA-1X"], staging, cards=CARDS, **options)
    return status, staging, calls


def test_a_dry_run_from_the_items_asks_no_query_service_and_writes_nothing(tmp_path, monkeypatch, capsys):
    status, staging, calls = run_fetch(tmp_path, monkeypatch, item_statements=True, dry_run=True)
    said = capsys.readouterr().out
    assert status == 0 and calls == ["item_statements"]
    assert "would stage AA-1X-f1.svg <- Flag of X.svg [CC0]" in said
    assert "set aside: Arms of X.svg - " + commons.SET_ASIDE_ENDED + " (2001-01-01)" in said
    # The earlier run's file is named as one a run would remove, and is still there.
    assert "would remove from staging, no longer chosen: AA-1X-f1.png" in said
    assert "would unstage ZZ-1-e2.png: the same picture as ZZ-1-e1.png" in said
    assert sorted(p.name for p in staging.iterdir()) == ["AA-1X-f1.png"]
    assert not (tmp_path / "reports").exists()


def dispatched(monkeypatch, *flags):
    """What `geo-deck --fetch-commons AA-1X <flags>` hands `_fetch_commons`."""
    got = {}

    def record(cfg, countries, directory, **kwargs):
        got.update(kwargs, countries=countries)
        return 0

    monkeypatch.setattr(cli.RunConfig, "load", classmethod(lambda cls, path: SimpleNamespace()))
    monkeypatch.setattr(cli, "_fetch_commons", record)
    assert cli.main(["--fetch-commons", *flags, "AA-1X"]) == 0
    return got


def test_the_commons_fetch_is_a_dry_run_unless_applied(monkeypatch):
    # As every other fetch and fill: a run that stages, removes and rewrites attribution rows is
    # asked for by name, so a picture held out of the layers is not brought back by a bare rerun.
    assert dispatched(monkeypatch)["dry_run"] is True
    assert dispatched(monkeypatch, "--apply")["dry_run"] is False
    # `--dry-run` keeps its meaning, alone or beside --apply.
    assert dispatched(monkeypatch, "--dry-run")["dry_run"] is True
    assert dispatched(monkeypatch, "--dry-run", "--apply")["dry_run"] is True


def test_a_picture_held_out_with_no_rejected_row_is_named_by_the_dry_run(tmp_path, monkeypatch, capsys):
    # A held-out picture whose slot is empty again is staged by the next applied fetch: the dry
    # run names it before anything is written, and only a `rejected.tsv` row keeps it out.
    status, staging, _ = run_fetch(tmp_path, monkeypatch, item_statements=True, dry_run=True)
    assert "would stage AA-1X-f1.svg <- Flag of X.svg" in capsys.readouterr().out
    assert sorted(p.name for p in staging.iterdir()) == ["AA-1X-f1.png"]

    ruled = tmp_path / "ruled"
    ruled.mkdir()
    (ruled / infobox.REJECTED_FILE).write_text(
        "\t".join(infobox.REJECTED_COLUMNS) + "\n"
        "AA-1X\tflag\tFlag of X.svg\ta logo on a plain field\truled by hand\t2026-12-22\n", encoding="utf-8")
    status, staging, _ = run_fetch(ruled, monkeypatch, item_statements=True, dry_run=True)
    said = capsys.readouterr().out
    assert "would stage AA-1X-f1.svg" not in said
    assert f"set aside: Flag of X.svg - {commons.SET_ASIDE_REJECTED}" in said


def test_a_code_the_report_does_not_hold_loses_nothing_and_is_named(tmp_path, monkeypatch, capsys):
    # A code with no Wikidata record has nothing chosen because nothing was read; its staged
    # files are not "no longer chosen". The report must hold a record for some other code.
    other = {"BB-1": SimpleNamespace(code="BB-1", external="BB-1", item=(), flag=(), arms=())}
    status, staging, calls = run_fetch(tmp_path, monkeypatch, records=other, item_statements=True, dry_run=True)
    said = capsys.readouterr()
    assert status == 1
    assert "would remove" not in said.out
    assert "1 region(s) not read" in said.err and "AA-1X" in said.err
    assert sorted(p.name for p in staging.iterdir()) == ["AA-1X-f1.png"]
