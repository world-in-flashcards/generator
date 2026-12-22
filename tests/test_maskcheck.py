"""The check that a card's mask does not leave its own name legible."""

from pathlib import Path

import pytest
from PIL import Image

from src import english, maskcheck, notedata, textmask
from src import datasets

KERICHO = datasets.path("commons/KE-12-e1.png")
# Kericho's rows as detection wrote them on 2026-09-14: five boxes, none on `Kericho County`.
# The two painted are the motto `Our County, Our Country` underneath.
KERICHO_ROWS = [
    (2505, {"quad": "0.0841 0.3776 0.1449 0.2551 0.1636 0.2857 0.1028 0.4184", "text": "s", "use": "no",
            "#note": "detected 2026-09-14; not read as lettering"}),
    (2506, {"quad": "0.1963 0.5816 0.2850 0.6531 0.2664 0.7449 0.1822 0.6735", "text": "Ouet", "use": "no",
            "#note": "detected 2026-09-14; not read as lettering"}),
    (2507, {"quad": "0.2944 0.6531 0.4860 0.7143 0.4813 0.8265 0.2897 0.7653", "text": "Couety.", "use": "yes",
            "#note": "detected 2026-09-14"}),
    (2508, {"quad": "0.4953 0.6939 0.5935 0.6939 0.5935 0.7857 0.4953 0.7857", "text": "Or", "use": "yes",
            "#note": "detected 2026-09-14"}),
    (2509, {"quad": "0.6121 0.6735 0.8084 0.6224 0.8131 0.7347 0.6215 0.7857", "text": "Csa4", "use": "no",
            "#note": "detected 2026-09-14; not read as lettering"}),
]


def vocab():
    return english.vocabulary(notedata.load_types(datasets.resolve("assets/notes/types.tsv")))


def test_the_forms_are_the_names_less_qualifier_alternatives_and_type_words():
    forms = maskcheck.name_forms(["La Rioja (Argentina)", "Corse / Corsica", "Kagoshima Prefecture",
                                  "鹿児島県", "Oio"], vocab())
    assert {"larioja", "corse", "corsica", "kagoshimaprefecture", "kagoshima", "鹿児島県"} <= set(forms)
    assert "oio" not in forms                      # three Latin letters are found inside words


def test_a_reading_spells_the_name_through_ocr_joins_and_type_words():
    forms = maskcheck.name_forms(["Kericho"], vocab())
    assert maskcheck.match("KerichoCounty", forms) == ("kericho", "spells")
    assert maskcheck.match("Kericho.County.", forms) == ("kericho", "spells")
    assert maskcheck.match("Countuy", forms) is None
    assert maskcheck.match("Ouet", forms) is None and maskcheck.match("Csa4", forms) is None


def test_a_short_name_must_stand_as_a_word():
    forms = maskcheck.name_forms(["Pará"], vocab())
    assert maskcheck.match("ESTADO DO PARA", forms) == ("para", "spells")
    assert maskcheck.match("PARABRAHMA", forms) == ("para", "spells")       # begins the reading
    assert maskcheck.match("PREPARADOS", forms) is None


def test_a_misread_name_resembles_it():
    forms = maskcheck.name_forms(["Elgeyo-Marakwet", "Turkana"], vocab())
    assert maskcheck.match("ELGEYOMARARWET", forms) == ("elgeyomarakwet", "resembles")
    assert maskcheck.match("RURKANA", forms) == ("turkana", "resembles")
    assert maskcheck.match("GOVERNMENT", forms) is None


def test_where_a_finding_lies_against_the_table():
    top = (0.30, 0.10, 0.70, 0.10, 0.70, 0.25, 0.30, 0.25)
    assert maskcheck.where(top, KERICHO_ROWS) == (maskcheck.NO_BOX, [])
    unpainted = [(10, {"quad": "0.32 0.12 0.68 0.12 0.68 0.24 0.32 0.24", "use": "no", "#note": "detected"})]
    assert maskcheck.where(top, unpainted) == (maskcheck.UNPAINTED, [10])
    ruled = [(11, {"quad": "0.32 0.12 0.68 0.12 0.68 0.24 0.32 0.24", "use": "no",
                   "#note": "detected; turned off by hand 2026-09-17"})]
    assert maskcheck.where(top, ruled) == (maskcheck.RULED, [11])
    # A painted box on one word of the line: the name still reads beside it.
    painted = [(12, {"quad": "0.55 0.12 0.68 0.12 0.68 0.24 0.55 0.24", "use": "yes", "#note": "detected"})]
    assert maskcheck.where(top, painted) == (maskcheck.PAINTED, [12])


# iLembe's flag drawing (ZA-DC29-f1): the name ILEMBE painted by a band at the start of the lower
# arc, the Zulu type phrase UMASIPALA WESIFUNDA after it turned off by hand, as a type phrase is.
ILEMBE_ROWS = [
    (30835, {"quad": "band 0.2690 0.6720 0.0255  0.2740 0.6880 0.0255  0.2900 0.7289 0.0255  0.3166 0.7729 0.0255  "
                     "0.3450 0.8090 0.0255  0.3540 0.8170 0.0255", "text": "ILEMBE", "kind": "exact", "use": "yes",
             "#note": "drawn by hand: the card's name ILEMBE at the start of the lower arc"}),
    (30836, {"quad": "band 0.4038 0.8628 0.0208  0.4492 0.8798 0.0208  0.4958 0.8851 0.0231  0.5423 0.8807 0.0208  "
                     "0.5875 0.8614 0.0231  0.6298 0.8306 0.0231  0.6676 0.7889 0.0208  0.7005 0.7389 0.0208  "
                     "0.7286 0.6827 0.0208", "text": "UMASIPALA WESIFUNDA", "kind": "hand", "use": "no",
             "#note": "left unpainted by hand: the Zulu type phrase; a type phrase is never masked"}),
]
# The polar reading of the type phrase as `--check-masks` made it: its upright box, which holds most
# of the painted band, and its arc, which holds little of it.
PHRASE_BOX = (0.292, 0.6417, 0.8263, 0.6417, 0.8263, 0.9435, 0.292, 0.9435)
PHRASE_ARC = ((0.3529, 0.7713, 0.4387, 0.7886, 0.4203, 0.9423, 0.292, 0.9136),
              (0.4387, 0.7886, 0.522, 0.7806, 0.5475, 0.9332, 0.4203, 0.9423),
              (0.522, 0.7806, 0.5959, 0.7502, 0.6632, 0.8894, 0.5475, 0.9332),
              (0.5959, 0.7502, 0.6546, 0.7019, 0.7584, 0.8166, 0.6632, 0.8894),
              (0.6546, 0.7019, 0.6946, 0.6417, 0.8263, 0.7226, 0.7584, 0.8166))


def _chain_along(points, half):
    """Quads ``half`` either side of a polyline, one per segment: a polar reading's arc."""
    out = []
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
        nx, ny = -(by - ay) / length * half, (bx - ax) / length * half
        out.append((ax + nx, ay + ny, bx + nx, by + ny, bx - nx, by - ny, ax - nx, ay - ny))
    return tuple(out)


ILEMBE_LINE = [(0.2690, 0.6720), (0.2740, 0.6880), (0.2900, 0.7289), (0.3166, 0.7729), (0.3450, 0.8090),
               (0.3540, 0.8170)]


