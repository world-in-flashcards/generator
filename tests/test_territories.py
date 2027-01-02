"""Dependencies and territories: what a level-0 code that is not a country becomes."""

import pytest
from shapely.geometry import Point

from src.boundaries import RegionRecord, classify
from src.codes import parse_one
from src.notes import build_note, tags_for


def test_a_sovereign_state_has_no_parent():
    assert classify("France", "France", "Sovereign country") == ("country", "")
    assert classify("Finland", "Finland", "Country") == ("country", "")


def test_a_dependency_is_not_a_country_even_when_the_dataset_says_so():
    # Natural Earth labels the French Guiana map unit "Country". Trusting TYPE would put
    # a card in the deck claiming French Guiana is a sovereign state.
    assert classify("French Guiana", "France", "Country") == ("dependency", "France")
    assert classify("Åland", "Finland", "Country") == ("dependency", "Finland")
    assert classify("Greenland", "Denmark", "Country") == ("dependency", "Denmark")


def test_a_disputed_type_outranks_the_sovereign_test():
    assert classify("Mayotte", "France", "Disputed") == ("disputed territory", "France")
    assert classify("Falkland Islands", "United Kingdom", "Disputed") == (
        "disputed territory",
        "United Kingdom",
    )


def test_an_indeterminate_territory_keeps_no_parent_it_does_not_have():
    assert classify("Western Sahara", "Western Sahara", "Indeterminate") == ("territory", "")


def test_an_unknown_type_falls_back_on_the_sovereign_test():
    assert classify("Somewhere", "Somewhere", "Nonsense") == ("country", "")
    assert classify("Somewhere", "Elsewhere", "Nonsense") == ("dependency", "Elsewhere")


def _record(name, category, admin, code="GUF"):
    return RegionRecord(
        code=parse_one(code),
        name_en=name,
        name_native="",
        category=category,
        admin=admin,
        continent="South America",
        geometry=Point(-53, 4),
        sources=["Natural Earth"],
    )


def test_a_dependency_is_filterable_by_type_and_by_parent():
    note = build_note(_record("French Guiana", "dependency", "France"))
    assert "WiF::region-type::dependency" in note.tags
    assert note.fields["admin"] == "France"
    assert note.fields["category"] == "Dependency"


def test_a_sovereign_state_is_tagged_with_its_polity_type():
    # A country card's category is its polity type, so the tag filters as any other.
    tags = tags_for(_record("Finland", "sovereign state", "", code="FIN"))
    assert "WiF::region-type::sovereign-state" in tags


def test_the_continent_tag_is_m49s_with_its_region_nested():
    # Natural Earth files the Maldives under the open ocean; M49 places them in Southern Asia.
    assert "WiF::continent::asia::southern-asia" in tags_for(_record("Maldives", "sovereign state", "", code="MDV"))
    assert "WiF::continent::africa::western-africa" in tags_for(_record("Ghana", "sovereign state", "", code="GHA"))
    # The Americas split by M49's own intermediate regions; a region named as its continent adds nothing.
    assert "WiF::continent::north-america::caribbean" in tags_for(_record("Cuba", "sovereign state", "", code="CUB"))
    assert "WiF::continent::south-america" in tags_for(_record("French Guiana", "dependency", "France"))
    assert "WiF::continent::antarctica" in tags_for(_record("Antarctica", "continent", "", code="ATA"))


def test_a_card_m49_does_not_list_is_placed_by_the_table_or_refused():
    import pytest

    from src import m49

    assert m49.placement("TWN") == m49.Placement("Asia", "Eastern Asia")
    assert m49.placement("XQB") == m49.Placement("Antarctica", "")
    with pytest.raises(m49.M49Problem, match="no row"):
        m49.placement("XXX")


def test_a_subdivision_on_another_continent_is_placed_by_its_own_row():
    from src import m49

    # Asian Russia by federal district; the rest of Russia, the Urals' western side included, stays Europe.
    assert m49.placement("RUS", "RU-PRI") == m49.Placement("Asia", "Northern Asia")
    assert m49.placement("RUS", "RU-SVE") == m49.Placement("Asia", "Northern Asia")
    assert m49.placement("RUS", "RU-PER") == m49.Placement("Europe", "Eastern Europe")
    assert m49.placement("USA", "US-HI") == m49.Placement("Oceania", "Polynesia")
    assert m49.placement("EGY", "EG-SIN") == m49.Placement("Asia", "Western Asia")
    assert m49.placement("TUR", "TR-34") == m49.Placement("Europe", "Southern Europe")
    assert m49.placement("ESP", "ES-CN") == m49.Placement("Africa", "Northern Africa")
    # The table never places a country card.
    assert not set(m49._subdivisions()) & (set(m49._tables()[0]) | set(m49._tables()[1]))


