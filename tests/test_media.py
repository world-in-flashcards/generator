import json

import pytest

from src.codes import Level, RegionCode, parse_one
from src.media import (
    ROLE_SLOTS,
    MediaCache,
    MediaCollision,
    basename_for,
    is_unmasked,
    parse_basename,
    sanitize,
    svg_twin,
    asset_basename,
    parse_asset_basename,
)


def test_basenames_come_from_codes_not_names():
    assert basename_for(parse_one("FIN")) == "FIN-m.png"
    assert basename_for(parse_one("FIN.1_1")) == "FIN.1_1-m.png"
    assert basename_for(parse_one("FIN"), role="flag") == "FIN-f1.png"
    assert basename_for(parse_one("FIN"), role="flag", ordinal=3) == "FIN-f3.png"
    assert basename_for(parse_one("FIN"), role="emblem") == "FIN-e1.png"
    assert basename_for(parse_one("FIN"), role="emblem", ordinal=2) == "FIN-e2.png"


def test_every_role_carries_a_suffix_so_a_name_parses_without_a_lookup():
    # A stem may contain hyphens - ISO 3166-2 codes are full of them - so the role has to
    # be recoverable from the tail alone. This is the one place the scheme deliberately
    # departs from the deck it borrows the grammar from, which writes flag1 with no
    # suffix at all.
    assert parse_basename("US-WA-f2.png") == ("US-WA", "flag", 2)
    assert parse_basename("US-WA-m.png") == ("US-WA", "map", 1)
    assert parse_basename("FIN.1_1-e2.png") == ("FIN.1_1", "emblem", 2)
    for bad in ("US-WA.png", "US-WA-f2.svg", "US-WA-f9.png", "US-WA-x1.png"):
        with pytest.raises(ValueError):
            parse_basename(bad)


def test_an_unusable_character_raises_instead_of_being_substituted():
    # Rewriting it would map two distinct codes onto one basename - the silent overwrite
    # the flat directory exists to prevent, produced by the guard against it.
    with pytest.raises(ValueError):
        sanitize("FIN 1")
    with pytest.raises(ValueError):
        basename_for(RegionCode(value="FIN/1", level=Level.ADM1, country="FIN"))
    # Natural Earth's marker for a code it invented. Those rows are dropped upstream
    # because an invented code is not identity; one reaching here is a bypassed filter.
    with pytest.raises(ValueError):
        sanitize("AZ-X01~")
    assert sanitize("US-WA") == "US-WA"


def test_ordinal_outside_the_role_is_rejected():
    with pytest.raises(ValueError):
        basename_for("FIN", "emblem", 3)
    with pytest.raises(ValueError):
        basename_for("FIN", "map", 2)
    with pytest.raises(ValueError):
        basename_for("FIN", "banner", 1)


def test_asset_names_round_trip_and_keep_the_original_format():
    assert asset_basename("SWE", "flag", 1, "svg") == "SWE-f1.svg"
    assert asset_basename("SWE", "flag", 1, ".SVG") == "SWE-f1.svg"  # normalised
    assert asset_basename("DEU.2_1", "emblem", 2, "png") == "DEU.2_1-e2.png"
    for code, role, ordinal, ext in (("SWE", "flag", 1, "svg"),
                                     ("US-WA", "flag", 5, "png"),
                                     ("DEU.2_1", "emblem", 2, "jpg")):
        name = asset_basename(code, role, ordinal, ext)
        assert parse_asset_basename(name) == (code, role, ordinal, ext)


def test_asset_names_are_validated_for_a_person_typing_them():
    # These are placed by hand, so a wrong name has to be reported, not ignored - and
    # reported against the name that was actually typed.
    for bad in ("SWE.svg", "SWE-x1.svg", "SWE-f9.svg", "SWE-f1.bmp", "SWE-f1"):
        with pytest.raises(ValueError) as excinfo:
            parse_asset_basename(bad)
        assert repr(bad) in str(excinfo.value) or "extension" in str(excinfo.value)
    # a map is rendered from boundary data; it is never a placed asset
    with pytest.raises(ValueError):
        asset_basename("SWE", "map", 1, "png")
    with pytest.raises(ValueError):
        parse_asset_basename("SWE-m.svg")


def test_claiming_the_same_code_twice_is_fine(tmp_path):
    cache = MediaCache(tmp_path, "fp1")
    assert cache.claim(parse_one("FIN")) == cache.claim(parse_one("FIN"))