def test_a_kept_type_phrase_read_along_an_arc_is_not_painted_by_the_band_beside_it():
    # By its upright box the reading lies over the painted band: the old verdict, a false defect.
    assert maskcheck.where(PHRASE_BOX, ILEMBE_ROWS)[0] == maskcheck.PAINTED
    # By its own arc it lies on the type phrase turned off by hand, and the paint is not there.
    assert maskcheck.where(PHRASE_BOX, ILEMBE_ROWS, PHRASE_ARC) == (maskcheck.RULED, [30836])


def test_a_name_read_through_its_band_along_an_arc_is_still_painted():
    # The name itself read through the paint, the type phrase turned off by hand right after it.
    name = _chain_along(ILEMBE_LINE, 0.03)
    box = maskcheck._bbox(name[0])
    assert maskcheck.where(box, ILEMBE_ROWS, name) == (maskcheck.PAINTED, [30835])
    # A reading running on from the half-painted name into the kept type phrase is painted, not
    # ruled: the paint lies inside the letters read, so the name reads through or beside it.
    run_on = name + PHRASE_ARC[:2]
    place, lines = maskcheck.where(box, ILEMBE_ROWS, run_on)
    assert place == maskcheck.PAINTED and 30835 in lines
    # Half the name's letters outside the band, the other half under it: still painted.
    half = _chain_along(ILEMBE_LINE[2:], 0.03) + _chain_along([(0.3540, 0.8170), (0.40, 0.86)], 0.03)
    assert maskcheck.where(box, ILEMBE_ROWS, half)[0] == maskcheck.PAINTED
    # And with no row at all where the arc runs, it is a missed box, as before.
    assert maskcheck.where(box, [], name) == (maskcheck.NO_BOX, [])


def test_an_arabic_reading_in_visual_order_still_spells_the_name():
    """The Arabic recogniser read Qena's governorate line as `انف ةظفاحم` and Tabuk's as
    `كوبت`, right to left; reversed, they are the logical order the name is written in."""
    forms = maskcheck.name_forms(["Tabuk", "تبوك"])
    assert maskcheck.match("كوبت ةقطنم", forms) == ("تبوك", "spells")
    assert maskcheck.match("GOVERNMENT", forms) is None


def test_a_superseded_keep_rules_nothing():
    """Sagaing's 2026-09-17 keep was replaced on 2026-09-28 by the 2026-09-26 rule: the row stays
    as history, and a finding on the picture is judged as if it were not there."""
    from src import maskreview

    keep = {"quad": "", "use": "no", "text": "",
            "#note": "detected 2026-09-17: no text; by hand 2026-09-17, Jens Nordmark (@nordmarj): Sagaing is "
                     "kept UNMASKED and takes no hand quad"}
    top = (0.30, 0.10, 0.70, 0.10, 0.70, 0.25, 0.30, 0.25)
    assert maskcheck.where(top, [(9, keep)]) == (maskcheck.RULED, [9])
    assert maskreview.kept_by_hand([keep])
    gone = {**keep, "#note": keep["#note"] + f"; {maskcheck.SUPERSEDED} by hand 2026-09-28"}
    assert not maskcheck.ruled_by_hand(gone)
    assert maskcheck.where(top, [(9, gone)]) == (maskcheck.NO_BOX, [])
    assert not maskreview.kept_by_hand([gone])


def test_a_box_turned_off_by_hand_does_not_keep_the_picture():
    """Hong Kong's emblem (2026-09-30): two legend boxes turned off by hand, 香港 masked by hand
    rows beside them. The picture is masked, not kept, and a reader must not be told otherwise."""
    from src import maskreview

    off = {"quad": "", "use": "no", "text": "國",
           "#note": "detected 2026-09-25; turned off by hand 2026-09-25 by an agent: the "
                    "legend 中華人民共和國 is not the answer"}
    name = {"quad": "", "use": "yes", "text": "香港", "#note": "drawn by hand 2026-09-25 by an agent"}
    assert not maskreview.kept_by_hand([off, name])
    assert not maskreview.kept_by_hand([off])


def test_a_painting_row_that_leaves_another_line_whole_keeps_nothing():
    """Ruled 2026-11-19 by Jens Nordmark (@nordmarj): only a row that paints nothing keeps the picture.
    A hand row painting the name whose note says the motto is "left whole" would otherwise cover every
    finding on its file (51 on one file); the name read elsewhere on the picture is a finding."""
    top = (0.30, 0.10, 0.70, 0.10, 0.70, 0.25, 0.30, 0.25)
    painting = {"quad": "0.32 0.62 0.68 0.62 0.68 0.74 0.32 0.74", "use": "yes", "kind": "hand", "text": "PARA",
                "#note": "drawn by hand 2026-11-18 by an agent: the name painted, the motto left whole"}
    assert maskcheck.ruled_by_hand(painting) and maskcheck.KEPT.search(painting["#note"])
    assert not maskcheck.keeps_whole(painting)
    assert maskcheck.where(top, [(20, painting)]) == (maskcheck.NO_BOX, [])
    unpainted = (21, {"quad": "0.32 0.12 0.68 0.12 0.68 0.24 0.32 0.24", "use": "no", "text": "ESTADODOPARA",
                      "#note": "detected"})
    forms = maskcheck.name_forms(["Pará"])
    found = maskcheck.table_findings("BR-PA", "BR-PA-e1.png", "f", "s", [(20, painting), unpainted], forms)
    assert [f.where for f in found] == [maskcheck.UNPAINTED]
    # The same words on a row that paints nothing are a keep, as before: it covers every finding.
    keep = {"quad": "", "use": "no", "text": "", "#note": "by hand 2026-10-13, Jens Nordmark (@nordmarj): kept unmasked"}
    assert maskcheck.keeps_whole(keep)
    assert maskcheck.where(top, [(22, keep)]) == (maskcheck.RULED, [22])
    kept = maskcheck.table_findings("BR-PA", "BR-PA-e1.png", "f", "s", [(22, keep), unpainted], forms)
    assert [f.where for f in kept] == [maskcheck.RULED]
    # The verdicts read it the same way: a painting row keeps nothing, the non-painting one keeps the picture.
    from src import maskreview

    assert not maskreview.kept_by_hand([painting])
    assert maskreview.kept_by_hand([painting, keep])


def test_a_box_turned_off_as_not_the_name_is_no_ruling_on_the_name():
    """A box unpainted because its lettering is not the name is a claim the check tests. The
    name read there is the claim failing - a defect - where any other by-hand row is a ruling."""
    top = (0.30, 0.10, 0.70, 0.10, 0.70, 0.25, 0.30, 0.25)
    row = {"quad": "0.32 0.12 0.68 0.12 0.68 0.24 0.32 0.24", "use": "no", "text": "MOTWAA",
           "#note": f"detected; unpainted by hand 2026-09-27 by an agent, {maskcheck.NOT_THE_NAME}: a motto"}
    assert not maskcheck.ruled_by_hand(row)
    assert maskcheck.where(top, [(13, row)]) == (maskcheck.UNPAINTED, [13])
    found = maskcheck.table_findings("MKD.48_1", "MKD.48_1-e1.png", "f", "s", [(13, {**row, "text": "МОГИЛА"})],
                                     maskcheck.name_forms(["Mogila", "Могила"]))
    assert [f.where for f in found] == [maskcheck.UNPAINTED]


