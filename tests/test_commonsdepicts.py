"""Commons structured data: the `haswbstatement` joins on ids, and the one refusal it adds."""

import csv

from src import commons, commonsdepicts as cd


def test_queries_join_on_ids():
    rel = {"P163": ["Q111"], "P237": ["Q222", "Q333"]}
    assert cd.queries("Q9", rel, "flag") == [
        ("haswbstatement:P180=Q111", "P163", "Q111"),
        ("haswbstatement:P180=Q9 haswbstatement:P180=Q14660", "region+flag", "Q9")]
    arms = cd.queries("Q9", rel, "arms")
    assert [q for q, _, _ in arms] == ["haswbstatement:P180=Q222", "haswbstatement:P180=Q333",
                                      "haswbstatement:P180=Q9 haswbstatement:P180=Q14659"]


def test_a_file_already_offered_is_not_offered_again(tmp_path):
    with open(tmp_path / "infobox_offers.tsv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["code", "role", "file", "state"])
        w.writerow(["KE-11", "arms", "Kakamega arms.svg", "offer"])
        w.writerow(["KE-12", "arms", "Other.svg", "rejected"])
    offered = cd.offered_files(tmp_path)
    rows = [{"code": "KE-11", "role": "arms", "file": "Kakamega arms.svg", "state": commons.WALK_OFFER, "detail": ""},
            {"code": "KE-12", "role": "arms", "file": "Other.svg", "state": commons.WALK_OFFER, "detail": ""}]
    out = cd.mark_offered(rows, offered)
    assert out[0]["state"] == cd.ALREADY_OFFERED and "infobox" in out[0]["detail"]
    assert out[1]["state"] == commons.WALK_OFFER


def test_offers_file_has_the_briefs_columns(tmp_path):
    row = {c: "" for c in cd.FIND_COLUMNS}
    row.update(code="AFG.5_1", role="arms", file="X.svg", state=commons.WALK_OFFER, licence="CC BY-SA 4.0",
               via="P237", item="Q1", width="100", height="120", mime="image/svg+xml", bytes="900",
               pair=cd.UNDECIDED, rivals=1)
    other = dict(row, file="Y.svg", state=commons.WALK_LOGO)
    cd.write(tmp_path, [row, other])
    with open(tmp_path / cd.OFFERS, encoding="utf-8") as f:
        lines = f.read().splitlines()
    assert lines[0].split("\t") == list(cd.OFFER_COLUMNS)
    assert len(lines) == 2 and "pair undecided" in lines[1] and "100x120" in lines[1]


def test_an_items_flag_and_arms_items_are_read_through_the_api_at_their_best_rank(monkeypatch):
    def claim(q, rank="normal", snaktype="value"):
        return {"rank": rank, "mainsnak": {"snaktype": snaktype, "datavalue": {"value": {"id": q}}}}

    asked = []

    def read(items, props, session=None):
        asked.append((sorted(items), props))
        return {"Q1": {"claims": {"P163": [claim("Q10"), claim("Q11", "preferred"), claim("Q12", "deprecated")],
                                  "P237": [claim("Q20"), claim("", snaktype="somevalue"), claim("Q20")]}},
                "Q2": {"claims": {}}}

    monkeypatch.setattr(cd.commons, "read_entities", read)
    assert cd.item_relations(["Q2", "Q1"], session=object()) == {
        "Q1": {"P163": ["Q11"], "P237": ["Q20"]}, "Q2": {"P163": [], "P237": []}}
    assert asked == [(["Q1", "Q2"], "claims")]
