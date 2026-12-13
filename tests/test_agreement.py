"""The pairwise geometry comparison, on shapes small enough to reason about by hand."""

import geopandas as gpd
import pytest
from shapely.geometry import box

from src import agreement
from src import datasets


def layer(units: dict) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({"unit": list(units), "name": list(units)}, geometry=list(units.values()),
                            crs="EPSG:3857")


def verdicts(result):
    return {u[0]: (u[1], u[4]) for u in result.units}


def test_identical_layers_are_the_same_unit_for_unit():
    a = layer({"A1": box(0, 0, 10, 10), "A2": box(10, 0, 20, 10)})
    b = layer({"B1": box(0, 0, 10, 10), "B2": box(10, 0, 20, 10)})
    result = agreement.compare("a", a, "b", b)
    assert result.same == 2
    assert verdicts(result) == {"A1": ("B1", "same"), "A2": ("B2", "same")}


def test_a_merged_unit_is_split_across_the_other_layer():
    # Cuba's pre-2011 La Habana against Artemisa and Mayabeque: one old unit, two new ones.
    old = layer({"OLD": box(0, 0, 20, 10), "EAST": box(20, 0, 30, 10)})
    new = layer({"W": box(0, 0, 10, 10), "E": box(10, 0, 20, 10), "EAST": box(20, 0, 30, 10)})
    result = agreement.compare("old", old, "new", new)
    assert verdicts(result)["OLD"][1] == "split"
    assert verdicts(result)["EAST"] == ("EAST", "same")
    assert result.same == 1 and result.a_split == 1
    back = agreement.compare("new", new, "old", old)
    assert back.b_split == 1
    # W and E each lie wholly inside OLD, but OLD is not mostly inside either: not the same.
    assert verdicts(back)["W"][1] == "unmatched"


def test_a_coastline_drawn_further_out_is_not_a_disagreement():
    # Shares are taken against the land both layers cover, so B's extra sea margin does not count.
    a = layer({"A1": box(0, 0, 10, 10), "A2": box(10, 0, 20, 10)})
    b = layer({"B1": box(-5, -5, 10, 10), "B2": box(10, -5, 25, 10)})
    assert agreement.compare("a", a, "b", b).same == 2
    assert agreement.compare("b", b, "a", a).same == 2


def test_a_moved_border_is_same_when_slight_and_redrawn_when_not():
    a = layer({"A1": box(0, 0, 10, 10), "A2": box(10, 0, 20, 10)})
    near = layer({"B1": box(0, 0, 10.5, 10), "B2": box(10.5, 0, 20, 10)})
    far = layer({"B1": box(0, 0, 12, 10), "B2": box(12, 0, 20, 10)})
    assert agreement.compare("a", a, "b", near).same == 2
    # GADM's generalised Turkish provinces: each still the other's best match, at 0.7-0.9.
    result = agreement.compare("a", a, "b", far)
    assert verdicts(result)["A2"] == ("B2", "redrawn")
    assert result.same + result.redrawn == 2


def test_revise_rederives_verdicts_from_stored_shares():
    stored = {"iso3": "XXX", "deck_source": "gadm", "datasets": {"gadm": 2, "gb": 2},
              "names": {"gadm": {"X.1_1": "One", "X.2_1": "Two"}},
              "pairs": [{"a": "gadm", "b": "gb", "n_a": 2, "n_b": 2, "same": 0, "a_split": 1, "b_split": 0,
                         "units": [["X.1_1", "X-1", 0.85, 0.88, "unmatched"],
                                   ["X.2_1", "X-2", 0.6, 0.0, "split"]]}],
              "deck_units": [{"unit": "X.1_1"}, {"unit": "X.2_1"}]}
    revised = agreement.revise(stored)
    assert [u[4] for u in revised["pairs"][0]["units"]] == ["redrawn", "split"]
    assert revised["pairs"][0]["redrawn"] == 1
    assert revised["deck_units"][0]["redrawn_by"] == ["gb"] and revised["deck_units"][0]["name"] == "One"
    assert revised["deck_units"][1]["confirmed_by"] == [] and revised["deck_units"][1]["redrawn_by"] == []


def test_a_unit_with_no_counterpart_is_unmatched():
    a = layer({"A1": box(0, 0, 10, 10), "ISLAND": box(100, 100, 110, 110)})
    b = layer({"B1": box(0, 0, 10, 10)})
    assert verdicts(agreement.compare("a", a, "b", b))["ISLAND"] == ("", "unmatched")