def test_a_ruling_on_the_whole_picture_covers_the_tables_own_readings_too():
    """Fiorentino's flag, kept unmasked (ruled 2026-10-13 by Jens Nordmark (@nordmarj)): older rows on the
    file that recorded the name - one superseded, one turned off as not the name - are no defect once a
    ruling by hand keeps the whole picture; without that ruling the same rows are."""
    forms = maskcheck.name_forms(["Fiorentino"])
    old = (5482, {"quad": "0.06 0.16 0.12 0.16 0.12 0.50 0.06 0.50", "use": "no", "text": "FIORENTINO",
                  "#note": f"drawn by hand 2026-09-26 ... {maskcheck.SUPERSEDED}"})
    serif = (5486, {"quad": "0.06 0.50 0.08 0.50 0.08 0.51 0.06 0.51", "use": "no", "text": "FIORENTINO",
                    "#note": f"drawn by hand 2026-09-29, {maskcheck.NOT_THE_NAME}"})
    keep = (5484, {"quad": "0.06 0.16 0.12 0.16 0.12 0.50 0.06 0.50", "use": "no", "text": "FIORENTINO",
                   "#note": "drawn by hand 2026-09-29; turned off by hand 2026-10-13: Fiorentino's flag is kept "
                            "unmasked under the Latin-legibility ruling"})
    unruled = maskcheck.table_findings("SMR.6_1", "SMR.6_1-f1.png", "f", "s", [old, serif], forms)
    assert [f.where for f in unruled] == [maskcheck.UNPAINTED, maskcheck.UNPAINTED]
    kept = maskcheck.table_findings("SMR.6_1", "SMR.6_1-f1.png", "f", "s", [old, serif, keep], forms)
    assert {f.where for f in kept} == {maskcheck.RULED}


def test_a_ruling_on_the_whole_picture_covers_a_name_nobody_boxed():
    """Baghdad's flag: six Arabic boxes turned off by hand, the picture kept as published; the Latin
    name under the oval was never boxed, so no row lies where the check reads it."""
    name = (0.30, 0.80, 0.70, 0.80, 0.70, 0.90, 0.30, 0.90)
    rows = [(30, {"quad": "0.3 0.1 0.7 0.1 0.7 0.2 0.3 0.2", "use": "no",
                  "#note": "turned off by hand 2026-09-17: ... The picture is kept as published (the 2026-09-16 ruling)"})]
    assert maskcheck.where(name, rows) == (maskcheck.RULED, [30])
    others = [(31, {"quad": "0.3 0.1 0.7 0.1 0.7 0.2 0.3 0.2", "use": "no",
                    "#note": "turned off by hand 2026-09-25: the motto, not the answer"})]
    assert maskcheck.where(name, others) == (maskcheck.NO_BOX, [])


def test_a_word_of_a_longer_name_gives_it_away_on_its_own():
    parts = maskcheck.name_parts(["Tarrafal de São Nicolau", "Trans-Nzoia", "United States Virgin Islands"], vocab())
    assert {"tarrafal", "nzoia"} <= set(parts)
    assert "united" not in parts and "saonicolau" in parts
    assert maskcheck.match("TARRAFAL!", maskcheck.name_forms(["Tarrafal de São Nicolau"], vocab()),
                           parts) == ("tarrafal", "part")


def test_a_word_the_siblings_share_and_an_article_are_no_part_of_a_name():
    """The native name carries the type word (ruled 2026-10-01), so the words its siblings share and an
    article are left out of the name's parts: else `PROVINCIA` read off an Ecuadorian arms and
    `REGION AUTONOMA DE LA` off Nicaragua's would count as part of the card's name."""
    shared = maskcheck.shared_words([["Provincia de Azuay", "Azuay"], ["Provincia del Guayas", "Guayas"],
                                     ["Provincia de El Oro", "El Oro"], ["Provincia de Loja", "Loja"]])
    assert "provincia" in shared and "azuay" not in shared
    forms = maskcheck.name_forms(["Provincia de Azuay"], vocab())
    parts = maskcheck.name_parts(["Provincia de Azuay"], vocab(), shared)
    assert "provincia" not in parts
    assert maskcheck.match("PROVINCIA", forms, parts) is None
    assert maskcheck.match("PROVINCIA DEL AZUAY", forms, parts) is not None
    assert maskcheck.match("AZUAY", forms, parts) == ("azuay", "part")
    nicaragua = maskcheck.name_parts(["Región Autónoma de la Costa Caribe Norte"], vocab())
    assert "regionautonomadela" not in nicaragua and "costacaribe" in nicaragua


def test_a_native_name_is_found_without_the_type_word_its_siblings_share():
    """A native name carries its type word (ruled 2026-10-01), and Thai writes it with no space:
    Phetchabun's seal reads `เพชรบูรณ์`, the card `จังหวัดเพชรบูรณ์`."""
    siblings = [["จังหวัดเพชรบูรณ์"], ["จังหวัดลำพูน"], ["จังหวัดสระบุรี"], ["กรุงเทพมหานคร"]]
    affixes = maskcheck.sibling_affixes(siblings)
    assert maskcheck.fold_tight("จังหวัด") in affixes[0]      # forms are folded: vowel marks drop
    forms = maskcheck.name_forms(["จังหวัดเพชรบูรณ์"], affixes=affixes)
    assert maskcheck.fold_tight("เพชรบูรณ์") in forms
    assert maskcheck.match("เพชรบูรณ์", forms) == (maskcheck.fold_tight("เพชรบูรณ์"), "spells")
    assert maskcheck.name_forms(["จังหวัดเพชรบูรณ์"]) == (maskcheck.fold_tight("จังหวัดเพชรบูรณ์"),)   # no affixes, as before
    arabic = maskcheck.sibling_affixes([["محافظة مسقط"], ["محافظة ظفار"], ["محافظة البريمي"]])
    assert maskcheck.fold_tight("مسقط") in maskcheck.name_forms(["محافظة مسقط"], affixes=arabic)
    # a form shorter than BARE_MIN characters is not added: two-letter leftovers read off anything
    short = maskcheck.sibling_affixes([["Provincia de Loja"], ["Provincia del Oro"], ["Provincia de Azuay"]])
    assert "oro" not in maskcheck.name_forms(["Provincia del Oro"], affixes=short)


def test_a_cjk_name_is_found_without_its_type_character():
    assert maskcheck.match("臺北", maskcheck.name_forms(["臺北市"])) == ("臺北", "spells")


def test_the_table_half_reads_re_readings_in_the_note():
    rows = [(20, {"quad": "0.1 0.1 0.5 0.1 0.5 0.2 0.1 0.2", "text": "BEPAHE", "use": "no", "score": "0.4",
                  "#note": "detected; re-read 2026-09-14 by cyrillic_PP-OCRv5_rec_mobile as `БЕРАНЕ` 0.55, "
                           "not lettering"}),
            (21, {"quad": "0.1 0.5 0.5 0.5 0.5 0.6 0.1 0.6", "text": "BERANE", "use": "no", "score": "0.9",
                  "#note": "detected; turned off by hand 2026-09-17"})]
    found = maskcheck.table_findings("ME-02", "ME-02-e1.png", "x.png", "sha", rows,
                                     maskcheck.name_forms(["Berane", "Беране"]))
    assert [(f.reading, f.where) for f in found] == [("БЕРАНЕ", maskcheck.UNPAINTED), ("BERANE", maskcheck.RULED)]


