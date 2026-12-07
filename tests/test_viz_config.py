import pandas as pd

from nadi import viz
from nadi.config import deep_merge


def test_palette_is_fixed_order_and_capped():
    cols = viz.fixed_colors(list("abcdefghij"))
    assert len(cols) == viz.MAX_SERIES and cols["a"] == viz.CATEGORICAL["light"][0]
    assert viz.fixed_colors(["x"], "dark")["x"] == viz.CATEGORICAL["dark"][0]


def test_line_chart_legend_and_labels():
    df = pd.DataFrame({"t": [1, 2, 1, 2], "v": [1.0, 2.0, 3.0, 4.0], "s": ["A", "A", "B", "B"]})
    fig = viz.line_chart(df, "t", "v", "s")
    assert fig.layout.showlegend is True
    assert {a.text for a in fig.layout.annotations} == {"A", "B"}  # direct end labels for ≤ 4 series
    single = viz.line_chart(df[df["s"] == "A"], "t", "v")
    assert single.layout.showlegend is False
    assert all(tr.line.width == 2 for tr in fig.data if tr.mode == "lines")


def test_status_map_never_relies_on_colour_alone():
    df = pd.DataFrame({"region_id": [11, 12, 13], "level": [0, 1, 3]})
    fig = viz.status_map(df)
    assert [tr.name for tr in fig.data] == ["Normal", "Waspada", "Awas"]
    assert len({tr.marker.symbol for tr in fig.data}) == 3


def test_deep_merge_keeps_unrelated_keys():
    base = {"a": {"x": 1, "y": 2}, "b": 3}
    assert deep_merge(base, {"a": {"y": 5}}) == {"a": {"x": 1, "y": 5}, "b": 3}
    assert base["a"]["y"] == 2