def test_a_second_level_card_is_placed_where_its_first_level_card_is():
    from src import m49, secondlevel

    # The two Canary provinces lie in the Canary Islands, which the table places in Africa.
    assert secondlevel.region_of("ES-GC") == secondlevel.region_of("ES-TF") == "ES-CN"
    assert m49.placement("ESP", "ES-GC") == m49.placement("ESP", "ES-TF") == m49.Placement("Africa", "Northern Africa")
    # A province of the mainland stays with its country, as its community does.
    assert m49.placement("ESP", "ES-SE") == m49.placement("ESP", "ES-AN") == m49.Placement("Europe", "Southern Europe")
    # No second-level card needs a row of its own.
    assert not set(m49._subdivisions()) & set(secondlevel.units())


def _store_with_countries(tmp_path):
    import geopandas as gpd
    from shapely.geometry import box

    from src.boundaries import BoundaryStore

    store = BoundaryStore(tmp_path)
    store._countries = gpd.GeoDataFrame(
        {
            "iso3": ["FRA", "DNK", "GUF", "GRL"],
            "SOVEREIGNT": ["France", "Denmark", "France", "Denmark"],
            # A dependency's row names its sovereign but must not define that code.
            "ADMIN": ["France", "Denmark", "French Guiana", "Greenland"],
            "geometry": [box(0, 0, 1, 1), box(2, 2, 3, 3), box(4, 4, 5, 5), box(6, 6, 7, 7)],
        },
        crs="EPSG:4326",
    ).set_index("iso3", drop=False)
    return store


def test_a_sovereign_name_resolves_to_its_own_code(tmp_path):
    store = _store_with_countries(tmp_path)
    assert store.sovereign_code("France") == "FRA"
    assert store.sovereign_code("Denmark") == "DNK"


def test_a_dependency_row_cannot_claim_the_sovereigns_code(tmp_path):
    # Both France and French Guiana carry SOVEREIGNT "France"; only France may define it.
    store = _store_with_countries(tmp_path)
    assert store.sovereign_code("France") != "GUF"


def test_unresolvable_sovereign_is_empty_not_a_guess(tmp_path):
    store = _store_with_countries(tmp_path)
    assert store.sovereign_code("Atlantis") == ""
    assert store.sovereign_code("") == ""


def test_a_dependency_is_tagged_with_its_sovereign_as_well_as_itself():
    record = _record("French Guiana", "dependency", "France")
    record.sovereign_code = "FRA"
    tags = tags_for(record, country_names={"GUF": "French Guiana", "FRA": "France"})
    assert "WiF::country::French_Guiana" in tags  # itself
    assert "WiF::country::France" in tags  # and its sovereign
    # A country with no name given is tagged by its code.
    assert "WiF::country::GUF" in tags_for(record)
    # Built as a note, the names are the card's own and its `admin`.
    note = build_note(record)
    assert {"WiF::country::French_Guiana", "WiF::country::France"} <= set(note.tags)


def test_a_dependencys_subdivision_carries_its_sovereign_too():
    # Ruled 2026-11-08 by Jens Nordmark (@nordmarj): filtering on the United States finds Puerto
    # Rico's municipalities, as it finds Puerto Rico.
    record = _record("Adjuntas", "municipality", "Puerto Rico", code="PRI.1_1")
    tags = tags_for(record, country_names={"PRI": "Puerto Rico"}, sovereigns={"USA": "United States"})
    assert [t for t in tags if "::country::" in t] == ["WiF::country::Puerto_Rico", "WiF::country::United_States"]


def test_palestine_has_no_sovereign_but_a_changed_natural_earth_raises():
    # Ruled 2026-11-08 by Jens Nordmark (@nordmarj): Palestine is drawn like Taiwan and Kosovo.
    from src.boundaries import NE_SOVEREIGNTY_REFUSED, ne_sovereignty

    # The Siachen Glacier likewise (ruled 2026-11-22 by Jens Nordmark (@nordmarj)): `Kashmir` names no card.
    assert NE_SOVEREIGNTY_REFUSED == {"PSE": "Israel", "KAS": "Kashmir"}
    assert ne_sovereignty("PSE", "Israel") == ""
    assert ne_sovereignty("KAS", "Kashmir") == ""
    assert ne_sovereignty("GUF", "France") == "France"
    with pytest.raises(LookupError):
        ne_sovereignty("PSE", "Palestine")


def test_a_sovereign_state_is_tagged_once():
    record = _record("Finland", "country", "", code="FIN")
    record.sovereign_code = "FIN"  # never duplicated, even if set
    assert [t for t in build_note(record).tags if "::country::" in t] == ["WiF::country::Finland"]