# Hatay's governorship logo as `--detect-text` classed it on 2026-09-27: the line `HATAY VALİLİĞİ`
# turned off, and a `narrowed` row painting the name's span alone.
HATAY_LINE = (16413, {"quad": "0.2578 0.6543 0.7559 0.6445 0.7578 0.7188 0.2598 0.7285", "text": "HATAY VALiLiGi",
                      "score": "0.96", "kind": "detected", "use": "no",
                      "#note": "detected 2026-09-27; the line holds the name and other words, so the next row paints "
                               "the name alone; the name (name): spells `hatay` in `HATAY VALiLiGi`; left unpainted - "
                               f"{maskcheck.NOT_THE_NAME}, ruled 2026-09-26 by Jens Nordmark (@nordmarj)"})
HATAY_NARROWED = (16414, {"quad": "0.2617 0.6542 0.4609 0.6503 0.4629 0.7245 0.2637 0.7284", "text": "HATAY VALiLiGi",
                          "score": "", "kind": "narrowed", "use": "yes",
                          "#note": "narrowed 2026-09-27 from the line above to the name's span, the name (name): "
                                   f"spells `hatay` in `HATAY VALiLiGi` - {maskcheck.NOT_THE_NAME}"})


def test_a_line_narrowed_to_the_name_is_painted_by_the_row_inside_it():
    """`--detect-text` turns a line holding the name and other words off and paints the name's span
    in a row of its own; the line's reading still spells the name, and the name is painted."""
    forms = maskcheck.name_forms(["Hatay"], vocab())
    found = maskcheck.table_findings("TUR.37_1", "TUR.37_1-e1.png", "f", "s", [HATAY_LINE, HATAY_NARROWED], forms)
    assert [(f.where, f.lines) for f in found] == [(maskcheck.PAINTED_INSIDE, (16413, 16414))]
    assert maskcheck.PAINTED_INSIDE not in maskcheck.DEFECTS


def test_a_line_narrowed_by_hand_under_43_is_painted_inside_too():
    """A name's span written as a `hand` row, with `narrowed by hand` on its line, reads as a ruling;
    it is the same shape as `--detect-text`'s, and placed the same."""
    line = (5, {"quad": "0.2148 0.7773 0.7866 0.7598 0.7880 0.8594 0.2162 0.8770", "text": "QARKU VLORE",
                "use": "no", "kind": "detected",
                "#note": "detected 2026-09-14; turned off and replaced by the name's span, the hand row with quad "
                         "0.5216 0.7679 0.7768 0.7601 0.7782 0.8597 0.5230 0.8676 - narrowed by hand 2026-09-27 "
                         "by an agent under the ruling that masks cover the name and nothing else"})
    span = (6, {"quad": "0.5216 0.7679 0.7768 0.7601 0.7782 0.8597 0.5230 0.8676", "text": "vlore", "use": "yes",
                "kind": "hand", "#note": "the name's span of the detected line; narrowed by hand 2026-09-27"})
    found = maskcheck.table_findings("ALB.12_1", "ALB.12_1-f1.png", "f", "s", [line, span],
                                     maskcheck.name_forms(["Vlorë"], vocab()))
    assert [(f.where, f.lines) for f in found] == [(maskcheck.PAINTED_INSIDE, (5, 6))]


def test_a_line_with_the_name_and_no_painted_row_on_the_name_inside_it_still_fails():
    forms = maskcheck.name_forms(["Hatay"], vocab())
    alone = maskcheck.table_findings("TUR.37_1", "TUR.37_1-e1.png", "f", "s", [HATAY_LINE], forms)
    assert [f.where for f in alone] == [maskcheck.UNPAINTED]
    # A painted row elsewhere on the picture paints nothing of the line.
    below = (16415, {**HATAY_NARROWED[1], "quad": "0.2617 0.8542 0.4609 0.8503 0.4629 0.9245 0.2637 0.9284"})
    assert [f.where for f in maskcheck.table_findings("TUR.37_1", "a", "f", "s", [HATAY_LINE, below], forms)] \
        == [maskcheck.UNPAINTED]
    # A painted row inside the line that does not read the name - the type word beside it - leaves it.
    word = (16416, {**HATAY_NARROWED[1], "quad": "0.48 0.6542 0.75 0.6503 0.75 0.7245 0.48 0.7284", "text": "VALiLiGi",
                    "#note": "detected"})
    assert [f.where for f in maskcheck.table_findings("TUR.37_1", "a", "f", "s", [HATAY_LINE, word], forms)] \
        == [maskcheck.UNPAINTED]
    # A turned-off narrowed row, as a person may set one: nothing paints the name.
    off = (16414, {**HATAY_NARROWED[1], "use": "no"})
    assert [f.where for f in maskcheck.table_findings("TUR.37_1", "a", "f", "s", [HATAY_LINE, off], forms)] \
        == [maskcheck.UNPAINTED, maskcheck.UNPAINTED]


@pytest.mark.skipif(not KERICHO.exists(), reason="the staged Commons file is not on this disk")
def test_kericho_is_found_by_the_check_and_not_by_detection():
    """Kericho's flag: the table's detection never saw `Kericho County`, the check does."""
    pytest.importorskip("rapidocr_onnxruntime")

    with Image.open(KERICHO) as image:
        picture = image.convert("RGBA")
    painted = textmask.paint(picture, [textmask.parse_quad(r["quad"]) for _, r in KERICHO_ROWS if r["use"] == "yes"])
    forms = maskcheck.name_forms(["Kericho"], vocab())
    as_detected = textmask.Detector().lines(painted)
    assert not any(maskcheck.match(r.text, forms) for _, readings in as_detected for r in readings)
    found = [(quad, r) for quad, readings in textmask.Detector(detection=maskcheck.SENSITIVE).lines(painted)
             for r in readings if maskcheck.match(r.text, forms)]
    assert found, "the check must read Kericho's name on its own masked emblem"
    assert maskcheck.where(found[0][0], KERICHO_ROWS)[0] == maskcheck.NO_BOX


# --- the widened matcher -------------------------------------------------------------------

def test_a_non_latin_name_resembles_a_reading_one_letter_off():
    """A script's recogniser misreads a letter of a ring, or a polar window cuts one off."""
    assert maskcheck.match("сык-көл", maskcheck.name_forms(["Issyk-Kul", "Ысык-Көл"], vocab()))[1] == "resembles"
    assert maskcheck.match("กวัตสมุตรปราการ", maskcheck.name_forms(["Samut Prakan", "สมุทรปราการ"], vocab()))[1] \
        == "resembles"
    assert maskcheck.match("ЗАПОРИЗЬКА", maskcheck.name_forms(["Zaporizhzhia Oblast", "Запорізька"], vocab()))[1] \
        == "resembles"
    # Under five characters a non-Latin name is never matched loosely: one letter off is another word.
    assert maskcheck.match("Бора", maskcheck.name_forms(["Бара"])) is None
    assert maskcheck.match("จังหวัด", maskcheck.name_forms(["Samut Prakan", "สมุทรปราการ"], vocab())) is None


