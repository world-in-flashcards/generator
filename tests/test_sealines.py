"""The credit for the sea-zone borders: a card whose map shows one names the Flanders Marine Institute (ruled 2026-12-30)."""

from types import SimpleNamespace

import pytest

from src import sealines
from src.config import RunConfig

EDGE = "#9fb8c4"


def drawn(*groups: str, box: str = '<rect x="0" y="0" width="100" height="80"/>') -> str:
    """A map as the renderer writes it: one panel clipped to its box, drawn at a tenth."""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80"><defs><clipPath id="c0">' + box
            + '</clipPath></defs><g clip-path="url(#c0)"><g transform="scale(0.1)">' + "".join(groups) + "</g></g></svg>")


def border(d: str, colour: str = EDGE) -> str:
    return f'<g fill="none" stroke="{colour}" stroke-width="6.6667" stroke-opacity="0.9"><path d="{d}"/></g>'


LAND = '<g fill="#dcdcdc" stroke="#a8a8a8" stroke-width="7.3333"><path d="m10 10 500 0 0 500z"/></g>'
LINE = border("m100 100 300 200-50 40")
# One zone fills the map: the edge of the sea that was read runs 3.5 pixels outside the box.
EDGE_OF_THE_SEA = border("m-35 835 0-870 1070 0 0 870-1070 0")


def reader(**over) -> sealines.Reader:
    return sealines.Reader(SimpleNamespace(**{"spec": SimpleNamespace(eez_border_edge=EDGE), "eez_path": "eez.zip",
                                              "eez_borders": True, **over}))


def test_a_map_with_a_line_shows_one_and_a_map_without_shows_none():
    assert sealines.in_svg(drawn(LAND, LINE), EDGE)
    assert not sealines.in_svg(drawn(LAND), EDGE)


def test_only_a_stroke_in_the_borders_own_colour_is_a_border():
    reef = '<g fill="#9fb8c4" stroke="#8aa5b3"><path d="m100 100 300 200-50 40z"/></g>'
    assert not sealines.in_svg(drawn(LAND, reef), EDGE)
    assert sealines.in_svg(drawn(border("m100 100 300 200", "#9FB8C4")), EDGE)


def test_a_line_outside_the_maps_box_is_not_on_the_map():
    assert not sealines.in_svg(drawn(LAND, EDGE_OF_THE_SEA), EDGE)
    assert sealines.in_svg(drawn(LAND, EDGE_OF_THE_SEA, LINE), EDGE)


def test_a_line_whose_ends_are_both_outside_may_cross_the_box():
    assert sealines.in_svg(drawn(border("m-35 400 1100 0")), EDGE)
    assert not sealines.in_svg(drawn(border("m-135 50 300-200")), EDGE)


def test_every_way_the_maps_write_a_line_is_read():
    for d in ("M100 100L400 300", "m100 100h300", "M1200 100V400H900", "m1200 100 0 300-300 0z", "m99.5 100-.5.5"):
        assert sealines.in_svg(drawn(border(d)), EDGE), d


def test_a_curve_is_an_error_not_a_map_without_a_line():
    with pytest.raises(ValueError, match="command 'c'"):
        sealines.in_svg(drawn(border("m1200 100c1 1 2 2 3 3")), EDGE)


def test_a_card_is_read_on_every_map_it_shows(tmp_path):
    base, overlay, tap = (tmp_path / n for n in ("XX-b1.svg", "XX-1-o.svg", "XX-q.svg"))
    base.write_text(drawn(LAND), encoding="utf-8")
    overlay.write_text(drawn(LAND), encoding="utf-8")
    tap.write_text(drawn(LAND, LINE), encoding="utf-8")
    assert not reader().shown([base, overlay])
    assert reader().shown([base, overlay, tap])


def test_a_run_without_the_borders_credits_none_and_a_raster_map_is_credited_where_they_are_on(tmp_path):
    png = tmp_path / "XX-m.png"
    assert reader().shown([png])
    assert not reader(eez_borders=False).shown([png]) and not reader(eez_path=None).shown([png])


def test_the_colour_read_is_the_colour_drawn_and_no_other_line_has_it():
    spec = RunConfig().spec
    strokes = {k: v for k, v in vars(spec).items() if k.endswith("_edge") and isinstance(v, str)}
    assert strokes["eez_border_edge"] == EDGE
    assert [k for k, v in strokes.items() if v.lower() == EDGE] == ["eez_border_edge"]
