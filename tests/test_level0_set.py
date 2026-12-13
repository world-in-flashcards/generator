"""What counts as a level-0 unit, and which of them ISO does not name.

These read the real Natural Earth layers, so they skip where the data is not downloaded.
That is the point of them: they are a tripwire on the *dataset*, not on our code.
"""
from pathlib import Path

import pytest

from src.boundaries import NON_ISO_LEVEL0, BoundaryStore
from src import datasets

DATA = datasets.path("boundaries")
COUNTRIES = DATA / "ne_10m_admin_0_countries" / "ne_10m_admin_0_countries.shp"
MAP_UNITS = DATA / "ne_10m_admin_0_map_units" / "ne_10m_admin_0_map_units.shp"

needs_data = pytest.mark.skipif(
    not (COUNTRIES.exists() and MAP_UNITS.exists()),
    reason="Natural Earth admin-0 layers not downloaded",
)


@pytest.fixture(scope="module")
def store():
    return BoundaryStore(DATA, allow_download=False)


@needs_data
def test_the_folded_iso_territories_are_included(store):
    """The countries layer hides eleven ISO-coded territories inside their sovereign.

    A world deck built from that layer alone was short all eleven, and each is small
    enough that nobody noticed. Deriving the set from both layers is what fixed it.
    """
    codes = set(store.level0_codes())
    for folded in ("SJM", "BVT", "CCK", "CXR", "TKL", "BES",
                   "GUF", "GLP", "MTQ", "MYT", "REU"):
        assert folded in codes, f"{folded} is ISO-coded and renderable but was dropped"
    assert set(store.countries()["iso3"]) < codes


@needs_data
def test_a_map_unit_without_an_iso_code_is_not_promoted_to_level_0(store):
    """England, Wallonia and Iraqi Kurdistan are subdivisions wearing a country's
    clothes. They carry no ISO 3166-1 code, which is exactly what keeps them out."""
    codes = set(store.level0_codes())
    for subdivision in ("ENG", "NIR", "BWR", "BFR", "BCR", "IRK", "GEA"):
        assert subdivision not in codes


@needs_data
def test_the_non_iso_codes_are_exactly_the_pinned_set(store):
    """A tripwire on Natural Earth, not on us.

    These fourteen are keyed on NE's own ADM0_A3 because ISO names none of them. Nothing
    external holds those codes steady, so if NE revises one the code changes, the GUID
    changes, and the note orphans on the next import - the same failure that made the
    "~" placeholder codes unusable. Failing here is the only warning there would be.
    """
    assert store.non_iso_level0() == set(NON_ISO_LEVEL0)


@needs_data
def test_the_places_worth_having_are_among_them(store):
    # The rest of the pinned set is uninhabited rocks and boundary artifacts; these five
    # are the reason the fallback exists at all (XAD is the two Sovereign Base Areas, merged).
    for wanted in ("KOS", "CYN", "SOL", "XAD"):
        assert wanted in store.non_iso_level0()


@needs_data
def test_every_level_0_code_resolves_to_a_region(store):
    from src.codes import parse_one

    if not any(datasets.path("boundaries").glob("ne_10m_admin_0_disputed_areas*")):
        pytest.skip("Natural Earth's disputed areas are not on disk")
    alpha2 = store.alpha2_to_alpha3()
    problems = store.validate([parse_one(c, alpha2) for c in store.level0_codes()])
    assert problems == []


@needs_data
def test_a_territory_the_countries_layer_folds_has_its_own_alpha2(store):
    """French Guiana's arrondissements are `GF-1` ... `GF-3` since 2026-10-03 (Overture, provisional
    codes): the countries layer files French Guiana under France, so `GF` reached nothing and the
    codes failed to parse. Every level-0 unit the map-units layer splits takes the register's alpha-2."""
    from src.codes import parse_one

    alpha2 = store.alpha2_to_alpha3()
    assert alpha2["GF"] == "GUF" and alpha2["RE"] == "REU" and alpha2["FR"] == "FRA"
    assert parse_one("GF-3", alpha2).country == "GUF"
    assert set(store.level0_codes()) - set(alpha2.values()) <= store.non_iso_level0()


@needs_data
def test_every_gadm_alias_names_a_region_we_can_reach(store):
    """An alias for a code that cannot exist is a signpost to a road that is not there.

    "CLP": "XCL" was exactly that: Natural Earth files Clipperton under France's ISO code
    in the map-units layer, so CLP never resolves and the alias could never fire.
    """
    from src.boundaries import GADM_CODE_ALIASES

    codes = set(store.level0_codes())
    for ours in GADM_CODE_ALIASES:
        assert ours in codes, f"{ours!r} is aliased but is not a level-0 code"


@needs_data
def test_every_gadm_alias_points_at_the_right_country():
    """The alias must name the same place we do.

    "SPI": "XSP" did not. XSP is GADM's Spratly Islands; SPI is Natural Earth's Southern
    Patagonian Ice Field, 17,000 km away. Asking for SPI's subdivisions fetched the wrong
    territory, and only escaped notice because that file has no ADM1 layer to render.
    """
    import re
    import unicodedata

    import pyogrio

    from src.boundaries import GADM_CODE_ALIASES

    def fold(text):
        text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
        return re.sub(r"[^a-z]", "", text.lower())

    store = BoundaryStore(DATA, allow_download=False)
    from src.codes import parse_one

    for ours, gadm in GADM_CODE_ALIASES.items():
        path = DATA / f"gadm41_{gadm}.gpkg"
        if not path.exists():
            continue
        layer = str(pyogrio.list_layers(path)[:, 0][0])
        table = pyogrio.read_dataframe(path, layer=layer, read_geometry=False)
        column = next(c for c in ("COUNTRY", "NAME_0", "GID_0") if c in table.columns)
        theirs = fold(table[column].iloc[0])
        mine = fold(store.record(parse_one(ours)).name_en)
        assert theirs and mine
        assert theirs in mine or mine in theirs or _shares_a_word(theirs, mine), (
            f"{ours} is aliased to GADM {gadm}, but we call it {mine!r} "
            f"and GADM calls it {theirs!r}"
        )


def _shares_a_word(a, b):
    """Folded names lose spaces, so fall back to a generous containment check."""
    return any(part and part in b for part in (a[:6], a[-6:]))
