"""`category` as an adjudicated field: typed in the master file, weighed against its sources.

Ruled 2026-09-18 by Jens Nordmark (@nordmarj): the boundary datasets are sources among others,
not the authority. What a unit *is* stops being a dataset's word patched row by row and becomes a
value somebody weighed and wrote down, with the weighing in `#why` - the shape `placeEng` and
`capitalEng` already have. `types.tsv` stays as the fallback for a unit with no cell.

These tests pin the one property the change could break without anything else noticing: **the
card, its `type::` tag and a level-1 `status` must all carry the same term.** `{{category}}` is on
the card while `{{status}}` is not, so a disagreement between them is visible to a learner.
"""

import csv
import io
from pathlib import Path

import pytest
from shapely.geometry import Point

from src import notedata, status, unittypes
from src.boundaries import RegionRecord
from src.codes import parse_one
from src.notes import build_note
from src import datasets


@pytest.fixture(autouse=True)
def fixture_entity(monkeypatch):
    """`KEN.1_1` is a fixture code no card carries since Kenya was keyed on ISO 3166-2; it is given an
    entity row here, as `python -m src.keys --mint` would give a new card one (GUIDs are read from
    assets/notes/entities.tsv since 2026-10-20)."""
    from src import keys
    from src.notes import derive_guid

    table = {**keys.entity_guids(), "KEN.1_1": derive_guid("KEN.1_1")}
    monkeypatch.setattr(keys, "entity_guids", lambda path=None: table)