def test_the_summary_counts_pairs_once_in_dataset_order(tmp_path):
    result = {"iso3": "XXX", "deck_source": "gadm", "datasets": {"gadm": 2, "ovt": 2},
              "pairs": [{"a": "gadm", "b": "ovt", "n_a": 2, "n_b": 2, "same": 1, "units": []},
                        {"a": "ovt", "b": "gadm", "n_a": 2, "n_b": 2, "same": 1, "units": []}],
              "deck_units": [{"unit": "X.1_1", "confirmed_by": ["ovt"], "of": 1},
                             {"unit": "X.2_1", "confirmed_by": [], "of": 1}]}
    path = tmp_path / "agreement.tsv"
    agreement.write_summary([result, {"iso3": "YYY", "error": "boom"}], path)
    header, xxx, yyy = path.read_text(encoding="utf-8").splitlines()
    columns = header.split("\t")
    row = dict(zip(columns, xxx.split("\t")))
    assert row["gadm~ovt"] == "1+0/2:2" and "ovt~gadm" not in columns
    assert row["confirmed_by_all_others"] == "1" and row["confirmed_by_none"] == "1"
    assert "boom" in yyy


# --- the dissolve that hid a stale tier --------------------------------------


def test_a_dissolve_that_rebuilds_an_abolished_tier_is_flagged():
    # Madagascar: 22 Natural Earth rows are the current regions, each stamped with the code of
    # the province it was carved from, so the loader's union rebuilds the six provinces abolished
    # in 2009 - which the report would read as Natural Earth confirming the deck.
    results = [{"iso3": "MDG", "deck_source": "gadm",
                "datasets": {"gadm": 6, "ne": 6, "gb": 22, "ovt": 24, "cod": 24}}]
    dissolved = {f"MG-{n}": ("MDG", rows) for n, rows in zip("ADFMTU", (3, 2, 5, 4, 4, 4))}
    suspect = agreement.dissolve_suspects(results, dissolved)
    assert [r["iso3"] for r in suspect] == ["MDG"]
    assert suspect[0]["ne_rows"] == 22 and suspect[0]["ne_dissolved"] == 6
    assert set(suspect[0]["agrees_with_rows"]) == {"gb", "ovt", "cod"}


def test_a_dissolve_that_rebuilds_the_real_unit_is_not_flagged():
    # Metro Manila arrives as seventeen city rows under one `PH-MNL`, and they genuinely are one
    # ISO unit: the union is the answer, not a defect. Nothing else draws a finer tier the deck lacks.
    results = [{"iso3": "PHL", "deck_source": "ovt",
                "datasets": {"ovt": 18, "ne": 83, "gadm": 81, "gb": 17}}]
    assert agreement.dissolve_suspects(results, {"PH-MNL": ("PHL", 17)}) == []


def test_no_dissolve_no_suspicion():
    results = [{"iso3": "FRA", "deck_source": "gadm", "datasets": {"gadm": 13, "ne": 13, "gb": 13}}]
    assert agreement.dissolve_suspects(results, {}) == []


# --- a dataset with no row says why ------------------------------------------
#
# A swallowed error makes a country compared against three datasets read as though it had been compared
# against four: Canada's Overture regions read fine and Quebec breaks `set_precision` on the way in.
# "The source has nothing here" and "it raised" are different facts.


def two_units(prefix: str = "U") -> gpd.GeoDataFrame:
    """Two units big enough to survive preparation - MIN_PART_M2 drops anything smaller."""
    return layer({f"{prefix}1": box(0, 0, 100_000, 100_000), f"{prefix}2": box(100_000, 0, 200_000, 100_000)})


def reader(**per_dataset):
    """A `_read` standing in for the stores: each dataset returns, returns nothing, or raises."""
    def read(dataset, iso3, data_dir):
        answer = per_dataset.get(dataset)  # not named: the dataset draws nothing here
        if isinstance(answer, BaseException):
            raise answer
        return answer
    return read