def test_cache_hit_requires_matching_fingerprint(tmp_path):
    code = parse_one("FIN")
    cache = MediaCache(tmp_path, "fp1")
    name = cache.claim(code)
    cache.path(name).parent.mkdir(parents=True, exist_ok=True)
    cache.path(name).write_bytes(b"x")
    cache.record(name, code, {"width": 512, "height": 768})
    cache.flush()

    assert MediaCache(tmp_path, "fp1").is_fresh(name, code) is True
    # A changed render constant invalidates every cached file.
    assert MediaCache(tmp_path, "fp2").is_fresh(name, code) is False


def test_recorded_stats_survive_a_cache_hit(tmp_path):
    # The manifest reports these on every run, so a warm run has to reproduce exactly
    # what the cold run measured.
    code = parse_one("FRA")
    stats = {"width": 804, "height": 768, "area_share": 0.8604, "parts_total": 21, "parts_framed": 10}
    cache = MediaCache(tmp_path, "fp1")
    name = cache.claim(code)
    cache.path(name).parent.mkdir(parents=True, exist_ok=True)
    cache.path(name).write_bytes(b"x")
    cache.record(name, code, stats)
    cache.flush()

    warm = MediaCache(tmp_path, "fp1")
    assert warm.is_fresh(name, code) is True
    assert warm.stats(name) == stats


def test_an_entry_without_stats_is_stale(tmp_path):
    # Older caches predate the stats; re-render rather than emit a manifest with a hole.
    code = parse_one("FIN")
    cache = MediaCache(tmp_path, "fp1")
    name = cache.claim(code)
    cache.path(name).parent.mkdir(parents=True, exist_ok=True)
    cache.path(name).write_bytes(b"x")
    cache._index[name] = {"code": code.value, "fingerprint": "fp1", "width": "512"}
    assert cache.is_fresh(name, code) is False


def test_missing_file_is_not_fresh_even_when_indexed(tmp_path):
    code = parse_one("FIN")
    cache = MediaCache(tmp_path, "fp1")
    name = cache.claim(code)
    cache.record(name, code, {"width": 512, "height": 768})
    cache.flush()
    assert MediaCache(tmp_path, "fp1").is_fresh(name, code) is False


def test_an_asset_and_a_map_can_hold_different_cache_keys(tmp_path):
    """A flag depends on its source bytes and two constants; a map on 74 render
    constants and the algorithm version. Sharing one key would discard every flag in the
    deck whenever a lake threshold moved - work with nothing to do with lakes."""
    code = parse_one("SWE")
    cache = MediaCache(tmp_path, "map-fp")
    for name, fp in (("SWE-m.png", None), ("SWE-f1.png", "asset-fp")):
        cache.path(name).parent.mkdir(parents=True, exist_ok=True)
        cache.path(name).write_bytes(b"x")
        cache.record(name, code, {"width": 1, "height": 1}, fingerprint=fp)
    cache.flush()

    # A new run with a different *map* fingerprint: the map is stale, the flag is not.
    warm = MediaCache(tmp_path, "map-fp-CHANGED")
    assert warm.is_fresh("SWE-m.png", code) is False
    assert warm.is_fresh("SWE-f1.png", code, "asset-fp") is True
    # ...and a changed asset fingerprint invalidates the flag without touching the map.
    assert warm.is_fresh("SWE-f1.png", code, "asset-fp-CHANGED") is False


def test_a_changed_boundary_makes_a_cached_map_stale(tmp_path):
    from shapely.geometry import box

    from src.codes import parse_one
    from src.media import MediaCache, geometry_key

    code = parse_one("FRA", {})
    cache = MediaCache(tmp_path, "render-v1")
    name = cache.claim(code)
    cache.path(name).write_bytes(b"png")
    before = geometry_key(box(0, 0, 10, 10), box(20, 0, 21, 1))      # France with Clipperton
    after = geometry_key(box(0, 0, 10, 10))                          # Clipperton refiled
    cache.record(name, code, {"w": 1}, geometry=before)
    assert cache.is_fresh(name, code, geometry=before)
    assert not cache.is_fresh(name, code, geometry=after)


