from itertools import pairwise

import pytest

from pipeline.interchanges import interchanges, link, metres, nearest_path

ANDHERI, METRO = (19.119698, 72.84642), (19.12056, 72.84884)


@pytest.mark.parametrize("minutes", [4, 6, 20])
def test_a_link_is_as_long_as_the_walk_takes(minutes):
    points = link(ANDHERI, METRO, minutes)
    assert (points[0], points[-1]) == (ANDHERI, pytest.approx(METRO))
    length = sum(metres(a, b) for a, b in pairwise(points))
    assert length / 80 == pytest.approx(minutes, rel=0.01)


def test_a_walk_faster_than_a_straight_line_is_refused():
    with pytest.raises(ValueError, match="can't be walked"):
        link(ANDHERI, METRO, 3)


def test_stations_join_a_path_that_leads_somewhere():
    def way(*refs, **tags):
        nodes = "".join(f'<nd ref="{r}"/>' for r in refs)
        kinds = "".join(f'<tag k="{k}" v="{v}"/>' for k, v in tags.items())
        return f"<way>{nodes}{kinds}</way>"

    nodes = "".join(f'<node id="{i}" lat="19.0" lon="{72 + i / 1000}"/>' for i in range(1, 9))
    ways = [
        way(1, 2, highway="footway"),  # closest, but goes nowhere
        way(3, 4, highway="motorway"),
        way(5, 6, 7, highway="residential"),
        way(7, 8, highway="steps"),
    ]
    assert nearest_path(f"<osm>{nodes}{''.join(ways)}</osm>", (19.0, 72.001)) == "5"


def test_every_listed_interchange_can_be_used():
    for row in interchanges():
        assert 1 < row["minutes"] < 15
        assert row["source"] in ("map", "walked")