def test_a_three_letter_name_is_found_only_as_a_whole_word():
    names = ["Oyo", "Sal", "Yap", "Huế", "Zug"]
    assert set(maskcheck.short_forms(names, vocab())) == {"oyo", "sal", "yap", "hue", "zug"}
    assert maskcheck.name_forms(["Oyo"], vocab()) == ()          # the ordinary forms stay four letters up
    short = maskcheck.short_forms(["Oyo"], vocab())
    assert maskcheck.match("OYO STATE: THE PACE", (), short=short) == ("oyo", "spells")
    assert maskcheck.match("· Municipio do Sal.", (), short=maskcheck.short_forms(["Sal"], vocab())) \
        == ("sal", "spells")
    assert maskcheck.match("THANH PHO HUE", (), short=maskcheck.short_forms(["Huế"], vocab())) == ("hue", "spells")
    assert maskcheck.match("COYOTE", (), short=short) is None
    assert maskcheck.match("SALUS POPULI", (), short=maskcheck.short_forms(["Sal"], vocab())) is None
    assert maskcheck.match("YAPS", (), short=maskcheck.short_forms(["Yap"], vocab())) is None


def test_initials_count_as_the_name_as_a_whole_token():
    """Initials are the name (ruled 2026-09-26 by Jens Nordmark (@nordmarj)): Republika Srpska's РС, São Paulo's
    SP, North Carolina's N★C."""
    assert set(maskcheck.initials(["Republika Srpska", "Република Српска"])) == {"rs", "рс"}
    assert maskcheck.initials(["Terres australes et antarctiques françaises"]) == ("taaf",)
    assert maskcheck.initials(["Kericho"]) == ()                  # one word has no initials
    assert maskcheck.initials(["Oio East"]) == ("oe",)
    assert maskcheck.initials(["Dar Ouadda"]) == ()               # `DO` is too common a token to be a name
    nc = maskcheck.initials(["North Carolina"])
    assert maskcheck.match("N★C", (), abbreviations=nc) == ("nc", "initials")
    assert maskcheck.match("РС", (), abbreviations=maskcheck.initials(["Република Српска"])) == ("рс", "initials")
    assert maskcheck.match("SYNC", (), abbreviations=nc) is None
    # Two Latin letters run together are a fragment of a word: `ND` was read off `AND` on North Dakota's seal.
    assert maskcheck.match("ND", (), abbreviations=maskcheck.initials(["North Dakota"])) is None
    assert maskcheck.match("N.D.", (), abbreviations=maskcheck.initials(["North Dakota"])) == ("nd", "initials")
    assert maskcheck.match("TAAF", (), abbreviations=maskcheck.initials(
        ["Terres australes et antarctiques françaises"])) == ("taaf", "initials")
    assert maskcheck.match("NCAA", (), abbreviations=nc) is None


# --- reading a picture three ways ----------------------------------------------------------

def test_a_polar_window_maps_back_onto_the_picture():
    """A dot on a ring, unrolled, found in the windows, and mapped back to where it was drawn."""
    pytest.importorskip("cv2")          # OpenCV comes with rapidocr-onnxruntime
    import math

    import numpy as np

    side = 300
    rgb = np.full((side, side, 3), 255, dtype=np.uint8)
    for angle in (30, 200):
        x = side / 2 + 0.8 * side / 2 * math.cos(math.radians(angle))
        y = side / 2 + 0.8 * side / 2 * math.sin(math.radians(angle))
        rgb[int(y) - 2:int(y) + 3, int(x) - 2:int(x) + 3] = (255, 0, 0)
    windows = maskcheck.polar_windows(rgb)
    assert len(windows) == 12
    seen = set()
    for window in windows:
        ys, xs = np.nonzero((window.image[:, :, 0] > 200) & (window.image[:, :, 1] < 60))
        if len(xs):
            fx, fy = window.to_fraction(float(xs.mean()), float(ys.mean()))
            angle = math.degrees(math.atan2(fy - 0.5, fx - 0.5)) % 360
            assert math.hypot(fx - 0.5, fy - 0.5) == pytest.approx(0.4, abs=0.02)
            nearest = min((30, 200), key=lambda a: abs(a - angle))
            assert abs(angle - nearest) <= 2
            seen.add(nearest)
    assert seen == {30, 200}


def test_a_polar_quad_is_boxed_round_its_arc_and_chained_along_it():
    pytest.importorskip("cv2")          # OpenCV comes with rapidocr-onnxruntime
    import numpy as np

    window = next(w for w in maskcheck.polar_windows(np.full((200, 200, 3), 255, dtype=np.uint8)) if w.params[5])
    height, width = window.image.shape[:2]
    quad = [(10, 5), (width - 10, 5), (width - 10, height - 5), (10, height - 5)]
    box = window.quad_of(quad)
    arc = window.arc_of(quad)
    # About one piece a line-height long: here 189 by 65 window pixels, three pieces.
    pieces = round((width - 20) / ((height - 10) * maskcheck.ARC_SEGMENT))
    assert len(arc) == max(1, min(maskcheck.ARC_MAX, pieces)) and len(arc) > 1
    # The box holds every point of the chain: the arc bulges past the chord of its corners.
    xs = [q[i] for q in arc for i in (0, 2, 4, 6)]
    ys = [q[i] for q in arc for i in (1, 3, 5, 7)]
    assert box[0] <= min(xs) + 1e-3 and box[2] >= max(xs) - 1e-3
    assert box[1] <= min(ys) + 1e-3 and box[5] >= max(ys) - 1e-3


def test_tiles_overlap_and_map_back_by_offset():
    import numpy as np

    rgb = np.zeros((200, 300, 3), dtype=np.uint8)
    tiles = maskcheck.tile_windows(rgb)
    assert len(tiles) == maskcheck.TILES_N ** 2
    assert max(tiles[0].image.shape[:2]) > 300                   # enlarged towards TILES_UP
    last = tiles[-1]
    assert last.to_fraction(last.image.shape[1], last.image.shape[0]) == pytest.approx((1.0, 1.0), abs=0.01)
    assert tiles[0].to_fraction(0, 0) == (0.0, 0.0)
    assert tiles[1].to_fraction(0, 0)[0] < 0.5                    # the second tile starts before the middle


def test_a_rectified_crop_is_upright():
    pytest.importorskip("cv2")          # OpenCV comes with rapidocr-onnxruntime
    import numpy as np

    rgb = np.zeros((100, 100, 3), dtype=np.uint8)
    crop = maskcheck.rectify(rgb, [(10, 20), (70, 50), (60, 70), (0, 40)])
    assert crop.shape[1] > crop.shape[0]
    assert maskcheck.rectify(rgb, [(10, 10), (10, 10), (10, 10), (10, 10)]) is None


BAHRAIN_NORTH = datasets.path("commons/BH-17-e1.jpg")      # BHR.4_1 until the ISO rekey of 2026-10-21
# The two boxes the table painted on it before the name was boxed by hand: the Arabic words above the minarets.
BAHRAIN_NORTH_PAINTED = ("0.5694 0.0955 0.8444 0.2818 0.8139 0.4000 0.5417 0.2136",
                         "0.1528 0.2773 0.4389 0.0955 0.4667 0.2091 0.1806 0.3909")