def test_a_dataset_that_raises_on_read_is_recorded_rather_than_dropped(monkeypatch):
    monkeypatch.setattr(agreement, "_read", reader(gadm=two_units("G"), ne=two_units("N"),
                                                   ovt=ValueError("no Parquet driver")))
    result = agreement.country("XXX", "data/boundaries", "gadm")
    assert result["missing"]["ovt"] == {"reason": agreement.UNREADABLE, "detail": "ValueError: no Parquet driver"}
    assert agreement.UNREADABLE in agreement.FAILURES  # loud during the run: ours to fix, not a gap in the data
    # and the country is still compared with the datasets that read
    assert set(result["datasets"]) == {"gadm", "ne"} and result["pairs"] and result["deck_units"]


def test_a_source_that_draws_nothing_here_is_absent_not_a_failure(monkeypatch):
    monkeypatch.setattr(agreement, "_read", reader(
        gadm=two_units("G"), ne=two_units("N"),
        gb=None,                                                     # no file: geoBoundaries has no ADM1
        ovt=LookupError("Overture has no regions for AIA"),          # how every store says "nothing here"
        cod=FileNotFoundError("data/codab/cod-ab-global.zip is missing")))
    missing = agreement.country("AIA", "data/boundaries", "gadm")["missing"]
    assert missing["gb"]["reason"] == agreement.ABSENT and missing["ovt"]["reason"] == agreement.ABSENT
    assert "Overture has no regions" in missing["ovt"]["detail"]
    assert missing["cod"]["reason"] == agreement.NOT_ON_DISK  # the data is simply not mirrored here
    assert not any(missing[d]["reason"] in agreement.FAILURES for d in ("gb", "ovt", "cod"))


def test_a_geometry_that_will_not_prepare_is_recorded_with_its_exception(monkeypatch):
    # Canada exactly: Overture's regions read, and Quebec - valid until simplified - raised.
    from shapely.errors import GEOSException

    monkeypatch.setattr(agreement, "_read", reader(gadm=two_units("G"), ne=two_units("N"), ovt=two_units("O")))
    real = agreement._prepared
    monkeypatch.setattr(agreement, "_prepared", lambda frame: (
        real(frame) if not str(frame["unit"].iloc[0]).startswith("O")
        else (_ for _ in ()).throw(GEOSException("TopologyException: side location conflict at -5771309 6152117"))))
    result = agreement.country("CAN", "data/boundaries", "gadm")
    assert result["missing"]["ovt"]["reason"] == agreement.UNPREPARED
    assert result["missing"]["ovt"]["detail"].startswith("GEOSException: TopologyException")
    assert "ovt" not in result["datasets"] and set(result["datasets"]) == {"gadm", "ne"}


def test_a_first_level_of_one_unit_is_the_country_itself(monkeypatch):
    # geoBoundaries' Spain is a single country-wide shape: nothing to compare, and not a failure.
    monkeypatch.setattr(agreement, "_read", reader(gadm=two_units("G"), ne=two_units("N"),
                                                   gb=layer({"ESP": box(0, 0, 100_000, 100_000)})))
    problem = agreement.country("ESP", "data/boundaries", "gadm")["missing"]["gb"]
    assert problem["reason"] == agreement.ONE_UNIT and problem["reason"] not in agreement.FAILURES


@pytest.mark.parametrize("ovt", [None, LookupError("nothing"), ValueError("boom"), two_units("O")])
def test_every_dataset_with_no_row_says_why(monkeypatch, ovt):
    monkeypatch.setattr(agreement, "_read", reader(gadm=two_units("G"), ovt=ovt))
    result = agreement.country("XXX", "data/boundaries", "gadm")
    assert set(result["datasets"]) | set(result["missing"]) == set(agreement.DATASETS)
    assert not set(result["datasets"]) & set(result["missing"])


def test_the_summary_says_why_a_dataset_has_no_row(tmp_path):
    result = {"iso3": "CAN", "deck_source": "gadm", "datasets": {"gadm": 13},
              "missing": {"ovt": {"reason": agreement.UNPREPARED, "detail": "GEOSException: side location"},
                          "cod": {"reason": agreement.ABSENT, "detail": "no first-level units"}},
              "pairs": [], "deck_units": []}
    path = tmp_path / "agreement.tsv"
    agreement.write_summary([result, {"iso3": "YYY", "error": "boom"}], path)
    header, can, yyy = path.read_text(encoding="utf-8").splitlines()
    assert dict(zip(header.split("\t"), can.split("\t")))["missing"] == "ovt=unprepared cod=absent"
    assert len(yyy.split("\t")) == len(header.split("\t"))


