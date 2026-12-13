"""OpenStreetMap's ODbL on the deck (ruled 2026-11-15): the unfolded credit under the map, field 51, and the
capital points published beside the deck under the ODbL."""

from src import boundaries, capitalcoord, citations
from src.codes import parse_one
from wif_deck.region import MAP_CREDIT, build_model
from src.notes import NoteData
from src.notedata import GENERATED_FIELDS
from src import datasets


def test_the_credit_is_generated_and_given_only_where_source_carries_an_overture_line():
    assert "mapCredit" in GENERATED_FIELDS
    assert citations.map_credit("<b>Map</b><br>" + boundaries.OVERTURE_ATTRIBUTION) == citations.MAP_CREDIT
    assert citations.map_credit("<b>Values</b><br>" + boundaries.OVERTURE_LAND_ATTRIBUTION) == citations.MAP_CREDIT
    assert citations.map_credit("<b>Map</b><br>" + boundaries.NE_ATTRIBUTION) == ""
    assert "openstreetmap.org/copyright" in citations.MAP_CREDIT and "ODbL" in citations.MAP_CREDIT


def test_every_template_showing_the_map_shows_the_credit_unfolded_beside_it():
    for t in build_model().templates:
        for side in ("qfmt", "afmt"):
            text = t[side]
            if "{{map}}" in text or "{{questionMap}}" in text:
                assert MAP_CREDIT in text, (t["name"], side)
    # Never inside the dot's box, whose dots are placed in percentages of the picture.
    assert '{{capitalDot}}</div>' + MAP_CREDIT in "".join(t["afmt"] for t in build_model().templates)


def _note(code, capital, coord):
    return NoteData(parse_one(code), "g", {"capitalEng": capital, "capitalCoord": coord}, [])


def test_the_points_join_the_table_on_their_coordinates_never_the_name():
    table = {
        ("SWE.1_1", "Alpha"): {"code": "SWE.1_1", "city": "Alpha", "lat": "1.5", "lon": "2.25", "source": "overture",
                            "cite": "overture:abc", "outcome": "point"},
        ("SWE.1_1", "Beta"): {"code": "SWE.1_1", "city": "Beta", "lat": "3.000000", "lon": "4.000000",
                           "source": "geonames", "cite": "geonames:7", "outcome": "question"},
    }
    notes = [_note("FIN", "-", "-"),
             _note("SWE.1_1", "Alpha (city) / Beta", "1.500000, 2.250000 / 3.000000, 4.000000")]
    assert capitalcoord.odbl_rows(notes, table) == [
        ("SWE.1_1", "Alpha", "1.500000", "2.250000", "overture", "overture:abc"),
        # A question's point is no decided point: the cell's own value, credited to the cell.
        ("SWE.1_1", "Beta", "3.000000", "4.000000", capitalcoord.HAND_SOURCE, "-"),
    ]


def test_the_table_is_written_with_its_licence_and_byte_stable(tmp_path):
    notes = [_note("SWE.1_1", "Alpha", "1.500000, 2.250000")]
    path = capitalcoord.write_odbl(notes, {}, tmp_path)
    first = path.read_bytes()
    capitalcoord.write_odbl(notes, {}, tmp_path)
    assert path.read_bytes() == first
    assert first.decode().splitlines()[0] == "\t".join(capitalcoord.ODBL_COLUMNS)
    readme = (tmp_path / capitalcoord.ODBL_README).read_text(encoding="utf-8")
    assert "Open Database License" in readme and "openstreetmap.org/copyright" in readme


def test_the_licence_note_names_every_source_the_table_uses():
    # The inspection of 2026-11-22: `official` (MNP.2_1) and `wikidata` (UM-71) were in the table, not in the note.
    import csv
    from src.capitalcoord import HAND_SOURCE, ODBL_TEXT
    rows = csv.DictReader(open(datasets.tables("capital_points.tsv"), encoding="utf-8-sig"), delimiter="\t")
    used = {r["source"] for r in rows if r["outcome"] == "point"}
    assert {s for s in used if f'"{s}"' not in ODBL_TEXT} == set()
    assert f'"{HAND_SOURCE}"' in ODBL_TEXT