def _multi_unit_store(tmp_path):
    import geopandas as gpd
    from shapely.geometry import box

    from src.boundaries import BoundaryStore

    store = BoundaryStore(tmp_path)
    store._countries = gpd.GeoDataFrame(
        {
            "iso3": ["NOR", "SJM"],
            "NAME_EN": ["Norway", "Svalbard"],
            "ADMIN": ["Norway", "Svalbard"],
            "SOVEREIGNT": ["Norway", "Norway"],
            "TYPE": ["Sovereign country", "Dependency"],
            "CONTINENT": ["Europe", "Europe"],
            "geometry": [box(5, 60, 10, 65), box(10, 77, 20, 80)],
        },
        crs="EPSG:4326",
    ).set_index("iso3", drop=False)
    # Jan Mayen carries Norway's ISO code, so it is reachable only by unit code.
    store._map_units_raw = gpd.GeoDataFrame(
        {"SU_A3": ["NJM", "NOR"], "geometry": [box(-9, 70, -7, 71), box(5, 60, 10, 65)]},
        crs="EPSG:4326",
    )
    return store


def test_an_iso_code_covering_two_map_units_gets_both(tmp_path):
    # ISO 3166-1 SJM is "Svalbard and Jan Mayen" and the EEZ dataset agrees; Natural
    # Earth files Jan Mayen under Norway. Taking land from one and waters from the other
    # would leave a tinted zone 950 km away with a foreign-grey island inside it.
    store = _multi_unit_store(tmp_path)
    record = store.record(parse_one("SJM"))

    assert record.name_en == "Svalbard and Jan Mayen"
    assert record.geometry.intersects(_box(10, 77, 20, 80))  # Svalbard
    assert record.geometry.intersects(_box(-9, 70, -7, 71))  # and Jan Mayen


def test_a_code_covering_one_unit_is_untouched(tmp_path):
    store = _multi_unit_store(tmp_path)
    record = store.record(parse_one("NOR"))
    assert record.name_en == "Norway"
    assert not record.geometry.intersects(_box(-9, 70, -7, 71))


def test_an_unknown_unit_code_raises_rather_than_dropping_territory(tmp_path):
    store = _multi_unit_store(tmp_path)
    import pytest

    with pytest.raises(LookupError):
        store.unit_geometry("ZZZ")


def _box(*args):
    from shapely.geometry import box

    return box(*args)


def _layered_store(tmp_path):
    """Both Natural Earth layers, with the name columns as the real data has them."""
    import geopandas as gpd
    from shapely.geometry import box

    from src.boundaries import BoundaryStore

    store = BoundaryStore(tmp_path)
    # The countries layer names each admin-0 unit in ADMIN. NAME_EN is a display name and
    # may be the formal one, so it is the one column SOVEREIGNT cannot be compared to.
    store._countries = gpd.GeoDataFrame(
        {
            "iso3": ["FRA", "CHN", "TZA"],
            "NAME_EN": ["France", "People's Republic of China", "Tanzania"],
            "ADMIN": ["France", "China", "United Republic of Tanzania"],
            "GEOUNIT": ["France", "China", "Tanzania"],
            "SOVEREIGNT": ["France", "China", "United Republic of Tanzania"],
            "TYPE": ["Sovereign country", "Country", "Sovereign country"],
            "CONTINENT": ["Europe", "Asia", "Africa"],
            "geometry": [box(0, 0, 1, 1), box(2, 2, 3, 3), box(4, 4, 5, 5)],
        },
        crs="EPSG:4326",
    ).set_index("iso3", drop=False)
    # The map units layer holds what the countries layer folds in, and there ADMIN is the
    # *parent* — French Guiana's is "France" — with the unit's own name in GEOUNIT.
    store._map_units = gpd.GeoDataFrame(
        {
            "iso3": ["GUF"],
            "NAME_EN": ["French Guiana"],
            "ADMIN": ["France"],
            "GEOUNIT": ["French Guiana"],
            "SOVEREIGNT": ["France"],
            "TYPE": ["Geo unit"],
            "CONTINENT": ["South America"],
            "geometry": [box(-54, 3, -52, 5)],
        },
        crs="EPSG:4326",
    ).set_index("iso3", drop=False)
    return store