# --- what each dataset says a unit is, and which edition it said it in ----------------------------


def typed(units: dict, local: dict | None = None) -> gpd.GeoDataFrame:
    """Units with a type word each, as `_read` gives them for GADM and Natural Earth."""
    names = list(units)
    return gpd.GeoDataFrame({"unit": names, "name": names, "type": list(units.values()),
                             "type_local": [(local or {}).get(u, "") for u in names]},
                            geometry=[box(i * 100_000, 0, (i + 1) * 100_000, 100_000) for i in range(len(names))],
                            crs="EPSG:3857")


def test_the_type_word_is_kept_as_shipped_and_a_repair_is_recorded_beside_it():
    # GADM ships `Autononous Region` for Qaraqalpaqstan. The repair belongs where it always lived;
    # the defect is evidence about the source, so the report keeps both.
    got = agreement.unit_types("gadm", typed({"UZB.5_1": "Autononous Region", "UZB.1_1": "Region"},
                                             {"UZB.1_1": "Viloyat"}))
    assert got["UZB.5_1"] == {"type": "Autononous Region", "type_repaired": "autonomous region"}
    assert got["UZB.1_1"] == {"type": "Region", "type_local": "Viloyat"}


def test_case_and_quoting_are_not_a_repair():
    # GADM wraps some types in literal quotes; stripping them is reading, not repairing.
    got = agreement.unit_types("gadm", typed({"X.1_1": "'Province'", "X.2_1": "Province"}))
    assert "type_repaired" not in got["X.1_1"] and "type_repaired" not in got["X.2_1"]


def test_a_truncated_gadm_type_is_recorded_with_its_repair():
    got = agreement.unit_types("gadm", typed({"TJK.1_1": "Districts of Republican Subordin"}))
    assert got["TJK.1_1"]["type"] == "Districts of Republican Subordin"
    assert got["TJK.1_1"]["type_repaired"] == "districts of republican subordination"


def test_a_blank_type_is_stored_blank_and_a_dataset_with_none_stores_nothing():
    # Madagascar's GADM rows say nothing; geoBoundaries has no type column at all. Different facts.
    assert agreement.unit_types("gadm", typed({"MDG.1_1": ""}))["MDG.1_1"] == {"type": ""}
    assert agreement.unit_types("gb", typed({"MG-A": "whatever"})) == {}
    assert agreement.unit_types("cod", typed({"MG11": "whatever"})) == {}
    assert set(agreement.TYPED) == {"gadm", "ne", "ovt"}


def test_rows_sharing_one_unit_id_that_disagree_are_all_recorded():
    # Natural Earth's rows are dissolved by code; the stored word is the first row's, as the name is.
    frame = gpd.GeoDataFrame(
        {"unit": ["PH-00", "PH-00"], "name": ["Manila", "Quezon City"],
         "type": ["Metropolitan Area", "Highly Urbanized City"], "type_local": ["", ""]},
        geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)], crs="EPSG:3857")
    got = agreement.unit_types("ne", frame)["PH-00"]
    assert got["type"] == "Metropolitan Area"
    assert got["type_variants"] == ["Highly Urbanized City", "Metropolitan Area"]


def test_only_the_units_the_comparison_holds_are_typed():
    got = agreement.unit_types("ne", typed({"A": "state", "B": "state"}), units={"A"})
    assert set(got) == {"A"}


def test_a_full_run_stamps_every_dataset_it_compared_and_types_the_typed_ones(monkeypatch):
    monkeypatch.setattr(agreement, "_read", reader(gadm=typed({"G1": "Province", "G2": "Province"}),
                                                   gb=two_units("B"), ovt=LookupError("nothing here")))
    monkeypatch.setattr(agreement, "edition", lambda d, iso3, data_dir: {"file": f"{d}-stamp"})
    result = agreement.country("XXX", "data/boundaries", "gadm")
    # A stamp for exactly the datasets that were compared - none for one that drew nothing.
    assert set(result["editions"]) == set(result["datasets"]) == {"gadm", "gb"}
    assert all(result["editions"].values())
    # Type words only where the dataset has them; geoBoundaries gets no key rather than an empty one.
    assert set(result["types"]) == {"gadm"} and set(result["type_editions"]) == {"gadm"}
    assert result["types"]["gadm"]["G1"] == {"type": "Province"}


