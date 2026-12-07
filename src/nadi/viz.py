"""Chart style shared by the dashboard and the notebooks (Plotly).

Colour rules (validated reference palette, light and dark modes):

* categorical slots in a fixed order, never cycled; a series keeps its colour when others
  are added or removed (callers pass an entity → colour mapping);
* one-hue blue ramp for magnitude; low values recede toward the surface in both modes;
* blue↔red for polarity (e.g. net transmitter vs receiver);
* status colours only for alert levels, always with a shape and a label;
* 2px lines, a legend for two or more series, direct end labels for up to four,
  no dual axes, recessive solid gridlines, text in the text inks.

Every function takes ``mode="light" | "dark"``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from .reference import NATIONAL_REGION_ID, REGIONS

CATEGORICAL = {
    "light": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
    "dark": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
}
CHROME = {
    "light": {"surface": "#ffffff", "ink": "#191919", "ink2": "#666666", "grid": "#e7e7e7", "base": "#c2c2c2",
              "land": "#f5f5f5", "mid": "#efefef"},
    "dark": {"surface": "#191919", "ink": "#efefef", "ink2": "#9c9c9c", "grid": "#303030", "base": "#474747",
             "land": "#222222", "mid": "#383838"},
}
SEQUENTIAL = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
POLARITY = {"light": {"pos": "#257de0", "neg": "#ec4647"}, "dark": {"pos": "#338ced", "neg": "#eb6263"}}

STATUS_NAMES = {0: "Normal", 1: "Waspada", 2: "Siaga", 3: "Awas"}
STATUS_COLORS = {0: "#0aac23", 1: "#fbb315", 2: "#f18a59", 3: "#dc3c3d"}
STATUS_GLYPHS = {0: "●", 1: "▲", 2: "◆", 3: "✖"}
STATUS_SYMBOLS = {0: "circle", 1: "triangle-up", 2: "diamond", 3: "x"}

MAX_SERIES = 8
PLOT_CONFIG = {"displaylogo": False, "scrollZoom": False, "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d"]}


def status_label(level: int) -> str:
    level = int(level)
    return f"{STATUS_GLYPHS[level]} {STATUS_NAMES[level]}"


def fixed_colors(order: list, mode: str = "light") -> dict:
    """Colours by position in a canonical order (fixed sets such as models or years); at most 8."""
    pal = CATEGORICAL[mode]
    return {e: pal[i] for i, e in enumerate(list(order)[:MAX_SERIES])}


def seq_scale(mode: str = "light") -> list:
    """Plotly colourscale for magnitude: low values recede toward the surface (light on light, dark on dark)."""
    ramp = SEQUENTIAL if mode == "light" else SEQUENTIAL[::-1]
    return [[i / (len(ramp) - 1), h] for i, h in enumerate(ramp)]


def rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def style(fig: go.Figure, *, mode: str = "light", height: int = 380, title: str | None = None,
          y_title: str | None = None, x_title: str | None = None, hovermode: str | bool = "x unified",
          legend: bool = True, right_margin: int = 16) -> go.Figure:
    c = CHROME[mode]
    fig.update_layout(
        template="none",
        height=height,
        title=dict(text=title, x=0, xanchor="left", font=dict(size=15, color=c["ink"])) if title else None,
        paper_bgcolor=c["surface"], plot_bgcolor=c["surface"],
        font=dict(family="Inter, 'Source Sans Pro', system-ui, sans-serif", size=13, color=c["ink"]),
        margin=dict(l=8, r=right_margin, t=56 if title else 24, b=8),
        hovermode=hovermode,
        hoverlabel=dict(bgcolor=c["surface"], bordercolor=c["base"], font=dict(color=c["ink"])),
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="left", x=0, title_text="",
                    font=dict(color=c["ink"]), bgcolor="rgba(0,0,0,0)"),
        separators=",.",
        colorway=CATEGORICAL[mode],
        barcornerradius=4,
    )
    fig.update_xaxes(showgrid=False, zeroline=False, showline=True, linecolor=c["base"], ticks="outside",
                     tickcolor=c["base"], tickfont=dict(color=c["ink2"]), title=dict(text=x_title, font=dict(color=c["ink2"])),
                     automargin=True)
    fig.update_yaxes(showgrid=True, gridcolor=c["grid"], griddash="solid", gridwidth=1, zeroline=False,
                     showline=False, tickfont=dict(color=c["ink2"]), title=dict(text=y_title, font=dict(color=c["ink2"])),
                     automargin=True)
    return fig


def line_chart(df: pd.DataFrame, x: str, y: str, series: str | None = None, *, colors: dict | None = None,
               mode: str = "light", title: str | None = None, y_title: str | None = "Rp/kg", height: int = 400,
               hover_fmt: str = ",.0f", direct_labels: bool = True, ref_y: float | None = None,
               ref_label: str | None = None) -> go.Figure:
    """One line per series (2px), legend for ≥2 series, direct end labels for ≤4.

    ``colors`` maps series value → colour; without it, series get slots in order of appearance.
    """
    fig = go.Figure()
    c = CHROME[mode]
    groups = [(None, df)] if series is None else [(k, g) for k, g in df.groupby(series, sort=False, observed=True)]
    if series is not None and colors is None:
        colors = fixed_colors([k for k, _ in groups], mode)
    labels = []
    for name, g in groups:
        g = g.sort_values(x)
        color = (colors or {}).get(name, CATEGORICAL[mode][0])
        fig.add_trace(go.Scatter(
            x=g[x], y=g[y], mode="lines", name=str(name) if name is not None else y,
            line=dict(color=color, width=2),
            hovertemplate=f"%{{y:{hover_fmt}}}<extra>{name if name is not None else ''}</extra>",
        ))
        if len(g):
            labels.append((name, g[x].iloc[-1], g[y].iloc[-1], color))
    n = len(groups)
    use_labels = direct_labels and series is not None and 2 <= n <= 4
    if use_labels:
        for name, lx, ly, color in labels:
            fig.add_trace(go.Scatter(x=[lx], y=[ly], mode="markers", showlegend=False, hoverinfo="skip",
                                     marker=dict(color=color, size=8, line=dict(color=c["surface"], width=2))))
            fig.add_annotation(x=lx, y=ly, text=str(name), showarrow=False, xanchor="left", xshift=8,
                               font=dict(color=c["ink"], size=12))
    if ref_y is not None:
        fig.add_hline(y=ref_y, line=dict(color=c["base"], width=1),
                      annotation=dict(text=ref_label or "", font=dict(color=c["ink2"], size=12)),
                      annotation_position="top left")
    style(fig, mode=mode, height=height, title=title, y_title=y_title, legend=series is not None and n >= 2,
          right_margin=130 if use_labels else 16)
    if hover_fmt == ",.0f":
        fig.update_yaxes(tickformat=",.0f")
    return fig


def bar_chart(df: pd.DataFrame, category: str, value: str, *, mode: str = "light", title: str | None = None,
              x_title: str | None = None, color: str | None = None, colors: list | None = None, fmt: str = ",.0f",
              ref_x: float | None = None, ref_label: str | None = None, height: int | None = None,
              text_fmt=None) -> go.Figure:
    """Horizontal ranking bars from zero (largest on top), single hue unless ``colors`` gives one per bar."""
    c = CHROME[mode]
    d = df.sort_values(value, ascending=True)
    if colors is not None:
        colors = list(pd.Series(colors, index=df.index).loc[d.index])
    fig = go.Figure(go.Bar(
        x=d[value], y=d[category], orientation="h",
        marker=dict(color=colors if colors is not None else (color or CATEGORICAL[mode][0]), line=dict(width=0)),
        hovertemplate=f"%{{y}}: %{{x:{fmt}}}<extra></extra>",
        text=[text_fmt(v) for v in d[value]] if text_fmt else None, textposition="outside",
        textfont=dict(color=c["ink"], size=11), cliponaxis=False,
    ))
    if ref_x is not None:
        fig.add_vline(x=ref_x, line=dict(color=c["ink2"], width=1),
                      annotation=dict(text=ref_label or "", font=dict(color=c["ink2"], size=12)),
                      annotation_position="top")
    style(fig, mode=mode, height=height or max(260, 22 * len(d) + 80), title=title, x_title=x_title,
          hovermode="closest", legend=False, right_margin=60 if text_fmt else 16)
    fig.update_layout(bargap=0.25)
    fig.update_xaxes(showgrid=True, gridcolor=c["grid"], showline=False)
    fig.update_yaxes(showgrid=False, showline=True, linecolor=c["base"])
    return fig


def dot_chart(df: pd.DataFrame, category: str, value: str, *, mode: str = "light", title: str | None = None,
              x_title: str | None = None, fmt: str = ",.0f", ref_x: float | None = None, ref_label: str | None = None,
              height: int | None = None) -> go.Figure:
    """Ranked dot plot (largest on top) for levels whose differences matter more than their distance
    from zero, e.g. prices across provinces; the axis does not start at zero."""
    c = CHROME[mode]
    d = df.sort_values(value, ascending=True)
    fig = go.Figure(go.Scatter(
        x=d[value], y=d[category], mode="markers",
        marker=dict(color=CATEGORICAL[mode][0], size=10, line=dict(color=c["surface"], width=2)),
        hovertemplate=f"%{{y}}: %{{x:{fmt}}}<extra></extra>",
    ))
    if ref_x is not None:
        fig.add_vline(x=ref_x, line=dict(color=c["ink2"], width=1),
                      annotation=dict(text=ref_label or "", font=dict(color=c["ink2"], size=12)),
                      annotation_position="top")
    style(fig, mode=mode, height=height or max(260, 20 * len(d) + 90), title=title, x_title=x_title,
          hovermode="closest", legend=False)
    fig.update_xaxes(showgrid=True, gridcolor=c["grid"], showline=False, tickformat=fmt)
    fig.update_yaxes(showgrid=True, gridcolor=c["grid"], showline=False)
    return fig


def _geo_layout(fig: go.Figure, mode: str, height: int, title: str | None, legend: bool = True) -> go.Figure:
    c = CHROME[mode]
    style(fig, mode=mode, height=height, title=title, hovermode="closest", legend=legend)
    fig.update_geos(
        projection_type="mercator", lataxis_range=[-11.8, 6.8], lonaxis_range=[94.0, 141.8],
        showland=True, landcolor=c["land"], showocean=True, oceancolor=c["surface"], showcountries=True,
        countrycolor=c["base"], showcoastlines=True, coastlinecolor=c["base"], showframe=False,
        bgcolor=c["surface"], resolution=50,
    )
    fig.update_layout(margin=dict(l=0, r=0, t=56 if title else 8, b=0))
    return fig


def _with_coords(df: pd.DataFrame) -> pd.DataFrame:
    d = df[df["region_id"] != NATIONAL_REGION_ID].copy()
    d["lat"] = d["region_id"].map(lambda r: REGIONS[int(r)][2])
    d["lon"] = d["region_id"].map(lambda r: REGIONS[int(r)][3])
    d["_name"] = d["region_id"].map(lambda r: REGIONS[int(r)][0])
    return d


def value_map(df: pd.DataFrame, value: str, *, mode: str = "light", title: str | None = None,
              colorbar_title: str = "Rp/kg", fmt: str = ",.0f", height: int = 460,
              hover_extra: str | None = None) -> go.Figure:
    """Province markers coloured by a magnitude (one-hue blue ramp). Needs ``region_id``."""
    c = CHROME[mode]
    d = _with_coords(df)
    hover = "<b>%{customdata[0]}</b><br>" + f"%{{marker.color:{fmt}}}"
    custom = [d["_name"]]
    if hover_extra:
        hover += "<br>%{customdata[1]}"
        custom.append(d[hover_extra].astype(str))
    fig = go.Figure(go.Scattergeo(
        lat=d["lat"], lon=d["lon"], mode="markers", showlegend=False,
        marker=dict(size=15, color=d[value], colorscale=seq_scale(mode), line=dict(color=c["surface"], width=2),
                    colorbar=dict(title=dict(text=colorbar_title, font=dict(color=c["ink2"])), thickness=12,
                                  tickfont=dict(color=c["ink2"]), outlinewidth=0, tickformat=fmt)),
        customdata=np.stack(custom, axis=-1), hovertemplate=hover + "<extra></extra>",
    ))
    return _geo_layout(fig, mode, height, title, legend=False)


def status_map(df: pd.DataFrame, *, level: str = "level", mode: str = "light", title: str | None = None,
               height: int = 460, hover: str | None = None) -> go.Figure:
    """Province markers by alert level: status colour + shape + legend label, never colour alone."""
    c = CHROME[mode]
    d = _with_coords(df)
    fig = go.Figure()
    for lvl in range(4):
        g = d[d[level] == lvl]
        if g.empty:
            continue
        text = g[hover] if hover else g["_name"]
        fig.add_trace(go.Scattergeo(
            lat=g["lat"], lon=g["lon"], mode="markers", name=STATUS_NAMES[lvl],
            marker=dict(size=13 + 2 * lvl, color=STATUS_COLORS[lvl], symbol=STATUS_SYMBOLS[lvl],
                        line=dict(color=c["surface"], width=2)),
            text=text, hovertemplate="%{text}<extra>" + status_label(lvl) + "</extra>",
        ))
    return _geo_layout(fig, mode, height, title)


def heatmap(pivot: pd.DataFrame, *, mode: str = "light", title: str | None = None, colorbar_title: str = "",
            fmt: str = ".1f", zmin=None, zmax=None, height: int | None = None, hover: str = "%{y}, %{x}") -> go.Figure:
    c = CHROME[mode]
    fig = go.Figure(go.Heatmap(
        z=pivot.values, x=[str(x) for x in pivot.columns], y=[str(y) for y in pivot.index],
        colorscale=seq_scale(mode), zmin=zmin, zmax=zmax, xgap=2, ygap=2, hoverongaps=False,
        colorbar=dict(title=dict(text=colorbar_title, font=dict(color=c["ink2"])), thickness=12,
                      tickfont=dict(color=c["ink2"]), outlinewidth=0),
        hovertemplate=hover + f": %{{z:{fmt}}}<extra></extra>",
    ))
    style(fig, mode=mode, height=height or max(320, 26 * len(pivot) + 120), title=title, hovermode="closest",
          legend=False)
    fig.update_xaxes(showline=False, ticks="", side="bottom")
    fig.update_yaxes(showgrid=False, autorange="reversed")
    return fig


def forecast_chart(hist: pd.DataFrame, fc: pd.DataFrame, *, mode: str = "light", title: str | None = None,
                   x: str = "tanggal", y: str = "harga", lo: str = "batas_bawah", mid: str = "median",
                   hi: str = "batas_atas", height: int = 430) -> go.Figure:
    """History (slot 1) + forecast median (slot 2) with its 10–90% band, starting at the last observation."""
    c = CHROME[mode]
    blue, orange = CATEGORICAL[mode][0], CATEGORICAL[mode][1]
    last_ds, last_y = hist[x].iloc[-1], hist[y].iloc[-1]
    start = pd.DataFrame({x: [last_ds], lo: [last_y], mid: [last_y], hi: [last_y]})
    f = pd.concat([start, fc[[x, lo, mid, hi]]], ignore_index=True)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=f[x], y=f[hi], mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=f[x], y=f[lo], mode="lines", line=dict(width=0), fill="tonexty",
                             fillcolor=rgba(orange, 0.22), name="Interval 10–90%", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=hist[x], y=hist[y], mode="lines", name="Harga historis", line=dict(color=blue, width=2),
                             hovertemplate="%{y:,.0f}<extra>historis</extra>"))
    fig.add_trace(go.Scatter(
        x=f[x], y=f[mid], mode="lines", name="Prakiraan median", line=dict(color=orange, width=2),
        customdata=f[[lo, hi]].values,
        hovertemplate="%{y:,.0f} (10–90%: %{customdata[0]:,.0f} – %{customdata[1]:,.0f})<extra>prakiraan</extra>"))
    fig.add_vline(x=last_ds, line=dict(color=c["base"], width=1))
    fig.add_annotation(x=last_ds, y=1, yref="paper", text="data terakhir", showarrow=False, xanchor="right",
                       xshift=-4, font=dict(color=c["ink2"], size=12))
    style(fig, mode=mode, height=height, title=title, y_title="Rp/kg")
    fig.update_yaxes(tickformat=",.0f")
    return fig