def test_a_states_formal_name_does_not_make_it_a_dependency(tmp_path):
    # SOVEREIGNT is written in the same vocabulary as the unit's own name column, not as
    # NAME_EN. Comparing it against the display name would make nine sovereign states their own
    # dependencies: China, Cape Verde, Czechia, the Gambia, Serbia, Sao Tome, Eswatini,
    # Tanzania and the Vatican, each of which Natural Earth gives a formal NAME_EN.
    record = _layered_store(tmp_path).record(parse_one("CHN"))

    assert record.name_en == "People's Republic of China"  # the display name is untouched
    assert record.category == "country"
    assert record.admin == ""  # and it is nobody's dependency
    assert record.sovereign_code == ""


def test_a_state_whose_geounit_is_the_short_name_is_still_a_state(tmp_path):
    # Tanzania is the trap in the other direction: GEOUNIT is "Tanzania" while ADMIN and
    # SOVEREIGNT are both "United Republic of Tanzania", so reading the map units layer's
    # column out of the countries layer would make it a dependency of itself.
    record = _layered_store(tmp_path).record(parse_one("TZA"))

    assert (record.category, record.admin) == ("country", "")


def test_a_dependency_in_the_map_units_layer_keeps_its_sovereign(tmp_path):
    # French Guiana's ADMIN is "France" there, so the countries layer's column would call
    # it a country. GEOUNIT is what names the unit itself.
    record = _layered_store(tmp_path).record(parse_one("GUF"))

    assert record.name_en == "French Guiana"
    assert record.category == "dependency"
    assert record.admin == "France"
    assert record.sovereign_code == "FRA"


def test_gadm_filenames_use_its_own_codes_where_they_differ(tmp_path):
    # Our ISO3 comes from Natural Earth, which has no ISO 3166-1 code for Kosovo or
    # Northern Cyprus and falls back to its own; GADM invents different ones. Without the
    # mapping the fetch asks for a file that does not exist.
    from src.boundaries import BoundaryStore

    store = BoundaryStore(tmp_path, allow_download=False)
    for iso3, gadm in (("KOS", "XKO"), ("CYN", "ZNC"), ("FIN", "FIN")):   # Finland's codes already agree
        with pytest.raises(FileNotFoundError) as missing:
            store.adm1(iso3)
        assert str(tmp_path / f"gadm41_{gadm}.gpkg") in str(missing.value), iso3
        assert str(missing.value).endswith(f"/gadm41_{gadm}.gpkg"), iso3


def test_the_alias_names_a_file_and_never_the_note_identity():
    # The alias says which file to open, and nothing more: were GADM's GIDs to come through
    # unchanged, Kosovo's country card would be KOS while its seven districts were XKO.1_1 ...
    # XKO.7_1, and a code-derived tag would select the country alone or the districts alone -
    # the two could never be filtered together. A card's code is its identity, so this is
    # identity, not cosmetics.
    from src.boundaries import to_project_gid

    assert to_project_gid("XKO.1_1", "KOS") == "KOS.1_1"
    assert to_project_gid("ZNC.5_1", "CYN") == "CYN.5_1"
    assert to_project_gid("XKO.1.3_1", "KOS") == "KOS.1.3_1"   # level 2 too
    # A country whose code needs no alias is untouched, and so is one whose GID already
    # carries the project code.
    assert to_project_gid("FIN.1_1", "FIN") == "FIN.1_1"
    assert to_project_gid("KOS.1_1", "KOS") == "KOS.1_1"
    # A prefix that merely starts with the same letters is not a country prefix.
    assert to_project_gid("XKOX.1_1", "KOS") == "XKOX.1_1"


# --- GADM's 32-character truncation ------------------------------------------
#
# Measured across all 230 country files carrying an ADM_ADM_1 layer: COUNTRY, NAME_1,
# ENGTYPE_1, TYPE_1, NL_NAME_1 and VARNAME_1 are all cut at exactly 32 characters.


def test_truncated_gadm_values_are_repaired():
    from src.boundaries import repair_truncation

    assert repair_truncation("United States Minor Outlying Isl") == (
        "United States Minor Outlying Islands")
    assert repair_truncation("Districts of Republican Subordin") == (
        "Districts of Republican Subordination")
    # Anything not in the table is returned as it came, including the null marker.
    assert repair_truncation("Finland") == "Finland"
    assert repair_truncation("NA") == ""


def test_a_value_that_is_32_chars_and_complete_is_left_alone():
    # Length flags but does not convict. Three COUNTRY values are exactly 32 characters
    # and entirely correct, so repairing on length alone would corrupt them.
    from src.boundaries import GADM_COMPLETE_AT_32, repair_truncation

    for value in GADM_COMPLETE_AT_32:
        assert len(value) == 32
        assert repair_truncation(value) == value


