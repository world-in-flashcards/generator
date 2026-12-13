"""`status.toml` is edited line by line, so what a person wrote in it survives every write."""

from __future__ import annotations

import tomllib
from pathlib import Path

from src import geosiwk, statusfile
from src.notedata import FIELD_GROUPS
from src import datasets

COMMITTED = datasets.resolve("assets/notes/status.toml")

SAMPLE = """# header comment

[AAA]
names = "imported"
capital = "checked"

# a note about BBB, which a writer must never lose
# written by hand, two lines
[BBB]
names = "checked"
# a comment inside the table
ipa = "n-a"

[DDD]
status = "imported"
"""


def write(tmp_path: Path, text: str = SAMPLE) -> Path:
    path = tmp_path / "status.toml"
    path.write_bytes(text.encode("utf-8"))
    return path


def test_a_comment_above_and_inside_a_table_survives_an_update(tmp_path):
    path = write(tmp_path)
    assert statusfile.update(path, {"BBB": {"capital": "imported", "ipa": "checked"}}, FIELD_GROUPS)
    text = path.read_text(encoding="utf-8")
    assert "# a note about BBB, which a writer must never lose\n# written by hand, two lines\n[BBB]" in text
    assert "# a comment inside the table\n" in text
    assert tomllib.loads(text)["BBB"] == {"names": "checked", "capital": "imported", "ipa": "checked"}
    # Only the changed and added lines differ.
    before, after = SAMPLE.splitlines(), text.splitlines()
    assert [l for l in after if l not in before] == ['capital = "imported"', 'ipa = "checked"']


def test_a_new_key_goes_in_field_group_order_inside_its_table(tmp_path):
    path = write(tmp_path)
    statusfile.update(path, {"BBB": {"capital": "imported"}}, FIELD_GROUPS)
    lines = path.read_text(encoding="utf-8").splitlines()
    body = lines[lines.index("[BBB]") + 1:lines.index("[DDD]")]
    assert body[:2] == ['names = "checked"', 'capital = "imported"']


def test_a_new_table_is_inserted_in_order_ahead_of_the_next_tables_comment(tmp_path):
    path = write(tmp_path)
    statusfile.update(path, {"ABB": {"names": "imported"}, "ZZZ": {"ipa": "n-a"}}, FIELD_GROUPS)
    text = path.read_text(encoding="utf-8")
    assert text.index("[AAA]") < text.index("[ABB]") < text.index("# a note about BBB") < text.index("[BBB]")
    assert text.rstrip().endswith('[ZZZ]\nipa = "n-a"')
    assert tomllib.loads(text)["ABB"] == {"names": "imported"}


def test_an_unchanged_file_stays_byte_identical(tmp_path):
    path = write(tmp_path)
    before = path.read_bytes()
    assert not statusfile.update(path, {"AAA": {"names": "imported"}}, FIELD_GROUPS)
    assert not statusfile.update(path, {}, FIELD_GROUPS)
    assert path.read_bytes() == before


def test_the_committed_file_round_trips_byte_for_byte_through_a_no_op_write(tmp_path):
    path = tmp_path / "status.toml"
    path.write_bytes(COMMITTED.read_bytes())
    data = tomllib.loads(COMMITTED.read_text(encoding="utf-8"))
    # Re-setting every declared value is a no-op.
    assert not statusfile.update(path, {c: dict(g) for c, g in data.items()}, FIELD_GROUPS)
    assert path.read_bytes() == COMMITTED.read_bytes()


def test_the_importers_writer_keeps_comments_and_never_downgrades(tmp_path):
    path = write(tmp_path)
    touched = geosiwk.update_status(path, [("BBB.1_1", "capitalEng"), ("AAA.1_1", "capitalEng"),
                                           ("CCC.1_1", "placeEng")])
    text = path.read_text(encoding="utf-8")
    assert "# a note about BBB, which a writer must never lose" in text
    data = tomllib.loads(text)
    assert data["AAA"]["capital"] == "checked"          # never downgraded
    assert data["BBB"]["capital"] == "imported"
    assert data["CCC"] == {"names": "imported"}
    assert touched == 2


def test_a_missing_file_is_created_with_its_header(tmp_path):
    path = tmp_path / "status.toml"
    statusfile.update(path, {"FIN": {"names": "imported"}}, FIELD_GROUPS)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# How complete each country's note data is")
    assert tomllib.loads(text) == {"FIN": {"names": "imported"}}