def test_a_stored_edition_that_moved_is_reported_and_an_unstamped_one_is_not(monkeypatch):
    monkeypatch.setattr(agreement, "edition", lambda d, iso3, data_dir: {"file": "now"})
    results = [
        {"iso3": "AAA", "editions": {"gadm": {"file": "now"}}},                # unchanged
        {"iso3": "BBB", "editions": {"gadm": {"file": "then"}}},               # re-pulled since
        {"iso3": "CCC", "type_editions": {"ne": {"file": "then"}}},            # the type words moved
        {"iso3": "DDD", "names": {"gadm": {}}},                                # compared before stamps
    ]
    stale = agreement.stale_editions(results, datasets.path("boundaries"))
    assert [(s["iso3"], s["stamp"], s["dataset"]) for s in stale] == [
        ("BBB", "editions", "gadm"), ("CCC", "type_editions", "ne")]
    # Unstamped means "not recorded", never "unchanged" - so it is not reported as either.
    assert "DDD" not in {s["iso3"] for s in stale}


def test_an_attribute_pass_never_stamps_the_geometry():
    # The whole guarantee of the edition stamps: overlays computed on older files must not be certified by a
    # pass that only read type words.
    stored = {"iso3": "KEN", "names": {"gadm": {"KEN.1_1": "Baringo"}}, "pairs": ["untouched"]}
    got = {"iso3": "KEN", "types": {"gadm": {"KEN.1_1": {"type": "County"}}},
           "type_editions": {"gadm": {"file": "now"}}, "missing": {}}
    merged = agreement.merge_types(dict(stored), got)
    assert "editions" not in merged
    assert merged["pairs"] == ["untouched"] and merged["names"] == stored["names"]
    assert merged["types"]["gadm"]["KEN.1_1"]["type"] == "County"


def test_every_dataset_has_an_edition_shape():
    # Each dataset names what it pins: an edition, a stamp of the file read, or - Overture - the rows read.
    for dataset in agreement.DATASETS:
        stamp = agreement.edition(dataset, "KEN", datasets.path("boundaries"))
        assert stamp, dataset
    assert set(agreement.edition("ovt", "KEN", datasets.path("boundaries"))) == {"content", "rows"}
    assert "edition" in agreement.edition("cod", "KEN", datasets.path("boundaries"))


def test_a_deck_source_recorded_before_a_country_moved_is_reported():
    # A country moved to another dataset after its geometry ran (Burkina Faso to COD-AB) is reported, not
    # left saying `gadm`: the boundary source is read from the build's own config and nowhere else.
    results = [{"iso3": "BFA", "deck_source": "gadm"}, {"iso3": "KEN", "deck_source": "gb"},
               {"iso3": "XXX", "error": "boom"}]
    configured = {"BFA": "cod", "KEN": "gb"}
    assert agreement.stale_deck_sources(results, configured.get) == [("BFA", "gadm", "cod")]


def test_the_configured_source_follows_the_run_rule_including_no_subdivisions(tmp_path):
    # The check and the writer use one rule. A bare store answers `gadm` for everything, and a
    # config-built one that ignored `no_subdivisions` would report countries stale that are not.
    path = tmp_path / "subdivision_sources.toml"
    path.write_text('default = "gadm"\nno_subdivisions = ["XAD"]\n[country]\nBFA = "cod"\n', encoding="utf-8")
    source_of = agreement.configured_sources(path)
    assert (source_of("BFA"), source_of("KEN"), source_of("XAD")) == ("cod", "gadm", "-")
    results = [{"iso3": "BFA", "deck_source": "cod"}, {"iso3": "XAD", "deck_source": "-"}]
    assert agreement.stale_deck_sources(results, source_of) == []


def test_an_empty_stamp_is_a_stamp():
    # Aruba has nothing to compare, so its stamp is {}; only an absent key means "never recorded".
    results = [{"iso3": "ABW", "editions": {}}, {"iso3": "KEN", "editions": {"gb": {"file": "x"}}},
               {"iso3": "OLD"}, {"iso3": "BAD", "error": "boom"}]
    assert agreement.unstamped(results) == ["OLD"]