def _gpkg_with_adm1(tmp_path, iso3, rows):
    """Write a real GADM-shaped GeoPackage, so ``adm1`` runs its own reading path.

    ``rows`` are ``(GID_1, NAME_1, ENGTYPE_1)``. The injection helper above deliberately
    bypasses ``adm1``, which is fine for the null-marker tests but would test nothing here.
    """
    import geopandas as gpd
    from shapely.geometry import box

    from src.boundaries import BoundaryStore

    gdf = gpd.GeoDataFrame(
        {
            "GID_1": [r[0] for r in rows],
            "NAME_1": [r[1] for r in rows],
            "ENGTYPE_1": [r[2] for r in rows],
            "COUNTRY": [iso3] * len(rows),
            "geometry": [box(i, i, i + 1, i + 1) for i in range(len(rows))],
        },
        crs="EPSG:4326",
    )
    gdf.to_file(tmp_path / f"gadm41_{iso3}.gpkg", layer="ADM_ADM_1", driver="GPKG")
    return BoundaryStore(tmp_path, allow_download=False)


def test_a_water_body_is_not_a_first_level_unit(tmp_path):
    # North Macedonia's ADM1 layer is 80 municipalities and one lake. A card asking where
    # Lake Ohrid sits among them teaches a different subject, so the lake is dropped.
    store = _gpkg_with_adm1(tmp_path, "MKD", [
        ("MKD.41_1", "Ohrid", "Municipality"),
        ("MKD.42_1", "Lake Ohrid", "Water body"),
        ("MKD.43_1", "Debarca", "Municipality"),
    ])
    # Dropping a row must not renumber the others - GADM's GIDs are assigned, not
    # positional - so no other note's GUID moves.
    assert list(store.adm1("MKD").index) == ["MKD.41_1", "MKD.43_1"]


def test_asking_for_a_dropped_row_says_why(tmp_path):
    # "No such subdivision" would be a lie: the row is there, it is just not a unit. The
    # message surfaces during validation, before anything renders.
    import pytest

    from src.codes import parse_one

    store = _gpkg_with_adm1(tmp_path, "MKD", [
        ("MKD.41_1", "Ohrid", "Municipality"),
        ("MKD.42_1", "Lake Ohrid", "Water body"),
    ])
    with pytest.raises(LookupError) as excinfo:
        store.record(parse_one("MKD.42_1"))
    assert "water body" in str(excinfo.value)


def test_a_unit_merely_named_after_water_survives(tmp_path):
    # The rule keys on the type and never on the name, which is what keeps Sudan's Red Sea
    # state, Chad's Lac region and Australia's Coral Sea Islands Territory. Getting this
    # backwards would delete three real first-level units.
    store = _gpkg_with_adm1(tmp_path, "SDN", [
        ("SDN.11_1", "Red Sea", "State"),
        ("SDN.12_1", "Lac", "Region"),
        ("SDN.13_1", "Coral Sea Islands Territory", "Territory"),
    ])
    assert len(store.adm1("SDN")) == 3


def test_a_misspelt_unit_type_is_repaired():
    # Four typos hid among 78 legitimate ENGTYPE_1 values, none visible without listing
    # the whole column. They reach a card verbatim, and `autononous region` also split one
    # real category in two.
    from src.boundaries import gadm_type

    assert gadm_type("Autononous Region") == "autonomous region"
    assert gadm_type("Captial City District") == "capital city district"
    assert gadm_type("Metropolian Region") == "metropolitan region"
    assert gadm_type("Commissiary") == "commissary"
    # A correct value is untouched, and so is the pipe-separated and quoted mess GADM also
    # ships - the repair sits on top of the existing normalisation, not instead of it.
    assert gadm_type("Province") == "province"
    assert gadm_type("'autonomous region'") == "autonomous region"
    assert gadm_type("Commune|Municipality") == "commune"
    # `autononous region` mattered more than the others: it split a real category in two,
    # leaving Qaraqalpaqstan alone in a bucket of one beside 15 correct `autonomous
    # region` rows. Verified against the live dataset: UZB.5_1 reads correctly with the repair.


def test_the_spelling_table_only_ever_corrects_spelling():
    # The guard against this table becoming a place to rewrite categories. Every entry must
    # change how a word is spelled, not which word it is: Colombia's `commissary` units are
    # departments since 1991, and moving them belongs to a currency fix, not to this table.
    from src.boundaries import GADM_TYPE_SPELLING

    for wrong, right in GADM_TYPE_SPELLING.items():
        assert wrong == wrong.lower() and right == right.lower(), wrong
        assert wrong != right
        assert len(wrong.split()) == len(right.split()), (wrong, right)