def write(tmp_path, text):
    path = tmp_path / "regions.tsv"
    with io.open(path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(text)
    return path


def record(code="KEN.1_1", category="region"):
    return RegionRecord(code=parse_one(code), name_en="Baringo", name_native="Baringo",
                        category=category, admin="Kenya", continent="Africa",
                        geometry=Point(36, 0.5), sources=["GADM 4.1"])


# --- the master file ---------------------------------------------------------------------------


def test_a_category_column_is_read_rather_than_refused(tmp_path):
    data = notedata.load(write(tmp_path, "code\tcategory\n" "KEN.1_1\tcounty\n"))
    assert data.for_code("KEN.1_1")["category"] == "county"
    assert "category" in notedata.EDITABLE_FIELDS and "category" in notedata.ATTRIBUTABLE


def test_the_sentinel_counts_as_decided_and_leaves_the_derivation_standing(tmp_path):
    # `-` behaves as it does in `placeEng`, the other field with a derived fallback: the cell is
    # settled for `--coverage`, and no term is invented or blanked on the card.
    data = notedata.load(write(tmp_path, "code\tcategory\n" "KEN.1_1\t-\n"))
    assert data.decided("KEN.1_1", "category")
    assert "category" not in data.for_code("KEN.1_1")
    types = {"region": notedata.TypeTerm("county", "county")}
    assert unittypes.english("region", types,
                             typed=data.for_code("KEN.1_1").get("category", "")) == "county"


def test_the_fields_that_stay_generated_are_still_refused(tmp_path):
    # `admin` keeps its rule: it is corrected through the parent country's own card name.
    with pytest.raises(notedata.NoteDataError) as raised:
        notedata.load(write(tmp_path, "code\tadmin\n" "KEN.1_1\tKenia\n"))
    assert "computed by the tool" in str(raised.value.problems[0])


def test_a_category_cell_counts_in_its_own_coverage_group(tmp_path):
    # A field in no group is invisible to `--coverage` and would look finished by never being
    # counted. A typed `category` cell is counted filled in the `category` group, and in no other.
    path = write(tmp_path, "code\tcategory\n" "KEN.1_1\tcounty\n" "KEN.2_1\t\n")
    rows = {(r.country, r.group): r for r in notedata.coverage(path)}
    category = rows[("KEN", "category")]
    assert (category.cells, category.decided, category.filled) == (2, 1, 1)
    assert all(r.filled == 0 for (country, group), r in rows.items() if group != "category")


# --- one term, whoever asks ----------------------------------------------------------------------


TYPES = {"region": notedata.TypeTerm("region", "region")}


def test_a_typed_category_beats_the_derivation():
    assert unittypes.english("region", TYPES) == "region"
    assert unittypes.english("region", TYPES, typed="special county") == "special county"


def test_an_empty_cell_is_no_opinion_and_the_derivation_stands():
    assert unittypes.english("region", TYPES, typed="") == "region"
    assert unittypes.english("region", TYPES, typed="   ") == "region"


def test_the_card_and_its_type_tag_read_the_typed_category():
    """One path sets the card's category: `notedata.apply`, as for every editable field.

    The caller passes the **derived** term - what the unit would be called with no cell - and the
    cell overlays it here. Were the caller to resolve the cell too, two paths would set one value,
    and while they agreed nothing would notice. The tag is taken after the overlay, so a
    card and its `type::` tag cannot disagree.
    """
    rec = record(category="region")
    derived = unittypes.english(rec.category, TYPES)
    assert derived == "region"
    note = build_note(rec, entered={"category": "special county"}, admin="Kenya", category=derived)
    assert note.fields["category"] == "Special county"   # sentence case on the card only
    assert "WiF::region-type::special-county" in note.tags, note.tags


def test_a_unit_with_no_cell_keeps_the_derived_term():
    rec = record(category="region")
    note = build_note(rec, entered={}, admin="Kenya",
                      category=unittypes.english(rec.category, TYPES))
    assert note.fields["category"] == "Region"
    assert "WiF::region-type::region" in note.tags


def test_a_status_composed_from_the_typed_category_names_that_category():
    term = unittypes.english("region", None, typed="county")
    assert status.composed(term, "Kenya").status == "county of Kenya"


@pytest.mark.parametrize("kept, statuses", [
    (("SD-ABY",), ["area claimed by two", "county of Kenya"]), ((), ["area of Sudan", "county of Kenya"])])
def test_the_recompose_leaves_a_status_kept_as_typed(monkeypatch, tmp_path, capsys, kept, statuses):
    """`--fill-status --rederive` overwrites every level-1 status from its category, but not one `card_rulings.tsv`
    keeps as typed (`status.KEPT`: Abyei's names both claimants); the unit beside it is recomposed either way."""
    from types import SimpleNamespace

    from src import cli

    path = tmp_path / "regions.tsv"
    path.write_text("code\tcategory\tstatus\t#why\n"
                    "SD-ABY\tarea\tarea claimed by two\tstatus: read\n"
                    "KEN.1_1\tcounty\tregion of Kenya\tstatus: read\n", encoding="utf-8")
    names = {"SDN": "Sudan", "KEN": "Kenya"}
    store = SimpleNamespace(
        alpha2_to_alpha3=lambda: {"SD": "SDN", "KE": "KEN"},
        record=lambda code: SimpleNamespace(category="", admin=names[code.country]))
    monkeypatch.setattr(cli.BoundaryStore, "from_config", classmethod(lambda cls, cfg: store))
    monkeypatch.setattr(cli, "country_labeller", lambda _store, _notes: names.get)
    monkeypatch.setattr(status, "KEPT", {code: "both claim it" for code in kept})
    cfg = SimpleNamespace(types_file=datasets.resolve("assets/notes/types.tsv"), notes_file=path)
    assert cli._rederive_status(cfg, apply=True) == 0
    written = list(csv.DictReader(io.open(path, encoding="utf-8-sig"), delimiter="\t"))
    assert [row["status"] for row in written] == statuses
    assert (written[0]["#why"] == "status: read") == bool(kept)
    assert ("kept as typed" in capsys.readouterr().out) == bool(kept)


# --- the committed file ----------------------------------------------------------------------------


def test_a_unit_below_the_united_kingdoms_nations_names_its_nation():
    """Ruled 2026-12-29 by Jens Nordmark (@nordmarj), an exception to the rule that a status names the country: the 48
    are kept as typed (`card_rulings.tsv`, `status-kept`), and each still says its own category. By the rule of 2026-12-31
    the 65 council areas, counties, county boroughs and districts name Scotland, Wales and Northern Ireland alike."""
    nation = {"ceremonial county": "England", "council area": "Scotland", "county": "Wales", "county borough": "Wales",
              "district": "Northern Ireland"}
    kept = {code for code in status.KEPT if code.startswith("GB-")}
    if not kept:
        pytest.skip("the ceremonial counties are not in the tables")
    assert len(kept) == 48 + 65
    path = datasets.resolve("assets/notes/regions.tsv")
    for row in csv.DictReader(io.open(path, encoding="utf-8-sig"), delimiter="\t"):
        if row["code"] in kept:
            assert row["status"] == f"{row['category']} of {nation[row['category']]}", row["code"]


def test_no_committed_level_one_status_contradicts_its_own_category_cell():
    """Where a row types a category, a level-1 status must be composed from it.

    Vacuous while no cell is typed, so the first one cannot land
    without its status following. Level 0 is exempt: a country card has no `admin` to compose
    from, which is why `status` exists at all. Read from the committed file rather than a
    fixture, because what it catches is a data defect and a fixture cannot regress.
    """
    path = datasets.resolve("assets/notes/regions.tsv")
    rows = list(csv.DictReader(io.open(path, encoding="utf-8-sig"), delimiter="\t"))
    bad = []
    for row in rows:
        code = row.get("code", "")
        category = (row.get("category") or "").strip()
        state = (row.get("status") or "").strip()
        if not category or category == notedata.SENTINEL or not state:
            continue
        if "." not in code and "-" not in code:
            continue                                   # level 0
        if code in status.KEPT:
            continue                                   # typed: it names both claimants, or a nation of the United Kingdom
        if not (state.startswith(f"{category} of ") or state.startswith(f"{category} in ")):
            bad.append((code, category, state))
    assert not bad, f"{len(bad)} status cells ignore their row's category: {bad[:5]}"


def test_category_and_status_are_sentence_case_on_the_card_and_lowercase_in_the_data():
    """Ruled 2026-09-26: a label reads `Oblast of Russia` on the card, while the cell keeps
    `oblast of Russia` - the form `types.tsv`, the status composition and the recompose key on."""
    from src import notes

    rec = record(category="oblast")
    entered = {"category": "oblast", "status": "oblast of Russia"}
    note = build_note(rec, entered=dict(entered), admin="Russia", category="oblast")
    assert note.fields["category"] == "Oblast"
    assert note.fields["status"] == "Oblast of Russia"
    assert "WiF::region-type::oblast" in note.tags
    assert entered == {"category": "oblast", "status": "oblast of Russia"}
    assert notes.sentence_case("") == "" and notes.sentence_case("British Overseas Territory") == (
        "British Overseas Territory")