def test_the_geometry_key_ignores_vertex_order(tmp_path):
    from shapely.geometry import Polygon

    from src.codes import parse_one
    from src.media import MediaCache, geometry_key

    square = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    same = Polygon([(1, 1), (0, 1), (0, 0), (1, 0)])
    assert geometry_key(square) == geometry_key(same)
    code = parse_one("FRA", {})
    cache = MediaCache(tmp_path, "render-v1")
    name = cache.claim(code)
    cache.path(name).write_bytes(b"png")
    cache.record(name, code, {"w": 1}, geometry=geometry_key(square))
    assert cache.is_fresh(name, code, geometry=geometry_key(same))
    assert not cache.is_fresh(name, code, geometry=geometry_key(Polygon([(0, 0), (2, 0), (2, 2)])))


def test_an_entry_from_before_the_key_is_stale_rather_than_adopted(tmp_path):
    """An entry with no `geometry` is stale, never adopted.

    Adopting a missing `geometry` in `is_fresh`, and `flush` then writing the adopted value into
    `index.json`, would launder an unverified entry into one that looks verified - and let a
    drift in the boundaries go unnoticed, as it once did for three days. An entry that cannot
    answer for a key it is asked about re-renders once and answers afterwards.
    """
    from shapely.geometry import Polygon

    from src.codes import parse_one
    from src.media import MediaCache, geometry_key

    square = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    code = parse_one("FRA", {})
    cache = MediaCache(tmp_path, "render-v1")
    name = cache.claim(code)
    cache.path(name).write_bytes(b"png")
    cache.record(name, code, {"w": 1})                                   # from before the key
    assert not cache.is_fresh(name, code, geometry=geometry_key(square))
    # ...and nothing was written back, so flushing cannot launder it either.
    cache.flush()
    assert "geometry" not in json.loads((tmp_path / "index.json").read_text())[name]


def test_an_entry_with_no_data_key_is_stale_and_a_changed_stamp_invalidates(tmp_path):
    """The map's second key: what the *rest* of the map draws.

    A region's own geometry can sit still while the world layer, the waters, the lakes and
    its own country's first level all move - seven stale maps were once found whose stats and
    `geometry` were identical to the cache's.
    """
    from src.codes import parse_one
    from src.media import MediaCache

    code = parse_one("FRA", {})
    cache = MediaCache(tmp_path, "render-v1")
    name = cache.claim(code)
    cache.path(name).write_bytes(b"png")
    cache.record(name, code, {"w": 1}, geometry="geo-1")     # an entry from before the stamp
    assert not cache.is_fresh(name, code, geometry="geo-1", data="stamp-1")

    cache.record(name, code, {"w": 1}, geometry="geo-1", data="stamp-1")
    assert cache.is_fresh(name, code, geometry="geo-1", data="stamp-1")
    assert not cache.is_fresh(name, code, geometry="geo-1", data="stamp-2")


def test_a_call_with_no_data_key_is_unaffected_by_one(tmp_path):
    """The asset path asks about neither key, so the map's stamp can never reach a flag.

    A flag depends on its source bytes and the two `AssetSpec` constants, not on
    74 render constants and not on a boundary file. `assets.prepare_cached` passes an explicit
    fingerprint and nothing else, which makes that true by construction rather than by care -
    this is the guard on the construction.
    """
    from src.codes import parse_one
    from src.media import MediaCache

    code = parse_one("SWE", {})
    cache = MediaCache(tmp_path, "map-fp")
    name = "SWE-f1.png"
    cache.path(name).write_bytes(b"png")
    cache.record(name, code, {"w": 1}, fingerprint="asset-fp")
    assert cache.is_fresh(name, code, "asset-fp")
    # A map entry that does carry a stamp is still answered on its own terms.
    map_name = cache.claim(code)
    cache.path(map_name).write_bytes(b"png")
    cache.record(map_name, code, {"w": 1}, data="stamp-1")
    assert cache.is_fresh(map_name, code, data="stamp-1")
    assert cache.is_fresh(map_name, code)          # asked about nothing, answers about nothing


# --- the unmasked twin --------------------------------------------------------------


def test_the_unmasked_twin_is_named_by_one_trailing_letter():
    # The answer side shows the flag as it really is; the question side must not spell its
    # own answer. Two files, so two names - and the twin's is the slot's name plus `u`.
    assert basename_for(parse_one("FIN"), "flag", 1, full=True) == "FIN-f1u.png"
    assert basename_for("US-WA", "flag", 2, full=True) == "US-WA-f2u.png"
    assert basename_for("DEU.2_1", "emblem", 1, full=True) == "DEU.2_1-e1u.png"
    # A map is never masked, so asking for one is a bug rather than a no-op.
    with pytest.raises(ValueError):
        basename_for("FIN", "map", 1, full=True)