@pytest.mark.skipif(not BAHRAIN_NORTH.exists(), reason="the staged Commons file is not on this disk")
def test_bahrain_north_is_read_by_each_variant_and_not_by_the_plain_pass():
    """Northern Governorate's emblem: `NORTHERN GOVERNORATE` round the foot of the oval, in plain Latin
    capitals, where the plain pass finds no line at all and both variants read the name. Rendered
    with the table's two Arabic boxes alone, before the hand boxes over the name."""
    pytest.importorskip("rapidocr_onnxruntime")

    names = ["Northern Governorate", "المحافظة الشمالية"]
    with Image.open(BAHRAIN_NORTH) as image:
        picture = image.convert("RGBA")
    picture = textmask.paint(picture, [textmask.parse_quad(q) for q in BAHRAIN_NORTH_PAINTED])
    forms = maskcheck.name_forms(names, vocab())
    detector = textmask.Detector(detection=maskcheck.SENSITIVE)
    hits = {}
    for variant in maskcheck.VARIANTS:
        lines = maskcheck.Reader(detector, (variant,)).lines(picture, ("arabic",))
        hits[variant] = [line for line in lines for r in line.readings if maskcheck.match(r.text, forms)]
    assert not hits[maskcheck.PLAIN]
    assert hits[maskcheck.POLAR] and hits[maskcheck.TILES]
    # Both place the name on the lower half of the oval, where the table had no box.
    for variant in (maskcheck.POLAR, maskcheck.TILES):
        assert all(line.quad[1] > 0.5 for line in hits[variant])
    assert hits[maskcheck.POLAR][0].arc


@pytest.mark.skipif(not KERICHO.exists(), reason="the staged Commons file is not on this disk")
def test_kericho_is_read_by_every_variant():
    pytest.importorskip("rapidocr_onnxruntime")

    with Image.open(KERICHO) as image:
        picture = image.convert("RGBA")
    painted = textmask.paint(picture, [textmask.parse_quad(r["quad"]) for _, r in KERICHO_ROWS if r["use"] == "yes"])
    forms = maskcheck.name_forms(["Kericho"], vocab())
    detector = textmask.Detector(detection=maskcheck.SENSITIVE)
    for variant in maskcheck.VARIANTS:
        lines = maskcheck.Reader(detector, (variant,)).lines(painted)
        found = [line for line in lines for r in line.readings if maskcheck.match(r.text, forms)]
        assert found, variant
        assert maskcheck.where(found[0].quad, KERICHO_ROWS)[0] == maskcheck.NO_BOX


def test_a_letter_box_under_a_painted_band_is_painted_inside():
    """Paint over a turned-off letter box, made of two boxes each covering part of it, covers it;
    the letter box's reading still spells the name, and the name is painted."""
    forms = maskcheck.name_forms(["Bartın"], vocab())
    letter = (7, {"quad": "0.30 0.40 0.36 0.40 0.36 0.46 0.30 0.46", "text": "BARTIN", "kind": "hand", "use": "no",
                  "#note": "detected 2026-09-29; turned off"})   # turned off, not replaced: the geometry decides
    band = "TÜRKİYE CUMHURİYETİ BARTIN VALİLİĞİ"
    left = (8, {"quad": "0.20 0.38 0.33 0.38 0.33 0.48 0.20 0.48", "text": band, "kind": "exact", "use": "yes",
                "#note": "sector 1 of 2"})
    right = (9, {"quad": "0.33 0.38 0.45 0.38 0.45 0.48 0.33 0.48", "text": band, "kind": "exact", "use": "yes",
                 "#note": "sector 2 of 2"})
    found = maskcheck.table_findings("TUR.13_1", "TUR.13_1-e1.png", "f", "s", [letter, left, right], forms)
    assert [(f.where, f.lines) for f in found] == [(maskcheck.PAINTED_INSIDE, (7, 8, 9))]
    # Half the box under the paint is not the box painted.
    found = maskcheck.table_findings("TUR.13_1", "TUR.13_1-e1.png", "f", "s", [letter, left], forms)
    assert [f.where for f in found] == [maskcheck.UNPAINTED]
    # Paint that does not read the name paints nothing of it, however much it covers.
    motto = (10, {**right[1], "text": "VALİLİĞİ"})
    found = maskcheck.table_findings("TUR.13_1", "TUR.13_1-e1.png", "f", "s", [letter, left, motto], forms)
    assert [f.where for f in found] == [maskcheck.UNPAINTED]


def test_covered_by_measures_the_quads_not_their_boxes():
    square = (0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0)
    diamond = (0.5, 0.0, 1.0, 0.5, 0.5, 1.0, 0.0, 0.5)
    assert maskcheck.covered_by(square, [square]) == 1.0
    assert 0.45 < maskcheck.covered_by(square, [diamond]) < 0.6   # half, sampled on a 12 x 12 grid


def test_a_letter_box_under_a_painted_arc_is_painted_inside_and_nothing_else_is():
    """An arc row (a ring's lettering band, ruled 2026-09-29) covers what lies in the band and
    nothing in the disc it is cut from."""
    from src import textmask
    forms = maskcheck.name_forms(["Bartın"], vocab())
    arc = "arc 0.5000 0.5000 0.2500 0.2500 0.3300 0.3300 150.00 270.00"   # lower left of the ring
    band = (9, {"quad": arc, "text": "BARTIN VALİLİĞİ", "kind": "hand", "use": "yes", "#note": "by hand"})
    # a letter box in the band at 200 degrees: centre (0.5 + 0.29 sin 200, 0.5 - 0.29 cos 200)
    letter = (7, {"quad": "0.38 0.74 0.42 0.74 0.42 0.78 0.38 0.78", "text": "BARTIN", "kind": "hand",
                  "use": "no", "#note": "detected 2026-09-29; turned off"})   # not replaced: the geometry decides
    found = maskcheck.table_findings("TUR.13_1", "TUR.13_1-e1.png", "f", "s", [letter, band], forms)
    assert [(f.where, f.lines) for f in found] == [(maskcheck.PAINTED_INSIDE, (7, 9))]
    # the same box in the middle of the disc is inside the arc's bounding box and not in the arc
    middle = (7, {**letter[1], "quad": "0.40 0.60 0.44 0.60 0.44 0.64 0.40 0.64"})
    found = maskcheck.table_findings("TUR.13_1", "TUR.13_1-e1.png", "f", "s", [middle, band], forms)
    assert [f.where for f in found] == [maskcheck.UNPAINTED]
    # where() places a reading in the band on the arc, and one in the middle nowhere
    shape = textmask.parse_quad(arc)
    assert maskcheck.covered((0.38, 0.74, 0.42, 0.74, 0.42, 0.78, 0.38, 0.78), shape) == 1.0
    assert maskcheck.covered((0.40, 0.60, 0.44, 0.60, 0.44, 0.64, 0.40, 0.64), shape) == 0.0
    assert maskcheck.where((0.38, 0.74, 0.42, 0.74, 0.42, 0.78, 0.38, 0.78), [band])[0] == maskcheck.PAINTED


def test_a_letter_box_whose_middle_a_band_covers_is_painted_inside():
    """A band hugging the letters covers a letter box's middle and not its margin: Turkey's
    bands covered 0.51-0.80 of the letter boxes they replaced. The middle decides."""
    forms = maskcheck.name_forms(["Bartın"], vocab())
    letter = (7, {"quad": "0.30 0.40 0.36 0.40 0.36 0.46 0.30 0.46", "text": "BARTIN", "kind": "hand", "use": "no",
                  "#note": f"drawn by hand; {maskcheck.SUPERSEDED}"})
    hug = (8, {"quad": "0.20 0.41 0.45 0.41 0.45 0.45 0.20 0.45", "text": "BARTIN", "kind": "hand", "use": "yes",
               "#note": "a band's box"})
    from src.textmask import parse_quad
    assert 0.6 < maskcheck.covered_by(parse_quad(letter[1]["quad"]), [parse_quad(hug[1]["quad"])]) < 0.7
    found = maskcheck.table_findings("TUR.13_1", "TUR.13_1-e1.png", "f", "s", [letter, hug], forms)
    assert [(f.where, f.lines) for f in found] == [(maskcheck.PAINTED_INSIDE, (7, 8))]