def test_a_national_park_is_deliberately_kept(tmp_path):
    # Northeast Greenland National Park is the unincorporated remainder of the territory
    # and genuinely tiles the map, so dropping it would punch a hole in Greenland rather
    # than remove an intruder. Recorded as a test because it is the obvious next thing to
    # add to the set, and it should not be added.
    from src.boundaries import GADM_NON_ADMIN_TYPES

    assert "national park" not in GADM_NON_ADMIN_TYPES
    store = _gpkg_with_adm1(tmp_path, "GRL", [
        ("GRL.1_1", "Kujalleq", "Commune"),
        ("GRL.2_1", "Northeast Greenland National Park", "National Park"),
    ])
    assert list(store.adm1("GRL").index) == ["GRL.1_1", "GRL.2_1"]


def test_the_two_truncation_tables_stay_consistent():
    # The guard against someone adding a repair that is not one: every key must be a
    # 32-character value, every repair must extend it rather than rewrite it, and no
    # value may be listed as both truncated and complete.
    from src.boundaries import GADM_COMPLETE_AT_32, GADM_TRUNCATIONS

    for truncated, full in GADM_TRUNCATIONS.items():
        assert len(truncated) == 32, truncated
        assert full.startswith(truncated), full
        assert len(full) > len(truncated), full
    assert not (set(GADM_TRUNCATIONS) & GADM_COMPLETE_AT_32)


# --- GADM's "NA" null marker -------------------------------------------------
#
# GADM is generated in R and writes missing values as the literal two-character string
# "NA". Measured across all 254 country files: five ADM1 rows have no name (GBR.1_1
# England, IRL.4_1 Cork, NLD.14_1 Zuid-Holland, MHL.19_1, and one GBR row that is "NA"
# in every column including GID_1), and no legitimate subdivision is named "NA".


def _store_with_adm1(tmp_path, rows):
    import geopandas as gpd
    from shapely.geometry import box

    from src.boundaries import BoundaryStore, drop_unidentified

    store = BoundaryStore(tmp_path)
    gdf = gpd.GeoDataFrame(
        {
            "GID_1": [r[0] for r in rows],
            "NAME_1": [r[1] for r in rows],
            "ENGTYPE_1": ["Constituent Country"] * len(rows),
            "COUNTRY": ["United Kingdom"] * len(rows),
            "geometry": [box(i, i, i + 1, i + 1) for i in range(len(rows))],
        },
        crs="EPSG:4326",
    )
    gdf = drop_unidentified(gdf, "GID_1")
    store._adm1["GBR"] = gdf.set_index("GID_1", drop=False)
    return store


def test_a_row_without_a_code_is_not_a_region(tmp_path):
    # GBR ships a row that is "NA" in every column; expanding --level 1 over it would
    # mint a region whose code was the literal string "NA".
    store = _store_with_adm1(tmp_path, [("GBR.2_1", "Scotland"), ("NA", "NA")])
    # The country's second-level and other-area cards follow its own first level.
    codes = [c.value for c in store.adm1_codes("GBR")]
    assert codes[0] == "GBR.2_1" and "NA" not in codes


def test_an_unnamed_subdivision_fails_instead_of_being_named_after_its_code(tmp_path):
    # placeEng is the answer side of the card. "GBR.1_1" is not an answer.
    from src.codes import Level, RegionCode

    store = _store_with_adm1(tmp_path, [("GBR.1_1", "NA")])
    code = RegionCode(value="GBR.1_1", level=Level.ADM1, country="GBR")
    problems = store.validate([code])
    assert len(problems) == 1
    assert "has no name" in problems[0].reason
    assert "subdivision-source" in problems[0].reason


# --- Natural Earth's invented codes -------------------------------------------


def test_natural_earths_invented_codes_are_recognised():
    # 176 rows across 56 countries carry the "~" marker, plus one X-numbered code
    # without it. Kiribati's only Natural Earth row is "KI-X01~".
    from src.boundaries import is_placeholder_code

    assert is_placeholder_code("KI-X01~")
    assert is_placeholder_code("MX-X01~")
    assert is_placeholder_code("AI-X00")
    assert not is_placeholder_code("FI-18")
    assert not is_placeholder_code("KE-43")
    assert not is_placeholder_code("MX-DIF")


def _ne_admin1(tmp_path, monkeypatch, rows):
    """A store whose Natural Earth admin-1 layer is ``rows``: (code, adm0_a3, name, geometry)."""
    import geopandas as gpd

    from src.boundaries import ISO3166_2_COLUMN, BoundaryStore

    layer = gpd.GeoDataFrame(
        {
            ISO3166_2_COLUMN: [r[0] for r in rows],
            "adm0_a3": [r[1] for r in rows],
            "name": [r[2] for r in rows],
            "geometry": [r[3] for r in rows],
        },
        crs="EPSG:4326",
    )
    store = BoundaryStore(tmp_path)
    monkeypatch.setattr(store, "_read_ne_shapefile", lambda *args, **kwargs: layer)
    return store