def test_a_twin_names_the_slot_it_sits_beside_and_says_it_is_one():
    assert parse_basename("US-WA-f2u.png") == ("US-WA", "flag", 2)
    assert is_unmasked("US-WA-f2u.png") is True
    assert is_unmasked("US-WA-f2.png") is False
    assert is_unmasked("US-WA-m.png") is False
    for bad in ("US-WA-fu.png", "US-WA-f2uu.png", "US-WA-mu.png", "US-WA-f9u.png",
                "US-WA-u.png", "US-WA-f2U.png"):
        with pytest.raises(ValueError):
            parse_basename(bad)


def test_a_maps_svg_sits_beside_its_png_and_parses_as_the_map():
    # Ruled 2026-11-06 by Jens Nordmark (@nordmarj): `FIN-m.svg` beside `FIN-m.png`, from the same figure.
    assert svg_twin("FIN-m.png") == "FIN-m.svg"
    assert svg_twin("FIN.1_1-m.png") == "FIN.1_1-m.svg"
    assert parse_basename("US-WA-m.svg") == ("US-WA", "map", 1)
    assert is_unmasked("US-WA-m.svg") is False
    # A flag or emblem has none, nor is an SVG a deck picture's name; and asking twice is a bug.
    for bad in ("FIN-f1.png", "FIN-e1u.png", "FIN-m.svg"):
        with pytest.raises(ValueError):
            svg_twin(bad)
    for bad in ("FIN-f1.svg", "FIN-f1u.svg", "FIN-mu.svg"):
        with pytest.raises(ValueError):
            parse_basename(bad)


def test_naming_round_trips_for_every_role_and_both_variants():
    # The round trip is what stands between this and a silent overwrite: `genanki` embeds
    # media by basename only, so a variant that parsed as an existing slot - or differed
    # from it only by case - would replace its neighbour inside the package with no error.
    seen = {}
    for code in ("FIN", "FIN.1_1", "FIN.1.2_1", "US-WA", "MT-49", "FI-18"):
        for role, slots in ROLE_SLOTS.items():
            for ordinal in range(1, slots + 1):
                for full in (False, True) if role != "map" else (False,):
                    name = basename_for(code, role, ordinal, full)
                    assert parse_basename(name) == (code, role, ordinal)
                    assert is_unmasked(name) is full
                    # Globally unique, and unique case-insensitively: NTFS and APFS fold
                    # case, so `FIN-F1.png` would land on `FIN-f1.png`.
                    key = name.lower()
                    assert key not in seen, f"{name} collides with {seen.get(key)}"
                    seen[key] = name


def test_a_twin_cannot_be_hand_placed_as_a_source_asset():
    # The variant letter is a *deck* basename only. `find` looks for `SWE-f1.svg`, so a
    # hand-placed `SWE-f1u.svg` would be read by nothing; it has to be refused, loudly.
    for bad in ("SWE-f1u.svg", "DEU.2_1-e1u.png"):
        with pytest.raises(ValueError) as excinfo:
            parse_asset_basename(bad)
        assert repr(bad) in str(excinfo.value)
    assert asset_basename("SWE", "flag", 1, "svg") == "SWE-f1.svg"   # the ordinary name is fine


# --- the sweep: what a run establishes is unreferenced ------------------------------


def _stocked(tmp_path):
    """A cache holding two countries' renders, one of them with an orphaned twin."""
    cache = MediaCache(tmp_path, "fingerprint")
    for name in ("FIN-f1.png", "FIN-f1u.png", "FIN-m.png",
                 "SWE-f1.png", "SWE-e1.png", "SWE-m.png"):
        (tmp_path / name).write_bytes(b"render")
        cache.record(name, parse_one(name.rsplit("-", 1)[0]), {"width": 1})
    return cache


def test_an_orphaned_unmasked_twin_is_swept(tmp_path):
    # A mask turned off: the asset stops having a twin, `prepare_cached` stops naming it,
    # and last run's `-f1u.png` would otherwise sit in the cache for ever.
    cache = _stocked(tmp_path)
    gone = cache.unreferenced({"FIN"}, {"FIN-f1.png"})
    assert gone == ["FIN-f1u.png"]
    assert cache.forget(gone) == ["FIN-f1u.png"]
    assert not (tmp_path / "FIN-f1u.png").exists()
    assert (tmp_path / "FIN-f1.png").exists()


