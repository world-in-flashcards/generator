"""Natural Earth's lake an added lake replaces (ruled 2026-11-08 by Jens Nordmark (@nordmarj): "Overture's replaces
NE's"): chosen by the share inside the added lake's polygons alone, keyed only on the cards that draw one, and drawn
as land outside Overture's polygon, the row's own part of the lake put back without a seam or a second border.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import shapely
from shapely.geometry import box

from src import datastamp, engine, prepared

ADDED = [box(0.0, 0.0, 1.0, 1.0)]


def test_a_lake_mostly_outside_is_another_lake():
    full = [box(0.7, 0.0, 1.7, 1.0),        # 30% inside: Natural Earth's misplaced copy
            box(0.8, 0.0, 1.8, 1.0),        # 20% inside: a lake beside it (Pyhäjärvi beside Keurusselkä)
            box(0.2, 0.2, 0.4, 0.4),        # wholly inside (Lake Rukwa)
            box(5.0, 5.0, 6.0, 6.0)]        # not meeting it
    assert [li for li, _ in prepared.replaced_lakes(full, ADDED)] == [0, 2]
    shares = {li: share for li, share, _ in prepared.lake_shares(full, ADDED)}
    assert set(shares) == {0, 1, 2}
    assert abs(shares[0] - 0.3) < 0.01 and abs(shares[1] - 0.2) < 0.01 and shares[2] > 0.999
    assert prepared.LAKE_REPLACED_MIN_SHARE == 0.25
    assert prepared.replaced_lakes(full, []) == []


def _store(full, rows):
    frame = SimpleNamespace(geometry=SimpleNamespace(values=list(full)))
    return SimpleNamespace(
        lakes=lambda: frame,
        added_lakes={lake: {"_cards": set(cards)} for lake, (cards, _) in rows.items()},
        added_lake=lambda lake: SimpleNamespace(geometry=SimpleNamespace(values=list(rows[lake][1]))))


def test_only_the_cards_that_draw_a_replaced_lake_carry_the_component():
    full = [box(0.7, 0.0, 1.7, 1.0), box(10.8, 0.0, 11.8, 1.0)]
    store = _store(full, {"Abaya": ({"ETH", "ET-SI"}, ADDED),
                          "Keurusselkä": ({"FI-08"}, [box(10.0, 0.0, 11.0, 1.0)])})
    assert set(datastamp.replaced_lakes(store, "ET-SI")) == {"Abaya"}
    assert datastamp.replaced_lakes(store, "FI-08") == {}        # listed, replaces nothing: key unchanged
    assert datastamp.replaced_lakes(store, "KEN") == {}          # unlisted
    a = datastamp.lake_replaced_component(store, "ET-SI")
    assert a == datastamp.lake_replaced_component(store, "ETH")
    assert "lake_replaced" in prepared.MAP_PARTS and "lake_replaced" not in prepared.SUPPLY_PARTS


def _card(replaced, pieces, holders=None):
    card = object.__new__(engine.Card)
    card._replaced = frozenset(replaced)
    card._pieces = {}
    view = SimpleNamespace(kind="main", crs="X", extent=(0.0, 0.0, 100.0, 100.0), mpp=1.0)
    card._view_pieces = {(view.kind, view.crs, view.extent, k, True): p for k, p in pieces.items()}
    card._sibling_holders = lambda row: (holders or {}).get(row, [])
    return card, view


def test_a_card_that_replaces_nothing_draws_its_rows_unchanged():
    card, view = _card([], {})
    polys, rows, keys = np.asarray([box(0, 0, 10, 10)], dtype=object), np.zeros(1, dtype=np.int64), [("world", 0)]
    out = card.fill_back(view, polys, rows, keys)
    assert out[0] is polys and out[1] is rows and out[2] is keys


def test_the_lake_under_a_row_becomes_its_land_with_no_seam():
    lake = box(40, 40, 60, 60)
    row = box(0, 0, 100, 100).difference(lake)                       # the store punched it
    card, view = _card([7], {("world", 3): lake})
    polys, rows, keys = card.fill_back(view, np.asarray([row, box(200, 0, 210, 10)], dtype=object),
                                       np.asarray([3, 3], dtype=np.int64), [("world", 3), ("world", 3)])
    assert len(polys) == 2 and list(rows) == [3, 3] and keys == [("world", 3)] * 2
    filled = polys[0]
    assert len(filled.interiors) == 0 and abs(filled.area - 100 * 100) < 1e-6
    assert polys[1].equals(box(200, 0, 210, 10))


def test_a_border_through_the_lake_stays_one_line():
    left, right = box(30, 40, 50, 60), box(50, 40, 70, 60)         # each sibling's share of the lake
    a = box(0, 0, 50, 100).difference(left)
    b = box(50, 0, 100, 100).difference(right)
    card, view = _card([7], {("siblings", 0): left, ("siblings", 1): right}, {0: [1], 1: [0]})
    polys, rows, _ = card.fill_back(view, np.asarray([a, b], dtype=object), np.asarray([0, 1], dtype=np.int64),
                                    [("siblings", 0), ("siblings", 1)])
    pa = shapely.union_all([p for p, r in zip(polys, rows) if r == 0])
    pb = shapely.union_all([p for p, r in zip(polys, rows) if r == 1])
    assert pa.intersection(right).area < 1e-9 and pb.intersection(left).area < 1e-9
    assert pa.covers(left) and pb.covers(right)
    # the grown shore reaches past the border only by the overlap, at the two points the border meets the shore
    assert pa.difference(box(0, 0, 50, 100)).area <= 2 * 3.2 * prepared.LAKE_FILL_OVERLAP_PX ** 2