def test_a_finding_names_the_name_less_the_type_word_its_native_form_carries():
    """The native name carries the type word, so the forms hold the name with it and without it; the
    finding names the one without, which is what `maskpropose` cuts the line to - not "0.00-1.00 of the
    line", which would paint จังหวัด on Phuket's seal and STATE beside UNITY."""
    fold = maskcheck.fold_tight
    forms = maskcheck.name_forms(["Phuket Province", "จังหวัดภูเก็ต"], None, (frozenset({fold("จังหวัด")}), frozenset()))
    assert fold("จังหวัดภูเก็ต") in forms and fold("ภูเก็ต") in forms
    assert maskcheck.match("จังหวัดภูเก็ต", forms) == (fold("ภูเก็ต"), "spells")
    assert maskcheck.innermost(forms) == tuple(sorted({fold("ภูเก็ต"), "phuketprovince"}))
    vocab = english.vocabulary(notedata.load_types(datasets.resolve("assets/notes/types.tsv")))
    latin = maskcheck.name_forms(["Unity State"], vocab)
    assert latin == ("unity", "unitystate")
    assert maskcheck.match("UNITY STATE", latin) == ("unity", "spells")
    assert maskcheck.match("KERICHO", ("kericho", "kerichocounty")) == ("kericho", "spells")
    assert maskcheck.innermost_in("abcd", ("abcd",)) == "abcd"


def test_a_line_holding_the_type_word_and_the_name_is_narrowed_to_the_name():
    fold = maskcheck.fold_tight
    line = "UNITY STATE"
    spans = [(c, i / len(line), (i + 1) / len(line)) for i, c in enumerate(line)]
    a, b = maskcheck.narrow_to(("unity", "unitystate"), spans)
    assert a == 0.0 and round(b, 3) == round(5 / 11, 3)
    thai = [(c, i / 7, (i + 1) / 7) for i, c in enumerate(["จั", "ง", "ห", "วั", "ด", "ภู", "เก็ต"])]
    a, b = maskcheck.narrow_to((fold("จังหวัดภูเก็ต"), fold("ภูเก็ต")), thai)
    assert round(a, 3) == round(5 / 7, 3) and b == 1.0


def test_a_reading_cut_short_by_a_tile_still_resembles_the_name():
    """The tiles read `MANGIL` off Mangilao's ring and `LOFMERIZOR` around it: a reading shorter than
    the name is compared too, or the check would pass a ring naming the card."""
    assert maskcheck.match("MANGIL", ("mangilao",)) == ("mangilao", "resembles")
    assert maskcheck.match("MANG", ("mangilao",)) is None              # under two thirds of it
    assert maskcheck.match("SANTA", ("santamaria",)) is None
    assert maskcheck.match("EDEDO", ("dededo",)) is None               # a short name is never matched loosely


def test_initials_written_with_the_type_words_count_from_four_letters():
    """Greater Pibor's seal writes `GPAA`, Central Ethiopia's `CERS`."""
    vocab = english.vocabulary(notedata.load_types(datasets.resolve("assets/notes/types.tsv")))
    assert "gpaa" in maskcheck.initials(["Greater Pibor Administrative Area"], vocab)
    assert "cers" in maskcheck.initials(["Central Ethiopia Regional State"], vocab)
    assert maskcheck.initials(["Moscow Oblast"], vocab) == ()        # `MO` read off a curl stays out
    forms = maskcheck.name_forms(["Greater Pibor Administrative Area"], vocab)
    assert maskcheck.match("GPAA", forms, (), (), maskcheck.initials(["Greater Pibor Administrative Area"], vocab)) \
        == ("gpaa", "initials")


def test_a_type_word_read_alone_does_not_resemble_the_name_it_ends():
    """The short-reading comparison must not match `GOVERNORATE` to `basragovernorate`."""
    forms = ("basra", "basragovernorate")
    assert maskcheck.match("GOVERNORATE", forms) is None
    assert maskcheck.match("MANGIL", ("mangilao",)) == ("mangilao", "resembles")
    assert maskcheck.match("GILAO", ("mangilao",)) is None              # under two thirds


def test_a_short_reading_must_be_close_to_the_names_beginning_or_end():
    assert maskcheck.match("LIBER", ("alberta",)) is None          # Alberta's motto `Fortis et liber`
    assert maskcheck.match("HAKKAR", ("hakkari",)) == ("hakkari", "resembles")


def test_a_native_type_word_read_alone_does_not_resemble_the_name():
    assert maskcheck.match("특별자치시", ("sejongcity", "세종특별자치시")) is None
    assert maskcheck.match("ةظفاحم", ("qena", "qenagovernorate", "محافظةقنا")) is None


def test_a_replaced_chain_box_on_the_type_word_counts_as_painted():
    """A hand chain over `จังหวัดสุรินท์` replaced by a band over the name alone;
    the chain's boxes on the type word record the whole line, yet the name is painted."""
    fold = maskcheck.fold_tight
    forms = (fold("จังหวัดสุรินทร์"), fold("สุรินทร์"))
    box = {"quad": "0.2400 0.7900 0.2800 0.7900 0.2800 0.8300 0.2400 0.8300", "text": "จังหวัดสุรินทร์", "use": "no",
           "#note": "drawn by hand 2026-09-26; superseded by a later ruling: replaced by the band"}
    band = {"quad": "band  0.4900 0.9000 0.0400  0.6000 0.8800 0.0400", "text": "สุรินทร์", "use": "yes",
            "#note": "drawn by hand 2026-10-05"}
    found = maskcheck.table_findings("TH-32", "TH-32-e1.png", "x.svg", "s", [(2, box), (3, band)], forms)
    assert [f.where for f in found] == [maskcheck.PAINTED_INSIDE] and 3 in found[0].lines
    box["#note"] = "detected 2026-09-14"                                  # not replaced: still unpainted
    found = maskcheck.table_findings("TH-32", "TH-32-e1.png", "x.svg", "s", [(2, box), (3, band)], forms)
    assert [f.where for f in found] == [maskcheck.UNPAINTED]
    box["#note"] = "drawn by hand; superseded by a later ruling"
    band["use"] = "no"                                                    # nothing painted names it
    found = maskcheck.table_findings("TH-32", "TH-32-e1.png", "x.svg", "s", [(2, box), (3, band)], forms)
    assert [f.where for f in found] != [maskcheck.PAINTED_INSIDE]