def test_a_partial_run_never_sweeps_another_country_s_files(tmp_path):
    # The trap. `--prepare-assets` takes a subset of countries and routinely runs that way,
    # so a sweep of "everything this run did not touch" would empty the cache on every
    # partial run. Only the visited stems are in reach.
    cache = _stocked(tmp_path)
    assert cache.unreferenced({"FIN"}, {"FIN-f1.png", "FIN-f1u.png"}) == []
    cache = _stocked(tmp_path)
    assert cache.forget(cache.unreferenced({"SWE"}, {"SWE-f1.png", "SWE-e1.png"})) == []
    assert (tmp_path / "FIN-f1u.png").exists()


def test_a_map_is_never_swept_by_an_asset_run(tmp_path):
    # `--prepare-assets` renders no maps, so it knows nothing about them and has no business
    # deleting one - not even for a region it did visit.
    cache = _stocked(tmp_path)
    assert "FIN-m.png" not in cache.unreferenced({"FIN", "SWE"}, {"FIN-f1.png", "SWE-f1.png"})
    assert set(cache.unreferenced({"FIN", "SWE"}, {"FIN-f1.png", "SWE-f1.png"})) == {
        "FIN-f1u.png", "SWE-e1.png"}


def test_a_render_whose_slot_moved_is_swept_with_its_twin(tmp_path):
    # Bahrain's four logos became emblems on 2026-09-17: `BHR.1_1-f1.png` names a flag the
    # region no longer has. A lone `-e2` promoted to `-e1` leaves the same kind of orphan.
    cache = MediaCache(tmp_path, "fingerprint")
    for name in ("BHR.1_1-f1.png", "BHR.1_1-f1u.png", "BHR.1_1-e1.png"):
        (tmp_path / name).write_bytes(b"render")
        cache.record(name, parse_one("BHR.1_1"), {"width": 1})
    assert cache.forget(cache.unreferenced({"BHR.1_1"}, {"BHR.1_1-e1.png"})) == [
        "BHR.1_1-f1.png", "BHR.1_1-f1u.png"]
    assert (tmp_path / "BHR.1_1-e1.png").exists()


def test_an_index_entry_with_no_file_is_swept_too(tmp_path):
    # Still a row naming a render that does not exist, and `reports/assets.json` and the
    # contact sheets are read by a person.
    cache = MediaCache(tmp_path, "fingerprint")
    cache.record("FIN-f1.png", parse_one("FIN"), {"width": 1})
    assert cache.unreferenced({"FIN"}, set()) == ["FIN-f1.png"]
    assert cache.forget(["FIN-f1.png"]) == ["FIN-f1.png"]
    cache.flush()
    assert "FIN-f1.png" not in (tmp_path / "index.json").read_text(encoding="utf-8")


def test_a_file_that_is_not_ours_is_left_where_it_is(tmp_path):
    cache = MediaCache(tmp_path, "fingerprint")
    (tmp_path / "notes.png").write_bytes(b"something else")
    assert cache.unreferenced({"FIN"}, set()) == []
    assert (tmp_path / "notes.png").exists()


# --- the collision guard: a basename collision stops the build -----------------
#
# The flat directory exists so that two regions cannot quietly land on one file. Two
# things have to hold for that, and they are different claims: the *naming* has to be
# injective, and the *guard* has to fire if it ever stops being.


def test_two_codes_cannot_share_a_basename():
    """The naming is injective, which is what actually prevents the collision.

    Over every shape a code can take - ISO3, GADM GID_1, ISO 3166-2 - and every role and
    slot. Case-insensitively too, because NTFS and APFS fold case and a pair differing
    only in case would be one file on disk while being two keys in any dict that guards
    it.
    """
    values = ["FIN", "FI", "FIN.1_1", "FIN.11_1", "FI-18", "US-WA", "US-W", "USW",
              "MT-49", "RUS.12_1", "RUS.1_1", "GTM.2_1", "GTM.22_1", "SC-01", "SC-1"]
    seen: dict[str, tuple[str, str, int, bool]] = {}
    for value in values:
        for role, slots in sorted(ROLE_SLOTS.items()):
            for ordinal in range(1, slots + 1):
                for full in (False, True):
                    if role == "map" and full:
                        continue
                    name = basename_for(value, role=role, ordinal=ordinal, full=full)
                    key = name.lower()
                    assert key not in seen, f"{name} is also {seen.get(key)}"
                    seen[key] = (value, role, ordinal, full)


