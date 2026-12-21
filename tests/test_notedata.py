import io

import pytest

from src import notedata
from src.notedata import EDITABLE_FIELDS, GENERATED_FIELDS, NoteDataError


def write(tmp_path, text, name="regions.tsv", bom=True):
    path = tmp_path / name
    with io.open(path, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as fh:
        fh.write(text)
    return path


HEADER = "code\t#name\tplaceEng\tcapitalEng\tplaceIPA\n"


def test_absent_file_is_not_an_error(tmp_path):
    assert notedata.load(None).rows == {}
    assert notedata.load(tmp_path / "nothing.tsv").rows == {}


def test_a_row_is_read_and_keyed_by_canonical_code(tmp_path):
    p = write(tmp_path, HEADER + "fin\tFinland\tFinland\tHelsinki\tˈhelsiŋki\n")
    data = notedata.load(p, {"FI": "FIN"})
    assert list(data.rows) == ["FIN"]  # normalised, not the "fin" that was typed
    assert data.for_code("FIN")["capitalEng"] == "Helsinki"
    assert data.for_code("FIN")["placeIPA"] == "ˈhelsiŋki"


def test_the_reference_column_is_ignored(tmp_path):
    p = write(tmp_path, HEADER + "FIN\tanything at all\t\tHelsinki\t\n")
    entry = notedata.load(p).for_code("FIN")
    assert entry == {"capitalEng": "Helsinki"}


def test_a_row_with_no_values_is_absent_not_empty(tmp_path):
    # Sparseness is the point: len() has to count what was actually curated, so a seed
    # file of 3,671 blank rows loads as nothing at all.
    p = write(tmp_path, HEADER + "FIN\tFinland\t\t\t\n" + "NOR\tNorway\t\tOslo\t\n")
    data = notedata.load(p)
    assert len(data) == 1 and "NOR" in data.rows


def test_reads_a_file_without_a_bom(tmp_path):
    p = write(tmp_path, HEADER + "FIN\tFinland\t\tHelsinki\t\n", bom=False)
    assert notedata.load(p).for_code("FIN")["capitalEng"] == "Helsinki"


def test_every_problem_is_reported_at_once(tmp_path):
    p = write(
        tmp_path,
        HEADER + "not a code\tx\t\t\t\n" + "FIN\tFinland\t\tHelsinki\t\n" + "FIN\tagain\t\tTurku\t\n",
    )
    with pytest.raises(NoteDataError) as excinfo:
        notedata.load(p)
    reasons = " ".join(str(x) for x in excinfo.value.problems)
    assert len(excinfo.value.problems) == 2
    assert "not a code" in reasons and "already given" in reasons


def test_a_malformed_other_languages_cell_is_refused_with_the_rest(tmp_path):
    # The otherLanguages shape (ruled 2026-09-26) is the loader's, so the build never reads a bad cell.
    p = write(tmp_path, "code\tlanguage\totherLanguages\n"
                        "FIN\tFinnish / Swedish\tSwedish / Northern Sámi\n"
                        "SWE\tSwedish\tFinnish/Meänkieli\n"
                        "NOR\tNorwegian\tNorthern Sámi / Kven\n")
    with pytest.raises(NoteDataError) as excinfo:
        notedata.load(p)
    reasons = [str(x) for x in excinfo.value.problems]
    assert len(reasons) == 2
    assert any("FIN" in r and "already the `language` field's" in r for r in reasons)
    assert any("SWE" in r and "separated by exactly" in r for r in reasons)


def test_a_generated_column_is_refused_by_name(tmp_path):
    p = write(tmp_path, "code\tmap\n" + "FIN\t<img src=\"elsewhere.png\">\n")
    with pytest.raises(NoteDataError) as excinfo:
        notedata.load(p)
    assert "computed by the tool" in str(excinfo.value.problems[0])


def test_an_unknown_column_is_refused(tmp_path):
    p = write(tmp_path, "code\tplaceEnglish\n" + "FIN\tFinland\n")
    with pytest.raises(NoteDataError) as excinfo:
        notedata.load(p)
    assert "not a note field" in str(excinfo.value.problems[0])


def test_a_missing_code_column_is_fatal(tmp_path):
    p = write(tmp_path, "placeEng\tcapitalEng\n" + "Finland\tHelsinki\n")
    with pytest.raises(NoteDataError):
        notedata.load(p)


def test_editable_and_generated_partition_the_note_type():
    from src.notes import FIELD_NAMES

    assert set(EDITABLE_FIELDS) | GENERATED_FIELDS == set(FIELD_NAMES)
    assert not (set(EDITABLE_FIELDS) & GENERATED_FIELDS)


def test_apply_only_touches_editable_fields():
    fields = {"placeEng": "Eastern Finland", "map": "<img src=\"x.png\">", "source": "s"}
    merged = notedata.apply(fields, {"placeEng": "Ita-Suomi", "map": "hijack", "source": ""})
    assert merged["placeEng"] == "Ita-Suomi"
    assert merged["map"] == "<img src=\"x.png\">"
    assert merged["source"] == "s"
    assert fields["placeEng"] == "Eastern Finland"  # not mutated in place


def test_seed_round_trips_and_carries_no_opinions(tmp_path):
    p = tmp_path / "seed.tsv"
    kept, added = notedata.write_seed(p, [("FIN", "Finland"), ("FIN.1_1", "Eastern Finland")])
    assert (kept, added) == (0, 2)
    text = io.open(p, encoding="utf-8-sig").read()
    assert text.splitlines()[0].split("\t")[:2] == ["code", "#name"]
    # A seed file states nothing, so it must load as empty rather than as 2 blank rows.
    assert len(notedata.load(p)) == 0


# --- the sentinel and the registry ----------------------------------------------------


def test_a_sentinel_reads_as_empty_for_the_note_but_decided_for_the_registry(tmp_path):
    p = write(tmp_path, HEADER + "FIN\tFinland\t\t-\t\n")
    data = notedata.load(p)
    # The note must never see the sentinel itself.
    assert data.for_code("FIN") == {}
    assert "-" not in str(data.rows)
    # But the cell counts as settled, which is the whole point of it existing.
    assert data.decided("FIN", "capitalEng") is True
    assert data.decided("FIN", "placeIPA") is False


def test_a_row_of_nothing_but_sentinels_is_still_an_opinion(tmp_path):
    p = write(tmp_path, HEADER + "FIN\tFinland\t-\t-\t-\n")
    data = notedata.load(p)
    assert len(data) == 1
    assert data.for_code("FIN") == {}
    assert data.blanks["FIN"] == frozenset({"placeEng", "capitalEng", "placeIPA"})


def test_coverage_counts_blank_rows_that_load_drops(tmp_path):
    # load() is sparse on purpose, so the rows it discards are exactly the work not yet
    # done. Coverage has to see them or it would report an empty file as complete.
    p = write(tmp_path, HEADER + "FIN\tFinland\t\t\t\n" + "NOR\tNorway\t\tOslo\t\n")
    assert len(notedata.load(p)) == 1
    rows = {(r.country, r.group): r for r in notedata.coverage(p)}
    assert rows[("FIN", "capital")].cells == 2
    assert rows[("FIN", "capital")].decided == 0
    assert rows[("NOR", "capital")].filled == 1


def test_coverage_groups_subdivisions_under_their_country(tmp_path):
    # Both code schemes name the same country, so both count towards it: counted apart, a
    # country would have two entries in the registry (28 did) without anything complaining.
    p = write(tmp_path, HEADER + "SWE.1_1\tx\t\tA\t\n" + "SWE.2_1\ty\t\tB\t\n" + "SE-AB\tz\t\tC\t\n")
    rows = {(r.country, r.group): r for r in notedata.coverage(p)}
    assert rows[("SWE", "capital")].filled == 3
    assert ("SE", "capital") not in rows


def test_a_declaration_the_data_contradicts_is_reported(tmp_path):
    p = write(tmp_path, HEADER + "FIN\tFinland\t\tHelsinki\t\n")
    status = tmp_path / "status.toml"
    status.write_text('[FIN]\ncapital = "checked"\n', encoding="utf-8")
    rows = notedata.coverage(p, status)
    capital = next(r for r in rows if (r.country, r.group) == ("FIN", "capital"))
    # capitalEng is filled but capitalOri is neither filled nor marked blank.
    assert capital.complete is False
    assert capital.contradicted is True
    assert "undecided" in str(notedata.status_problems(rows)[0])


def test_a_declaration_the_data_supports_is_accepted(tmp_path):
    # Both cells of the group settled: one filled, one deliberately blank.
    p = write(tmp_path, "code\tcapitalEng\tcapitalOri\n" + "FIN\tHelsinki\t-\n")
    status = tmp_path / "status.toml"
    status.write_text('[FIN]\ncapital = "checked"\n', encoding="utf-8")
    rows = notedata.coverage(p, status)
    capital = next(r for r in rows if (r.country, r.group) == ("FIN", "capital"))
    assert capital.complete is True
    assert capital.contradicted is False
    assert capital.filled == 1 and capital.decided == 2
    assert notedata.status_problems(rows) == []


def test_a_column_the_file_omits_can_never_be_decided(tmp_path):
    # Not a bug, but worth pinning: coverage counts a group's cells from FIELD_GROUPS,
    # not from the header, so a file missing a column reports that group as unfinished
    # forever. The seeded file carries every editable column, which is why this holds.
    p = write(tmp_path, "code\tcapitalEng\n" + "FIN\tHelsinki\n")
    capital = next(r for r in notedata.coverage(p) if r.group == "capital")
    assert capital.cells == 2 and capital.decided == 1
    assert capital.complete is False


def test_an_unknown_status_is_reported(tmp_path):
    p = write(tmp_path, HEADER + "FIN\tFinland\t\tHelsinki\t\n")
    status = tmp_path / "status.toml"
    status.write_text('[FIN]\ncapital = "probably fine"\n', encoding="utf-8")
    problems = notedata.status_problems(notedata.coverage(p, status))
    assert "unknown status" in str(problems[0])


def test_seeding_again_never_touches_curated_rows(tmp_path):
    # The import already refuses to overwrite a filled cell, so re-importing is safe.
    # Rewriting the file from scratch here would be the one operation that could destroy
    # hand-typed work, so seeding only adds rows.
    p = tmp_path / "regions.tsv"
    notedata.write_seed(p, [("FIN", "Finland"), ("NOR", "Norway")])
    header, rows = notedata.read_table(p)
    cap = header.index("capitalEng")
    code_at = header.index("code")
    for r in rows:
        if r[code_at] == "FIN":
            while len(r) < len(header):
                r.append("")
            r[cap] = "Helsinki"
    with io.open(p, "w", encoding="utf-8-sig", newline="") as fh:
        import csv as _csv
        wtr = _csv.writer(fh, delimiter="\t", lineterminator="\n")
        wtr.writerow(header)
        wtr.writerows(rows)

    kept, added = notedata.write_seed(p, [("FIN", "Finland"), ("NOR", "Norway"), ("SWE", "Sweden")])
    assert (kept, added) == (2, 1)
    data = notedata.load(p)
    assert data.for_code("FIN")["capitalEng"] == "Helsinki"   # survived
    assert "SWE" not in data.rows                             # added, but says nothing yet


def test_a_code_that_leaves_the_coverage_set_keeps_its_row(tmp_path):
    # Somebody may have curated it. Dropping the row silently is the loss this guards
    # against; a stale row costs one line.
    p = tmp_path / "regions.tsv"
    notedata.write_seed(p, [("FIN", "Finland"), ("AZE", "Azerbaijan")])
    kept, added = notedata.write_seed(p, [("FIN", "Finland")])
    assert (kept, added) == (2, 0)
    codes = {r[0] for r in notedata.read_table(p)[1] if r}
    assert "AZE" in codes


def test_a_new_editable_field_gains_a_column_on_the_next_seed(tmp_path):
    # `status` arrived after the file existed. Appending the column is the only way a new
    # field ever gets one, since re-seeding otherwise copies the old header through.
    p = tmp_path / "regions.tsv"
    notedata.write_seed(p, [("FIN", "Finland")])
    header, rows = notedata.read_table(p)
    # Simulate the file predating a field by dropping its column and one row's cell.
    trimmed = [c for c in header if c != "status"]
    keep = [header.index(c) for c in trimmed]
    with io.open(p, "w", encoding="utf-8-sig", newline="") as fh:
        import csv as _csv
        wtr = _csv.writer(fh, delimiter="\t", lineterminator="\n")
        wtr.writerow(trimmed)
        for r in rows:
            wtr.writerow([r[i] if i < len(r) else "" for i in keep])
    assert "status" not in notedata.read_table(p)[0]

    notedata.write_seed(p, [("FIN", "Finland")])
    assert "status" in notedata.read_table(p)[0]


def test_adding_a_column_never_moves_an_existing_value(tmp_path):
    # Appended, never inserted: a hand-typed cell must not change column. The file predates a field in the
    # middle of the schema (`capitalOri`), with values typed on both sides of where it would sit.
    p = tmp_path / "regions.tsv"
    notedata.write_seed(p, [("FIN", "Finland")])
    header, _ = notedata.read_table(p)
    old_header = [c for c in header if c != "capitalOri"]
    typed = {"code": "FIN", "capitalEng": "Helsinki", "placeIPA": "[\u02c8suomi]",
             "#why": "capitalEng: typed by hand"}
    row = [typed.get(c, "") for c in old_header]
    with io.open(p, "w", encoding="utf-8-sig", newline="") as fh:
        import csv as _csv
        wtr = _csv.writer(fh, delimiter="\t", lineterminator="\n")
        wtr.writerow(old_header)
        wtr.writerow(row)

    notedata.write_seed(p, [("FIN", "Finland"), ("NOR", "Norway")])
    new_header, rows = notedata.read_table(p)
    assert new_header == old_header + ["capitalOri"]                 # appended at the end
    assert rows[0][:len(old_header)] == row                          # every cell where it was
    entry = notedata.load(p).for_code("FIN")
    assert entry["capitalEng"] == "Helsinki" and entry["placeIPA"] == "[\u02c8suomi]"
    assert "capitalOri" not in entry


def test_the_review_column_is_ignored_by_the_loader(tmp_path):
    # A fact-check records doubt there without touching a card.
    p = write(tmp_path, "code\tcapitalEng\t#review\n" + "FIN\tHelsinki\tcheck the native spelling\n")
    entry = notedata.load(p).for_code("FIN")
    assert entry == {"capitalEng": "Helsinki"}
    assert "#review" in notedata.read_table(p)[0]


def test_the_field_groups_cover_every_editable_field():
    # Coverage counts by group, so a field in no group is invisible to the report - it
    # would look finished by never being counted. `status` was added after the groups
    # existed and this is what would have caught it.
    grouped = [f for fields in notedata.FIELD_GROUPS.values() for f in fields]
    assert sorted(grouped) == sorted(EDITABLE_FIELDS)
    assert len(grouped) == len(set(grouped)), "a field appears in two groups"


# --- the committed master file is in the form its writers write ----------------------------------------------------


def _through_the_csv_writer(raw: str) -> str:
    """The table as every fill rewrites it: read with `csv.reader`, written with `csv.writer`."""
    import csv

    rows = list(csv.reader(io.StringIO(raw, newline=""), delimiter="\t"))
    out = io.StringIO(newline="")
    csv.writer(out, delimiter="\t", lineterminator="\n").writerows(rows)
    return out.getvalue()


def test_a_quote_typed_into_the_file_raw_is_misread_or_rewritten():
    # What went wrong on 2026-12-06: three `#why` cells gained a quotation by an edit of the file's text, not through
    # the csv writer. Inside a cell the writer had quoted, the reader drops the raw marks and reads the closing one
    # as text, so the next fill wrote `...pages."""`; in an unquoted cell it reads them, and the next fill quotes it.
    quoted = 'XX\t"said ""so""; the rule "a range" asks. Redo."\n'
    plain = 'XX\tthe rule "a range" asks. Redo.\n'
    assert _through_the_csv_writer(quoted) == 'XX\t"said ""so""; the rule a range"" asks. Redo."""\n'
    assert _through_the_csv_writer(plain) == 'XX\t"the rule ""a range"" asks. Redo."\n'
    written = 'XX\t"said ""so""; the rule ""a range"" asks. Redo."\n'
    assert _through_the_csv_writer(written) == written


def test_the_master_file_round_trips_byte_for_byte(tmp_path):
    """Reading the whole committed `regions.tsv` and writing it back changes no byte: every cell is in the form the
    csv writer gives it. A cell that is not was typed into the file's text; a fill then rewrites it - and where the
    cell was quoted, misreads it first (BQ-BO, BQ-SA and BQ-SE, found 2026-12-08)."""
    from src import datasets

    data = datasets.resolve("assets/notes/regions.tsv").read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")
    data = data.replace(b"\r\n", b"\n")  # a checkout may hold the table with either line ending
    raw = data.decode("utf-8-sig")
    back = _through_the_csv_writer(raw)
    changed = [a.split("\t", 1)[0] for a, b in zip(raw.split("\n"), back.split("\n")) if a != b]
    assert changed == [], f"rows not in the csv writer's form: {changed[:10]}"
    assert back == raw
    # and through the file's own write path: a seed with nothing to add leaves the bytes as they are
    copy = tmp_path / "regions.tsv"
    copy.write_bytes(data)
    kept, added = notedata.write_seed(copy, [])
    assert added == 0 and copy.read_bytes() == data
