"""A published table names a person only where that person decided the very case (ruled 2026-12-31 by Jens Nordmark
(@nordmarj)): a rule cited, an agent's choice and an agent's work carry no name, and hold no value against a later correction."""
import collections
import re

from src import audio, capitalpick, commons, discard, lakesurvey, safewrite, textmask

NAME = r"[A-Z][\w.'-]+(?: [A-Z][\w.'-]+)+ \(@[A-Za-z0-9-]+\)"
CITE = re.compile(r"(?P<open>\(?)(?:ruled|ruling|rule|adopted|settled)(?: of)? (?P<date>\d{4}-\d\d-\d\d) by " + NAME + r"(?=[);,.]|$| ;;)")
# Wordings that credit a person with a rule cited or with an agent's work, wherever they stand.
WRONG = (
    re.compile(r"\brules? of \d{4}-\d\d-\d\d,? (?:ruled )?by " + NAME),
    re.compile(r"\brule that [^.;()]{3,80}, ruled \d{4}-\d\d-\d\d by " + NAME),
    re.compile(r"\bread by " + NAME + r"(?:; nobody has checked it|, (?:the )?ruling)"),
    re.compile(r"\bby hand 2026-09-(?:17|18|27)(?:,| by) " + NAME),
    re.compile(r"\bwritten \d{4}-\d\d-\d\d by " + NAME),
    re.compile(r"\b(?:chosen|ordered|ruled) \d{4}-\d\d-\d\d by " + NAME + r" (?:\(the pre-masked block\)|as a block)"),
)
SHARED_BY = 4       # cards whose reasons give one wording and one date: a rule, not a decision on each of them


def problems(lines) -> list[str]:
    """The faults in ``(table, line)`` pairs; a line's first cell is its card."""
    out, shared = [], collections.defaultdict(set)
    for table, line in lines:
        if "(@" not in line:
            continue
        card = line.split("\t", 1)[0]
        out += [f"{table} {card}: {m.group(0)}" for rx in WRONG for m in rx.finditer(line)]
        for m in CITE.finditer(line):
            # A question's own verdict stands bare at the end of its note; a rule it cites is in brackets.
            if table == "questions.tsv" and not m.group("open"):
                continue
            before = re.sub(r"\d", "", line[max(0, m.start() - 90):m.start()]).strip(" (").split()[-5:]
            shared[" ".join(before), m.group("date")].add(card)
    return out + [f"{len(cards)} cards: {words} ({date})" for (words, date), cards in shared.items()
                  if len(cards) >= SHARED_BY]


def test_no_table_names_a_person_for_a_rule_cited_or_an_agents_work():
    lines = [(path.name, line.rstrip("\r")) for path in safewrite.published_tables() if path.suffix == ".tsv"
             for line in path.read_text(encoding="utf-8-sig").split("\n")]
    assert len(lines) > 10_000
    assert problems(lines) == []


def test_the_check_finds_what_it_is_for_and_leaves_a_decision_alone():
    who = "Jens Nordmark (@nordmarj)"
    cited = [("regions.tsv", f"XX-{n}\tlanguage: official in the whole region (ruled 2026-10-01 by {who}); read") for n in range(4)]
    assert problems(cited) and not problems(cited[:3])
    for wrong in (f"under the name-only rule of 2026-09-26, ruled by {who}: x", f"read by {who}; nobody has checked it",
                  f"under the rule that masks cover the name, ruled 2026-09-26 by {who}",
                  f"drawn by hand 2026-09-17, {who} under the ruling",
                  f"turned off by hand 2026-09-18 by {who}: x", f"descFlag1: written 2026-09-17 by {who}: x",
                  f"chosen 2026-11-15 by {who} (the pre-masked block)"):
        assert problems([("masks.tsv", f"abc\t{wrong}")]), wrong
    for right in (f"ruled 2026-10-13 by {who}: PA-7 keeps its arms", f"chosen by an agent, approved 2026-10-20 by {who}",
                  "(rule of 2026-12-25)", "chosen by an agent, in the batch approved 2026-11-15 (the pre-masked block)"):
        assert not problems([("masks.tsv", f"abc\t{right}")]), right


def test_only_a_persons_decision_or_a_point_placed_by_hand_is_kept_from_a_run():
    for by in (audio.by_person, capitalpick.is_person):
        assert by({"#why": "moved by Jens Nordmark (@nordmarj)"}) and not by({"#why": "x (rule of 2026-10-04)"}) and not by({})
    assert capitalpick.is_person({"#why": "point (written by hand); AIA's point for the same city"})
    assert capitalpick.is_person({"#why": "point accepted 2026-10-22: the parish's own site"})
    assert not capitalpick.is_person({"#why": "point of overture, 0.1 km from the point written by hand"})


def test_what_the_tools_write_names_nobody_for_a_rule():
    for text in (commons.SET_ASIDE_NONFREE, commons.SET_ASIDE_US_ONLY, lakesurvey.REASON,
                 f"{textmask.NOT_THE_NAME} ({textmask.NAME_RULE_DATE})"):
        assert not commons.PERSON.search(text), text


def test_a_batch_verdict_warrants_a_removal_as_a_persons_does():
    note = "reject - verdict given on this cell in a batch, 2026-10-03 (family 3); carried out"
    assert discard.cited_phrase(note) == "verdict given on this cell in a batch, 2026-10-03 (family 3)"
    assert discard.warrant(note) and not discard.warrant("verdict given on this cell in a batch; carried out")