def test_a_basename_claimed_by_two_codes_raises(tmp_path, monkeypatch):
    """And if the naming ever stopped being injective, the run stops.

    Forced here, because nothing in the real vocabulary can produce it: the guard is a
    second line of defence and this is the only way to exercise it. A future naming
    scheme that folded two codes together would fail this test rather than overwrite one
    region's map with another's inside the package.
    """
    import src.media as media_mod

    monkeypatch.setattr(media_mod, "basename_for", lambda code, role="map", ordinal=1,
                        full=False: "SHARED-m.png")
    cache = MediaCache(tmp_path, "fingerprint")
    assert cache.claim(parse_one("FIN")) == "SHARED-m.png"
    with pytest.raises(MediaCollision) as excinfo:
        cache.claim(parse_one("NOR"))
    assert "FIN" in str(excinfo.value) and "NOR" in str(excinfo.value)


def test_a_second_region_claiming_a_cached_file_raises_rather_than_overwriting(tmp_path):
    """The across-runs half of the same guard, on the path assets actually take.

    Flags and emblems never call :meth:`claim` - :func:`src.assets.prepare_cached` goes
    straight to :meth:`is_fresh` - so this is where a collision would be caught for them,
    and it has to raise before the second file is written.
    """
    cache = MediaCache(tmp_path, "fingerprint")
    cache.record("FIN-f1.png", parse_one("FIN"), {"width": 1}, "asset-fingerprint")
    cache.path("FIN-f1.png").write_bytes(b"first")
    with pytest.raises(MediaCollision):
        cache.is_fresh("FIN-f1.png", parse_one("NOR"), "asset-fingerprint")
    assert cache.path("FIN-f1.png").read_bytes() == b"first"
    # And on the next run, which knows whose file it is only from the index the first run flushed.
    cache.flush()
    with pytest.raises(MediaCollision):
        MediaCache(tmp_path, "fingerprint").is_fresh("FIN-f1.png", parse_one("NOR"), "asset-fingerprint")


def test_an_overlay_and_a_webp_picture_are_named_and_parsed():
    from src import media

    assert basename_for("US-WA", "flag", 2, overlay=True) == "US-WA-f2o.png"
    assert basename_for("US-WA", "emblem", 1, full=True, ext="webp") == "US-WA-e1u.webp"
    assert parse_basename("US-WA-f2o.webp") == ("US-WA", "flag", 2)
    assert media.is_overlay("US-WA-f2o.png") and not media.is_unmasked("US-WA-f2o.png")
    assert media.is_unmasked("US-WA-f2u.webp") and not media.is_overlay("US-WA-f2u.webp")
    assert parse_basename("NG-LA-o.svg") == ("NG-LA", media.MAP_OVERLAY_ROLE, 1)   # the map overlay unchanged
    for bad in (dict(full=True, overlay=True), dict(ext="jpg")):
        with pytest.raises(ValueError):
            basename_for("US-WA", "flag", 1, **bad)
    with pytest.raises(ValueError):
        basename_for("US-WA", "map", 1, overlay=True)
    with pytest.raises(ValueError):
        parse_asset_basename("SWE-f1o.svg")      # rendered, never placed


def test_a_currency_notes_recordings_are_named_after_its_entity_key():
    """Ruled 2026-12-22 by Jens Nordmark (@nordmarj): the stem of a Currency note's file is its entity key, never its
    ISO 4217 code (SLE is both a currency's code and a country's)."""
    from src.media import currency_audio_basename

    assert currency_audio_basename("C000123") == "C000123-cu1.mp3"
    assert currency_audio_basename("C000123", "subunitAudio", 3) == "C000123-su3.mp3"
    assert parse_basename("C000123-cu1.mp3") == ("C000123", "currencyAudio", 1)
    assert parse_basename("C000123-su2.mp3") == ("C000123", "subunitAudio", 2)
    assert parse_basename("SEK-cu1.mp3")[:2] == ("SEK", "currencyAudio")     # the Region note's own stays as it was
    for bad in ("SEK-su1.mp3", "C000123-su4.mp3", "C000123-su1.png"):
        with pytest.raises(ValueError):
            parse_basename(bad)
    for args in (("SEK",), ("C000123", "subunitAudio", 4), ("C000123", "currencyAudio", 2), ("C000123", "flag")):
        with pytest.raises(ValueError):
            currency_audio_basename(*args)
