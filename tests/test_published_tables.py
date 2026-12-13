"""The published tables state the content, never the development process (the data repo's licence pass: ruled
2026-11-15 and 2026-11-17 by Jens Nordmark (@nordmarj))."""

from src import safewrite


def test_no_published_table_holds_an_issue_reference_or_a_private_pointer():
    """Every .tsv and .toml under `assets/notes/` but `held/`: no `#NN`, `[iNN]`, private issue or repository URL or
    claude.ai link (the patterns `safewrite` refuses a write on)."""
    left = {}
    for path in safewrite.published_tables():
        if path.suffix not in (".tsv", ".toml"):
            continue
        found = safewrite.published_lines(path, path.read_bytes().decode("utf-8"))
        if found:
            left[str(path)] = (len(found), found[0])
    assert left == {}

