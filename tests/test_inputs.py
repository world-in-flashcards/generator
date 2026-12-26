"""A run that writes a shared store refuses an input that is missing or partial, and leaves the store as it was."""

import csv
import json
from types import SimpleNamespace

import pytest

from src import cli, commonsdepicts, features, fotw, pronunciation, wikidata
from src.config import RunConfig

ITEMS = {"LIE": "Q347", "FJI": "Q712"}


def report_of(folder, codes, unanswered=None):
    """A report holding ``codes``; without ``unanswered`` it is one written before the report named them."""
    folder.mkdir(parents=True, exist_ok=True)
    wikidata.write_report([wikidata.Record(code=c, external=c, item=(ITEMS[c],)) for c in codes], folder)
    path = folder / wikidata.REPORT_FILE
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload.pop("unanswered", None)
    if unanswered is not None:
        payload["unanswered"] = sorted(unanswered)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def bytes_of(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def never(name):
    return lambda *args, **kwargs: pytest.fail(f"a refused run calls no {name}")


# --- the report itself -------------------------------------------------------------------------------------------------

def test_a_report_cut_off_half_way_is_refused_by_name(tmp_path):
    path = report_of(tmp_path, ["LIE"])
    path.write_text(path.read_text(encoding="utf-8")[:40], encoding="utf-8")
    for read in (lambda: wikidata.require_report(tmp_path), lambda: wikidata.require_records(path)):
        with pytest.raises(wikidata.ReportMissing, match=r"wikidata\.json .*--wikidata"):
            read()


def test_the_report_names_the_regions_wikidata_did_not_answer(tmp_path):
    wikidata.write_report([wikidata.Record(code="LIE", external="LIE", item=("Q347",))], tmp_path, unanswered={"XB", "XA"})
    path = tmp_path / wikidata.REPORT_FILE
    assert json.loads(path.read_text(encoding="utf-8"))["unanswered"] == ["XA", "XB"]
    assert wikidata.load_unanswered(tmp_path) == {"XA", "XB"}
    assert [r["code"] for r in wikidata.require_records(path, ["LIE", "XA"])] == ["LIE"]      # asked, and no answer
    with pytest.raises(wikidata.ReportMissing, match="no record for 1 of the regions asked for: XC;.*--wikidata XC"):
        wikidata.require_records(path, ["LIE", "XA", "XC"])


# --- `--wikidata CODES`, which every other tool reads after -------------------------------------------------------------

def narrowed(monkeypatch, answered, live=("FJI", "LIE")):
    store = SimpleNamespace(adm1_codes=lambda code, source: [], subdivision_source=lambda code: "gadm")
    monkeypatch.setattr(cli.BoundaryStore, "from_config", classmethod(lambda cls, cfg: store))
    monkeypatch.setattr(cli, "_wikidata_keys", lambda *a, **k: ({c: c for c in live}, {}, {}, {}, set(live)))
    monkeypatch.setattr(wikidata, "fetch", lambda keys, prop, progress=None: [
        wikidata.Record(code=c, external=c, item=(ITEMS[c],)) for c in keys if c in answered])


def test_a_narrowed_wikidata_pull_with_no_report_to_merge_into_is_refused(tmp_path, monkeypatch):
    narrowed(monkeypatch, {"FJI"})
    monkeypatch.setattr(wikidata, "fetch", never("Wikidata"))
    with pytest.raises(wikidata.ReportMissing, match=r"wikidata\.json is missing or holds no record"):
        cli._report_wikidata(SimpleNamespace(reports_dir=tmp_path), ["FJI"])
    assert not (tmp_path / wikidata.REPORT_FILE).exists()


def test_a_narrowed_wikidata_pull_merges_and_records_what_went_unanswered(tmp_path, monkeypatch):
    report_of(tmp_path, ["LIE"], unanswered={"OLD"})
    narrowed(monkeypatch, set())
    cfg = SimpleNamespace(reports_dir=tmp_path)
    assert cli._report_wikidata(cfg, ["FJI"]) == 0
    assert [r.code for r in wikidata.load_report(tmp_path)] == ["LIE"]
    assert wikidata.load_unanswered(tmp_path) == {"FJI", "OLD"}
    narrowed(monkeypatch, {"FJI"})                                  # answered later: no longer unanswered
    assert cli._report_wikidata(cfg, ["FJI"]) == 0
    assert [r.code for r in wikidata.load_report(tmp_path)] == ["FJI", "LIE"]
    assert wikidata.load_unanswered(tmp_path) == {"OLD"}


def test_a_full_wikidata_pull_needs_no_report(tmp_path, monkeypatch):
    narrowed(monkeypatch, {"LIE"})
    assert cli._report_wikidata(SimpleNamespace(reports_dir=tmp_path)) == 0
    assert [r.code for r in wikidata.load_report(tmp_path)] == ["LIE"]
    assert wikidata.load_unanswered(tmp_path) == {"FJI"}


def test_a_full_wikidata_pull_replaces_a_cut_off_report_and_names_what_leaves_a_whole_one(tmp_path, monkeypatch, capsys):
    path = report_of(tmp_path, ["LIE", "FJI"])
    narrowed(monkeypatch, {"LIE"})
    assert cli._report_wikidata(SimpleNamespace(reports_dir=tmp_path)) == 0
    assert "1 region(s) the report held leave it: FJI" in capsys.readouterr().out
    path.write_text("{", encoding="utf-8")
    assert cli._report_wikidata(SimpleNamespace(reports_dir=tmp_path)) == 0
    assert [r.code for r in wikidata.load_report(tmp_path)] == ["LIE"]


def keys_without_connections(tmp_path, monkeypatch, asked=None):
    from src import connections, crosswalk, secondlevel

    def absent(*args, **kwargs):
        raise FileNotFoundError("reports/connections.json")

    store = SimpleNamespace(level0_codes=lambda: {"LIE"}, subdivision_source=lambda code: "gadm", no_subdivisions=set(),
                            adm1_codes=lambda code, source: [SimpleNamespace(value="LIE.1_1")], overture_dir=tmp_path)
    monkeypatch.setattr(crosswalk, "load_report", lambda directory: [])
    monkeypatch.setattr(secondlevel, "own_items", lambda store: {})
    monkeypatch.setattr(connections, "load", absent)
    return cli._wikidata_keys(store, SimpleNamespace(reports_dir=tmp_path), asked)


def test_a_pull_without_the_connections_drops_no_region_the_report_holds(tmp_path, monkeypatch):
    # LIE.1_1 has no code Wikidata knows: only its Overture counterpart's item reaches it.
    wikidata.write_report([wikidata.Record(code=c, external="Q1", item=("Q1",)) for c in ("LIE", "LIE.1_1")], tmp_path)
    with pytest.raises(wikidata.ReportMissing, match=r"connections\.json.*LIE\.1_1.*src\.crosswalk --combine"):
        keys_without_connections(tmp_path, monkeypatch)
    level0, *_, live = keys_without_connections(tmp_path, monkeypatch, {"LIE"})      # one it can still ask for
    assert level0 == {"LIE": "LIE"} and live == set()       # not asked by all it could be: none is called unanswered


def test_a_first_pull_without_the_connections_still_runs(tmp_path, monkeypatch):
    assert keys_without_connections(tmp_path, monkeypatch)[0] == {"LIE": "LIE"}


# --- the Commons structured-data search -------------------------------------------------------------------------------

def depicts(tmp_path, monkeypatch):
    root = tmp_path / "depicts"
    root.mkdir()
    row = {c: "" for c in commonsdepicts.FIND_COLUMNS}
    commonsdepicts.write(root, [dict(row, code=c, role="flag", file=f"{c}.svg", state="offer") for c in ITEMS])
    monkeypatch.setattr(commonsdepicts, "pairs_to_ask", lambda cfg: (
        [(c, "flag", commonsdepicts.UNDECIDED) for c in ITEMS], {}, {}, []))
    monkeypatch.setattr(commonsdepicts, "evidence_for", lambda *args: None)
    monkeypatch.setattr(commonsdepicts.commons, "judge_walk", lambda finds, evidence: [])
    return root, SimpleNamespace(reports_dir=tmp_path / "reports")


@pytest.mark.parametrize("held", [None, [], ["LIE"]])
def test_the_depicts_search_never_empties_its_tables_for_want_of_the_report(tmp_path, monkeypatch, held):
    root, cfg = depicts(tmp_path, monkeypatch)
    if held is not None:
        report_of(cfg.reports_dir, held)
    before = bytes_of(root)
    with pytest.raises(wikidata.ReportMissing, match="FJI" if held else "missing or holds no record"):
        commonsdepicts.run(cfg, root, offline=True, log=lambda m: None)
    assert bytes_of(root) == before


def test_the_depicts_search_runs_on_a_whole_report(tmp_path, monkeypatch):
    root, cfg = depicts(tmp_path, monkeypatch)
    report_of(cfg.reports_dir, ["LIE"], unanswered={"FJI"})         # Wikidata was asked for Fiji and has nothing
    commonsdepicts.run(cfg, root, offline=True, log=lambda m: None)
    assert fotw.read_rows(root / commonsdepicts.FINDS) == []


def test_the_category_walk_keeps_its_offers_without_the_report(tmp_path, monkeypatch):
    from src import commons

    offers = tmp_path / commons.CATEGORY_OFFERS_FILE
    offers.write_text("code\trole\n", encoding="utf-8")
    monkeypatch.setattr(cli, "_image_regions", lambda cfg: list(ITEMS))
    monkeypatch.setattr(cli, "requests_session", never("network"))
    cfg = SimpleNamespace(reports_dir=tmp_path, notes_file=tmp_path / "regions.tsv", asset_layers=[])
    with pytest.raises(wikidata.ReportMissing):
        cli._commons_categories(cfg, [])
    assert offers.read_text(encoding="utf-8") == "code\trole\n"


def test_the_outdated_pictures_are_not_reported_from_half_the_inputs(tmp_path):
    found = tmp_path / "outdated.json"
    found.write_text("[1]", encoding="utf-8")
    cfg = SimpleNamespace(reports_dir=tmp_path, assets_dir=tmp_path / "media")
    with pytest.raises(wikidata.ReportMissing, match=r"wikidata\.json"):
        cli._report_outdated(cfg)
    report_of(tmp_path, ["LIE"])
    with pytest.raises(wikidata.ReportMissing, match=r"infobox\.json is missing; .*--infobox`"):
        cli._report_outdated(cfg)
    assert found.read_text(encoding="utf-8") == "[1]"


def test_a_picture_is_not_attributed_again_without_the_report(tmp_path):
    with pytest.raises(wikidata.ReportMissing):
        cli._check_attribution(SimpleNamespace(reports_dir=tmp_path, assets_dir=tmp_path / "media"), apply=True)


def test_whose_file_a_picture_is_is_never_decided_without_the_report(tmp_path):
    cfg = SimpleNamespace(reports_dir=tmp_path)
    with pytest.raises(wikidata.ReportMissing):
        cli._own_files(cfg, ["FJI"])
    with pytest.raises(wikidata.ReportMissing):
        cli._national_evidence(cfg, {"FJI"}, {}, [], {})


# --- the pronunciation store ------------------------------------------------------------------------------------------

def pronounced(tmp_path):
    dest = tmp_path / "pronunciation"
    dest.mkdir()
    index = {c: "" for c in pronunciation.INDEX_COLUMNS}
    pronunciation._write_store(
        dest, [{"item": q, "role": ["region"], "codes": [{"code": c, "role": "region"}], "labels": {}} for c, q in ITEMS.items()],
        [dict(index, code=c, region_item=q) for c, q in ITEMS.items()])
    return dest


@pytest.mark.parametrize("held", [None, ["LIE"]])
@pytest.mark.parametrize("words", [["--add", "FJI"], ["--pull"], ["--pull", "--only", "FJI"]])
def test_a_pronunciation_pull_refuses_a_report_without_the_card(tmp_path, monkeypatch, capsys, held, words):
    dest, reports = pronounced(tmp_path), tmp_path / "reports"
    if held:
        report_of(reports, held)
    monkeypatch.setattr(pronunciation, "Fetcher", never("Wikidata"))
    monkeypatch.setattr(pronunciation, "live_codes", lambda *args: list(ITEMS))
    before = bytes_of(dest)
    assert pronunciation.main([*words, "--dest", str(dest), "--reports", str(reports)]) == 2
    said = capsys.readouterr().err
    assert "refused, nothing written" in said and "wikidata.json" in said and "--wikidata" in said
    assert bytes_of(dest) == before


def test_a_new_card_wikidata_does_not_know_is_added_once_the_report_says_so(tmp_path):
    path = report_of(tmp_path, ["LIE"], unanswered={"XX-1"})
    assert pronunciation.recorded(["XX-1"], path, named=True) == {}
    with pytest.raises(wikidata.ReportMissing, match="XX-2"):
        pronunciation.recorded(["XX-2"], path, named=True)
    # a whole pull asks for every card, and stops only where a card's stored item would go
    assert pronunciation.recorded(["LIE", "XX-2"], path, tmp_path) == {"LIE": ("Q347",)}


def test_adopting_by_item_needs_the_report_and_by_code_does_not(tmp_path):
    dest = pronounced(tmp_path)
    assert pronunciation.planned_keys(["FJI"], dest, tmp_path / "wikidata.json") == {"FJI": "FJI"}
    with pytest.raises(wikidata.ReportMissing):
        pronunciation.planned_keys(["FJ-01"], dest, tmp_path / "wikidata.json")


# --- the other writers ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("held", [None, ["LIE"]])
@pytest.mark.parametrize("countries", [[], ["FJI"]])
def test_the_flags_of_the_world_ids_of_a_card_the_report_lacks_are_kept(tmp_path, monkeypatch, capsys, held, countries):
    root = tmp_path / "fotw"
    root.mkdir()
    fotw.write_rows(root / fotw.IDS, fotw.ID_COLUMNS, [
        {"code": c, "item": q, "via": "P163", "fotw_id": c.lower()} for c, q in ITEMS.items()])
    monkeypatch.chdir(tmp_path)
    if held:
        report_of(tmp_path / "reports", held)
    monkeypatch.setattr(fotw, "load_regions", lambda: fotw.Regions(countries=list(ITEMS)))
    monkeypatch.setattr(fotw, "pull_ids", never("Wikidata"))
    before = (root / fotw.IDS).read_bytes()
    assert fotw.run(SimpleNamespace(root=root, countries=countries, pull_ids=True), lambda m: None) == 2
    assert "wikidata.json" in capsys.readouterr().err
    assert (root / fotw.IDS).read_bytes() == before


def test_the_landlocked_table_is_not_written_from_a_report_that_lost_a_country(tmp_path, monkeypatch, capsys):
    table = tmp_path / features.LANDLOCKED_FILE
    with open(table, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, features.LANDLOCKED_COLUMNS, delimiter="\t", lineterminator="\n", restval="")
        writer.writeheader()
        writer.writerow({"code": "LIE", "wikidata": "yes"})
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(features.datasets, "resolve", lambda *args, **kwargs: tmp_path)
    monkeypatch.setattr(features, "landlocked_rows", lambda *args: ([], []))
    before = table.read_bytes()
    assert features.main(["--landlocked", "--apply"]) == 2
    report_of(tmp_path / "reports", ["FJI"])
    assert features.main(["--landlocked", "--apply"]) == 2
    assert "LIE" in capsys.readouterr().err and table.read_bytes() == before


def test_the_command_says_what_is_missing_and_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.RunConfig, "load", classmethod(lambda cls, path: SimpleNamespace(
        reports_dir=tmp_path, codes=["FJI"], codes_file=None, level=None)))
    monkeypatch.setattr(cli.BoundaryStore, "from_config", classmethod(lambda cls, cfg: SimpleNamespace(
        adm1_codes=lambda code, source: [], subdivision_source=lambda code: "gadm")))
    monkeypatch.setattr(cli, "_wikidata_keys", lambda *a, **k: ({"FJI": "FJI"}, {}, {}, {}, {"FJI"}))
    assert cli.main(["--wikidata", "FJI"]) == 2
    assert "refused, nothing written" in capsys.readouterr().err