def test_a_replaced_box_recording_the_name_alone_takes_its_replacements_state():
    """2026-10-18: Kratovo's chain box lay over the date `1213` and recorded `КРАТОВО` alone; a band
    over the name replaced the chain. A box replaced for being in the wrong place is the one its
    replacement does not cover - it is painted by the replacement all the same."""
    forms = maskcheck.name_forms(["Kratovo", "Кратово"], vocab())
    box = (16438, {"quad": "0.4139 0.8027 0.5861 0.8027 0.5861 0.8496 0.4139 0.8496", "text": "КРАТОВО",
                   "kind": "hand", "use": "no",
                   "#note": "drawn by hand 2026-09-25; superseded by a later ruling: replaced by a row drawn by hand"})
    band = (19127, {"quad": "band 0.215 0.812 0.031  0.490 0.761 0.030  0.812 0.810 0.030", "text": "КРАТОВО",
                    "kind": "exact", "use": "yes", "#note": "drawn by hand 2026-10-02: the name on the scroll"})
    found = maskcheck.table_findings("MKD.37_1", "MKD.37_1-e1.png", "f", "s", [box, band], forms)
    assert [(f.where, f.lines) for f in found] == [(maskcheck.PAINTED_INSIDE, (16438, 19127))]
    # Kruševo: the replacement was itself turned off by a later ruling by hand (the SVG's name line is
    # redacted) - the replaced row is as ruled as it is.
    off = (19130, {**band[1], "quad": "0.366 0.790 0.596 0.790 0.596 0.808 0.366 0.808", "use": "no",
                   "#note": "drawn by hand 2026-10-02; turned off by hand 2026-10-05: redact_text drops the line"})
    found = maskcheck.table_findings("MKD.37_1", "MKD.37_1-e1.png", "f", "s", [box, off], forms)
    assert [f.where for f in found if f.lines[0] == 16438] == [maskcheck.RULED]
    # Not replaced, nothing changes: still unpainted.
    plain = (16438, {**box[1], "#note": "detected 2026-09-14"})
    found = maskcheck.table_findings("MKD.37_1", "MKD.37_1-e1.png", "f", "s", [plain, band], forms)
    assert [f.where for f in found] == [maskcheck.UNPAINTED]


def test_a_not_the_name_box_rules_once_a_person_confirms_it():
    """A box turned off as not the name is a claim the check tests; Limerick's motto verb
    `Cuimhnigh` resembles the card's `Luimnigh`, and once Jens Nordmark (@nordmarj) confirmed it is not
    the name (2026-10-18) the row rules."""
    fold = maskcheck.fold_tight     # the forms the check builds, Ireland's `Contae` affix taken off
    forms = (fold("Contae Luimnigh"), fold("Luimnigh"), fold("Limerick"), fold("County Limerick"))
    claim = ("detected 2026-09-25; unpainted: a motto or other lettering, not the name - "
             f"{maskcheck.NOT_THE_NAME}; carried out by hand 2026-09-27 by an agent")
    row = {"quad": "0.0220 0.8691 0.3599 0.9004 0.3489 0.9609 0.0110 0.9277", "text": "Cuimhnigh",
           "kind": "detected", "use": "no", "#note": claim}
    found = maskcheck.table_findings("IRL.13_1", "IRL.13_1-e1.png", "f", "s", [(12835, row)], forms)
    assert [f.where for f in found] == [maskcheck.UNPAINTED]
    row["#note"] = claim + f"; {maskcheck.CONFIRMED_NOT_THE_NAME} by hand, ruled 2026-10-18"
    found = maskcheck.table_findings("IRL.13_1", "IRL.13_1-e1.png", "f", "s", [(12835, row)], forms)
    assert [f.where for f in found] == [maskcheck.RULED]


def test_native_type_endings_are_folded_as_the_names_they_end():
    """2026-10-18: `fold_tight` takes Hangul apart into jamo and drops Myanmar's vowel signs, so the
    endings are compared folded - else `광역시` would never end a folded Korean name - and Myanmar's type
    words, each on fewer than half its names, are endings too."""
    fold = maskcheck.fold_tight
    assert fold("부산") in maskcheck.name_forms(["부산광역시"])
    assert fold("경기") in maskcheck.name_forms(["경기도"])
    assert fold("ပဲခူး") in maskcheck.name_forms(["ပဲခူးတိုင်းဒေသကြီး"])
    assert fold("ရခိုင်") in maskcheck.name_forms(["ရခိုင်ပြည်နယ်"])
    assert "臺北" in maskcheck.name_forms(["臺北市"])


def test_initials_painted_letter_by_letter_are_painted_inside():
    """North Carolina's `N★C` line is turned off and its N and C painted by two boxes of their own,
    the star between kept as design (2026-10-07): neither box reads the name, together they
    spell every letter of the line."""
    nc = maskcheck.initials(["North Carolina"])
    forms = maskcheck.name_forms(["North Carolina"], vocab())
    line = (15637, {"quad": "0.0293 0.4280 0.3147 0.4280 0.3147 0.5960 0.0293 0.5960", "text": "N★C",
                    "score": "0.96", "kind": "detected", "use": "no",
                    "#note": "superseded by a later ruling: replaced by a row drawn by hand - two boxes over N and C"})
    n = (18991, {"quad": "0.030 0.428 0.104 0.428 0.104 0.596 0.030 0.596", "text": "N", "kind": "hand", "use": "yes",
                 "#note": "drawn by hand: the initial N alone"})
    c = (18992, {"quad": "0.234 0.428 0.312 0.428 0.312 0.596 0.234 0.596", "text": "C", "kind": "hand", "use": "yes",
                 "#note": "drawn by hand: the initial C alone"})
    found = maskcheck.table_findings("US-NC", "US-NC-f1.png", "f", "s", [line, c, n], forms, abbreviations=nc)
    assert [(f.where, f.lines) for f in found] == [(maskcheck.PAINTED_INSIDE, (15637, 18991, 18992))]
    # One letter painted is not the name painted.
    alone = maskcheck.table_findings("US-NC", "US-NC-f1.png", "f", "s", [line, n], forms, abbreviations=nc)
    assert [f.where for f in alone] == [maskcheck.UNPAINTED]


def test_a_chain_box_labelled_with_the_whole_name_is_not_a_reading_of_its_box():
    """Tokat's letter boxes each carry `TOKAT`, and the picture's masks were recreated over them;
    Kitui's chain boxes on a giraffe's head carry the chain's reading. A label is not a reading of
    the box (ruled 2026-10-07 by Jens Nordmark (@nordmarj)): the table check passes over it."""
    forms = maskcheck.name_forms(["Tokat"], vocab())
    letter = (17739, {"quad": "0.6081 0.2150 0.6288 0.2150 0.6288 0.2487 0.6081 0.2487", "text": "TOKAT",
                      "kind": "hand", "use": "no",
                      "#note": "drawn by hand 2026-09-27 by an agent: one letter of the card's own name; superseded "
                               f"by a later ruling: the picture's {maskcheck.RECREATED} (2026-10-02)"})
    assert maskcheck.table_findings("TUR.74_1", "TUR.74_1-e1.png", "f", "s", [letter], forms) == []
    giraffe = (4725, {"quad": "0.2429 0.1680 0.2657 0.1680 0.2657 0.1836 0.2429 0.1836", "text": "ERNMENT OF KITUI CO",
                      "kind": "hand", "use": "no",
                      "#note": "drawn by hand 2026-09-26 by an agent, box 27 of 32 over 'ERNMENT OF KITUI CO'; "
                               f"turned off by hand: a giraffe's head - {maskcheck.NOT_THE_NAME}"})
    assert maskcheck.table_findings("KE-18", "KE-18-e1.png", "f", "s", [giraffe],
                                    maskcheck.name_forms(["Kitui"], vocab())) == []
    # A turned-off box that read the name itself is still a finding.
    read = (1, {**letter[1], "#note": "detected 2026-09-27; turned off"})
    assert [f.where for f in maskcheck.table_findings("TUR.74_1", "a", "f", "s", [read], forms)] == [maskcheck.UNPAINTED]