def test_a_verdict_agrees_with_the_share_it_is_stored_with():
    # A fresh run and `--revise` must give one answer: every stored row's verdict is what its own
    # stored shares say. Two boxes overlapping 0.8996 of the way store 0.9, which is `same`.
    # Shares are taken against the part the other layer covers, so the edge needs A covered whole
    # but only 89.96% inside its best match - the rest in a neighbour.
    a = layer({"A": box(0, 0, 10_000, 10_000)})
    other = layer({"C1": box(0, 0, 8_996, 10_000), "C2": box(8_996, 0, 10_000, 10_000)})
    (unit, best, share, mutual, verdict), = agreement.compare("a", a, "x", other).units
    assert (best, share) == ("C1", 0.9)          # 0.8996, stored rounded
    assert verdict == agreement.unit_verdict(share, mutual, False) == "same"


# --- the World Bank as a sixth dataset ------------------------------------------------------------


def _bank_admin1(directory):
    """An admin 1 GeoPackage shaped like the release, under the pinned name, in `directory`."""
    from src import worldbank

    rows = [("UKR", "Autonomous Republic of Crimea", "UKR001", box(32, 44, 36, 46)),
            ("UKR", "Sevastopol", "UKR020", box(33.3, 44.4, 33.8, 44.8)),
            ("XKX", "Prishtinë", "XKX006", box(20.9, 42.5, 21.4, 42.9)),
            ("XKX", "Pejë", "XKX005", box(20.0, 42.5, 20.9, 42.9))]
    frame = gpd.GeoDataFrame({"ISO_A3": [r[0] for r in rows], "ISO_A2": [""] * 4, "WB_A3": [r[0] for r in rows],
                              "WB_REGION": ["ECA"] * 4, "WB_STATUS": ["Member State"] * 4,
                              "NAM_0": ["x"] * 4, "NAM_1": [r[1] for r in rows], "ADM1CD_c": [r[2] for r in rows]},
                             geometry=[r[3] for r in rows], crs="EPSG:4326")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / worldbank.ADMIN1
    frame.to_file(target, driver="GPKG", engine="pyogrio")
    return target


@pytest.fixture
def bank(tmp_path, monkeypatch):
    """`data/boundaries` with a World Bank admin 1 fixture the pinned-size check lets through."""
    from src import worldbank

    target = _bank_admin1(tmp_path / "worldbank")
    monkeypatch.setattr(worldbank, "_require", lambda name, dest: target)
    return tmp_path


def test_the_world_bank_is_read_on_its_salb_codes_under_our_kosovo_code(bank):
    frame = agreement._read("wb", "KOS", bank)
    assert sorted(frame["unit"]) == ["XKX005", "XKX006"]
    assert dict(zip(frame["unit"], frame["name"]))["XKX006"] == "Prishtinë"
    assert frame.crs.to_epsg() == 4326 and "type" not in frame.columns  # no type word per unit
    assert "wb" in agreement.DATASETS and "wb" not in agreement.TYPED


def test_a_country_the_world_bank_draws_no_units_for_is_absent(bank):
    # Taiwan is the Bank's CHN032; Western Sahara is an NDLSA polygon with no admin 1.
    frame, problem = agreement._load("wb", "TWN", bank)
    assert frame is None and problem["reason"] == agreement.ABSENT
    assert "ISO_A3 TWN" in problem["detail"]


def test_a_world_bank_mirror_not_on_disk_says_so(tmp_path):
    frame, problem = agreement._load("wb", "UKR", tmp_path)
    assert frame is None and problem["reason"] == agreement.NOT_ON_DISK
    assert "World Bank Official Boundaries - Admin 1.gpkg" in problem["detail"]


def test_the_world_bank_is_compared_with_the_others_in_a_country_run(bank, monkeypatch):
    real = agreement._read
    gadm = gpd.GeoDataFrame({"unit": ["KOS.1_1", "KOS.2_1"], "name": ["Prishtina", "Peja"]},
                            geometry=[box(20.9, 42.5, 21.4, 42.9), box(20.0, 42.5, 20.9, 42.9)], crs="EPSG:4326")
    monkeypatch.setattr(agreement, "_read", lambda d, iso3, data_dir: gadm if d == "gadm" else
                        (real(d, iso3, data_dir) if d == "wb" else None))
    result = agreement.country("KOS", str(bank), "gadm")
    assert result["datasets"] == {"gadm": 2, "wb": 2}
    pair = next(p for p in result["pairs"] if (p["a"], p["b"]) == ("gadm", "wb"))
    assert {u[0]: (u[1], u[4]) for u in pair["units"]} == {"KOS.1_1": ("XKX006", "same"), "KOS.2_1": ("XKX005", "same")}
    assert result["editions"]["wb"] == agreement.edition("wb", "KOS", bank)
    assert result["deck_units"][0]["confirmed_by"] == ["wb"]