def test_a_natural_earth_row_with_an_invented_code_is_not_a_region_named_or_not(tmp_path, monkeypatch):
    # Mexico's 33rd Natural Earth row is an unnamed placeholder, and it would make `MEX --level 1`
    # fail validation despite the policy file saying 32 states. A named one is dropped too:
    # an invented code is no identity, and a GUID keyed on it would duplicate the note once
    # ISO assigns a real code (Paracel Islands as China's 32nd province, Susa beside AZ-SUS).
    from shapely.geometry import box

    store = _ne_admin1(tmp_path, monkeypatch, [
        ("MX-AGU", "MEX", "Aguascalientes", box(0, 0, 1, 1)),
        ("MX-X01~", "MEX", None, box(1, 0, 2, 1)),
        ("-99", "MEX", "Nowhere", box(2, 0, 3, 1)),
        ("KI-X01~", "KIR", "Gilbert Islands", box(5, 5, 6, 6)),
    ])
    assert list(store.admin1_ne("MEX").index) == ["MX-AGU"]
    assert store.admin1_ne("KIR").empty


def test_repeated_natural_earth_codes_are_dissolved(tmp_path, monkeypatch):
    # 60 codes across 24 countries repeat, PH-MNL seventeen times for Metro Manila's
    # cities. Indexing without dissolving would return a frame from gdf.loc[code], which
    # reaches shapely as a FeatureCollection and kills the run mid-render - after
    # validating cleanly, because validation never builds a GeoSeries. The dissolve is
    # recorded, since it can rebuild a unit that no longer exists (Madagascar's provinces).
    from shapely.geometry import box

    store = _ne_admin1(tmp_path, monkeypatch, [
        ("PH-MNL", "PHL", "Manila", box(0, 0, 1, 1)),
        ("PH-MNL", "PHL", "Quezon City", box(1, 0, 2, 1)),
        ("PH-CEB", "PHL", "Cebu", box(5, 5, 6, 6)),
    ])
    units = store.admin1_ne("PHL")
    assert units.index.is_unique and sorted(units.index) == ["PH-CEB", "PH-MNL"]
    manila = units.loc["PH-MNL"]
    assert manila.geometry.geom_type in {"Polygon", "MultiPolygon"}  # not a frame of parts
    assert manila.geometry.area == pytest.approx(2.0)
    assert store._ne_dissolved == {"PH-MNL": ("PHL", 2)}


def test_category_is_one_lowercase_noun():
    # A category is a single noun. Natural Earth stores alternatives pipe-separated
    # (234 admin-1 rows) and GADM wraps four in literal quotes; both would reach the card
    # as written - "voivodeship|province", "'autonomous region'".
    from src.boundaries import _category

    assert _category("Voivodeship|Province") == "voivodeship"
    assert _category("Commune|Municipality") == "commune"
    assert _category("'Autonomous Region'") == "autonomous region"
    assert _category("Special Region|Zone") == "special region"
    assert _category("County") == "county"
    assert _category(None) == ""


# --- second level -------------------------------------------------------------


def test_a_second_level_code_resolves_to_its_first_level_parent(tmp_path):
    from src.boundaries import BoundaryStore
    from src.codes import Level, parse_one

    store = BoundaryStore(tmp_path)
    parent = store.parent_code(parse_one("FRA.11.3_1"))
    assert parent.value == "FR-OCC"
    assert parent.level is Level.ADM1
    # and a first-level code's parent is its country
    assert store.parent_code(parse_one("FR-OCC", {"FR": "FRA"})).value == "FRA"
    assert store.parent_code(parse_one("FRA")) is None


def test_second_level_expansion_is_limited_to_one_parent(tmp_path):
    import geopandas as gpd
    from shapely.geometry import box

    from src.boundaries import BoundaryStore
    from src.codes import parse_one

    store = BoundaryStore(tmp_path)
    # GID_1 is carried on the row: GADM's trailing "_n" differs between levels, so the
    # parent is read rather than rebuilt from the child's string.
    store._adm2["FRA"] = gpd.GeoDataFrame(
        {
            "GID_2": ["FRA.11.1_1", "FRA.11.2_1", "FRA.5.1_1"],
            "GID_1": ["FRA.11_1", "FRA.11_1", "FRA.5_1"],
            "geometry": [box(i, 0, i + 1, 1) for i in range(3)],
        },
        crs="EPSG:4326",
    ).set_index("GID_2", drop=False)

    under_region = [c.value for c in store.adm2_codes(parse_one("FRA.11_1"))]
    assert under_region == ["FRA.11.1_1", "FRA.11.2_1"]  # not the one under FRA.5_1
    assert len(store.adm2_codes(parse_one("FRA"))) == 3  # a country means all of them