# --- the tables a run config names -------------------------------------------------------------------------------------

@pytest.mark.parametrize("key", ["notes_file", "status_file", "types_file"])
def test_a_named_table_that_is_missing_is_an_error(tmp_path, key):
    """The measured card lists are read beside the notes file: a path that is not there would leave every map rule
    that works from a list reaching no card."""
    config = tmp_path / "config.toml"
    config.write_text(f'[input]\n{key} = "gone/table.tsv"\n', encoding="utf-8")
    with pytest.raises(FileNotFoundError, match=rf"\[input\] {key}") as caught:
        RunConfig.load(config)
    assert str(tmp_path / "gone" / "table.tsv") in str(caught.value)
    (tmp_path / "gone").mkdir()                                    # the folder alone is not the table
    with pytest.raises(FileNotFoundError):
        RunConfig.load(config)


def test_an_empty_notes_table_is_still_an_empty_deck(tmp_path):
    from src import notedata

    (tmp_path / "regions.tsv").write_text("code\n", encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text('[input]\nnotes_file = "regions.tsv"\n', encoding="utf-8")
    cfg = RunConfig.load(config)
    assert notedata.load(cfg.notes_file).rows == {}


def test_a_config_naming_no_tables_still_loads(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text('[deck]\nname = "Test"\n', encoding="utf-8")
    assert RunConfig.load(config).notes_file is not None