def test_the_world_banks_edition_is_its_pin_not_the_file(tmp_path, monkeypatch):
    from src import worldbank

    stamp = agreement.edition("wb", "UKR", datasets.path("boundaries"))
    # no file is read: another country, or a folder holding nothing, stamps the same
    assert agreement.edition("wb", "FRA", tmp_path) == stamp
    path, size, _ = worldbank.FILES[worldbank.ADMIN1]
    monkeypatch.setitem(worldbank.FILES, worldbank.ADMIN1, (path, size, "0" * 64))
    rehashed = agreement.edition("wb", "UKR", datasets.path("boundaries"))
    assert rehashed != stamp                                    # a new file pinned makes a stored stamp stale
    monkeypatch.setattr(worldbank, "VERSION", worldbank.VERSION + 1)
    assert agreement.edition("wb", "UKR", datasets.path("boundaries")) not in (stamp, rehashed)


def test_overlaps_give_both_shares_and_leave_out_slivers():
    # An NDLSA-like area split 3:1 between two cards, a third card touching it along a line only.
    area = gpd.GeoDataFrame({"unit": ["NDLSA X"], "name": ["X"]}, geometry=[box(0, 0, 40_000, 10_000)],
                            crs="EPSG:3857")
    cards = gpd.GeoDataFrame({"unit": ["AAA", "BBB", "CCC"]},
                             geometry=[box(0, 0, 30_000, 20_000), box(30_000, 0, 50_000, 10_000),
                                       box(40_000, 0, 60_000, 10_000)], crs="EPSG:3857")
    [entry] = agreement.overlaps(area, cards, min_km2=1.0)
    assert entry["unit"] == "NDLSA X" and entry["name"] == "X"
    assert [(f["unit"], f["share"]) for f in entry["in"]] == [("AAA", 0.75), ("BBB", 0.25)]
    assert entry["in"][0]["back"] == 0.5 and entry["in"][1]["back"] == 0.5
    assert entry["uncovered"] == 0.0


def test_an_area_no_card_holds_is_wholly_uncovered():
    area = gpd.GeoDataFrame({"unit": ["NDLSA Doklam"]}, geometry=[box(0, 0, 10_000, 10_000)], crs="EPSG:3857")
    cards = gpd.GeoDataFrame({"unit": ["BTN"]}, geometry=[box(10_000, 0, 20_000, 10_000)], crs="EPSG:3857")
    [entry] = agreement.overlaps(area, cards)
    assert entry["in"] == [] and entry["uncovered"] == 1.0


def test_one_datasets_opinion_says_where_it_sides_with_the_deck_and_where_against():
    deck = [{"unit": "A", "confirmed_by": ["wb"], "redrawn_by": []},               # only the Bank holds it
            {"unit": "B", "confirmed_by": ["gb", "ovt"], "redrawn_by": []},        # everyone but the Bank
            {"unit": "C", "confirmed_by": ["gb"], "redrawn_by": ["wb", "ovt"]}]    # everyone
    results = [{"iso3": "XXX", "deck_source": "gadm", "datasets": {"gadm": 3, "gb": 3, "ovt": 3, "wb": 3},
                "names": {"wb": {"W1": "One", "W2": "Two", "W3": "Three"}}, "deck_units": deck,
                "pairs": [{"a": "wb", "b": "gadm", "units": [["W1", "A", 1.0, 1.0, "same"],
                                                              ["W2", "C", 0.8, 0.8, "redrawn"],
                                                              ["W3", "B", 0.5, 0.0, "unmatched"]]}]},
               {"iso3": "YYY", "error": "boom"},
               {"iso3": "ZZZ", "deck_source": "wb", "datasets": {"wb": 2}, "deck_units": deck}]
    [row] = agreement.opinion(results, "wb")
    assert (row["same"], row["redrawn"], row["deck_units_lacking"]) == (1, 1, ["B"])
    assert row["alone"] == ["A"] and row["against"] == ["B"] and row["unmatched"] == ["W3 Three"]