def test_level_two_is_refused_where_gadm_s_first_level_is_stale(tmp_path):
    # A level-2 card takes its whole lineage from GADM, so a stale first level would put
    # two tiers on one card with the outer one wrong - Finland's laanit were abolished
    # in 2010. Refused at expansion and at record, so both paths fail the same way.
    import pytest

    from src.boundaries import BoundaryStore
    from src.codes import parse_one

    store = BoundaryStore(tmp_path, gadm_adm1_stale={"FIN"})
    with pytest.raises(LookupError, match="not current"):
        store.adm2_codes(parse_one("FIN.1_1"))
    with pytest.raises(LookupError, match="not current"):
        store.record(parse_one("FIN.1.2_1"))
    # and a country not on the list is untouched by the rule
    assert "SWE" not in store.gadm_adm1_stale


def test_the_stale_list_is_read_from_the_source_file(tmp_path, monkeypatch):
    from src.config import RunConfig

    (tmp_path / "subdivision_sources.toml").write_text(
        'default = "gadm"\n\n[gadm]\nadm1_not_current = ["fin", "NOR"]\n', encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    cfg = RunConfig.load(None)
    assert cfg.gadm_adm1_stale == {"FIN", "NOR"}  # upper-cased, like every other code


def test_level_two_needs_the_country_to_use_gadm_at_level_one(tmp_path):
    """One dataset per country, across levels.

    Sweden's level-1 deck uses Natural Earth codes (SE-AB...) and its level-2 cards would
    be framed on GADM's (SWE.n_1). Measured: zero codes in common. Two decks would then
    hold two different Vastra Gotalands, under different GUIDs and different outlines.
    """
    import pytest

    from src.boundaries import BoundaryStore
    from src.codes import parse_one

    store = BoundaryStore(tmp_path, subdivision_sources={"SWE": "ne"})
    with pytest.raises(LookupError, match="use GADM at level 1"):
        store.adm2_codes(parse_one("SWE.21_1"))
    with pytest.raises(LookupError, match='Set SWE = "gadm"'):
        store.record(parse_one("SWE.21.49_1"))


def test_a_gadm_country_is_unaffected_by_that_rule(tmp_path):
    from src.boundaries import BoundaryStore
    from src.codes import parse_one

    import pytest

    # allow_download=False so this never reaches the network: it should get past the
    # policy guard and fail on the missing file instead.
    store = BoundaryStore(tmp_path, allow_download=False, subdivision_sources={"FRA": "gadm"})
    with pytest.raises((LookupError, FileNotFoundError)) as exc:
        store.adm2_codes(parse_one("FRA.11_1"))
    assert "use GADM at level 1" not in str(exc.value)


def test_a_capital_named_like_its_place_is_eponymous():
    # Ruled 2026-11-09 by Jens Nordmark (@nordmarj): the names equal less a qualifier, the card's own
    # category words, `of`, `the` and `city`; one name merely containing the other is not enough.
    from src.notes import is_eponymous

    assert is_eponymous("Kabul Province", "Kabul", "province")
    assert is_eponymous("Emirate of Dubai", "Dubai", "emirate")
    assert is_eponymous("Canillo (parish)", "Canillo", "parish")
    assert is_eponymous("Kuwait", "Kuwait City", "sovereign state")
    assert is_eponymous("Gwangju", "Gwangju / Muan / Suncheon", "metropolitan city")
    assert not is_eponymous("Andorra", "Andorra la Vella", "sovereign state")
    assert not is_eponymous("Split-Dalmatia County", "Split", "county")
    assert not is_eponymous("Tierra del Fuego", "-", "province")


def test_a_plain_type_word_in_the_name_is_dropped_whatever_the_category():
    # Ruled 2027-01-02 by Jens Nordmark (@nordmarj). The word is dropped from the place's name only.
    from src.notes import is_eponymous

    assert is_eponymous("Province of Ragusa", "Ragusa", "free municipal consortium")
    assert is_eponymous("Region of Murcia", "Murcia", "autonomous community")
    assert is_eponymous("Gambela Region", "Gambela", "regional state")
    assert is_eponymous("Vientiane Prefecture", "Vientiane", "capital city")
    assert not is_eponymous("Corozal District", "Corozal Town", "district")
    assert not is_eponymous("Brussels-Capital Region", "Brussels", "region")
    assert not is_eponymous("Eastern Region", "Koforidua", "region")
