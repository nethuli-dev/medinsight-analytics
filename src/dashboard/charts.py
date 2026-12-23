"""Shared visual theme for the executive dashboard: colours, a Plotly template and layout helpers.

Pages build figures from report data and pass them through ``style_figure``, so every chart looks the same:
the template, a top margin sized for the title and legend, long titles wrapped for narrow screens, and a
vertical hover toolbar.

Colour rules:
- UI accents (electric blue, soft purple) are for headings, borders and highlights, not for data.
- CATEGORICAL is used in this fixed order and never cycled. It was checked with a colour-vision
  validator on both dark surfaces below: every adjacent pair is distinguishable under protan,
  deutan and tritan simulation, and every colour has at least 3:1 contrast. Blue and purple are
  not placed next to each other because they look alike to protan readers. For scatter plots or
  small multiples, use at most the first three colours.
- STATUS colours are reserved for good / warning / serious / critical and are always shown with a
  text label, never colour alone.
"""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

# Surfaces and text: a near-black navy canvas with slightly lighter bordered panels. The categorical palette
# below passes the colour-vision validator on both PAGE_BG and CARD_BG (all slots at least 3:1).
PAGE_BG = "#0A0F1C"
SIDEBAR_BG = "#0C1222"
CARD_BG = "#10172A"
RAISED_BG = "#162038"
BORDER = "#222C45"
GRID = "#1C2540"
TEXT = "#E6EBF5"
TEXT_MUTED = "#A9B4CC"
TEXT_SUBTLE = "#8792AD"  # small print only; at least 4.5:1 on CARD_BG

# UI accents
ELECTRIC_BLUE = "#5AA2FF"
SOFT_PURPLE = "#B9A6FF"
ACCENT_VIOLET = "#6F5CF2"  # interface highlight (active navigation, icon tiles); never a data colour
NOTICE_AMBER = "#F2C46D"  # synthetic-data notice

CATEGORICAL = ("#338CED", "#E76624", "#00A888", "#D28E05", "#E24D8B", "#0AAC23", "#9887EF", "#EB6263")
SEQUENTIAL_BLUE = ("#0F4A96", "#1757AC", "#1B64BE", "#2370CD", "#257DE0", "#338CED",
                   "#519CED", "#6AABF1", "#84B9F3", "#9DC8F7", "#B6D5F8")  # low -> high on dark
DIVERGING = ("#338CED", "#454C5C", "#EB6263")  # below / neutral midpoint / above
STATUS = {"good": "#0AAC23", "warning": "#FBB315", "serious": "#F18A59", "critical": "#DC3C3D"}

FONT_FAMILY = '"Source Sans 3", "Source Sans Pro", "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
TEMPLATE_NAME = "medinsight_dark"

# Passed to st.plotly_chart(config=...): responsive, no Plotly logo, no editing tools.
PLOTLY_CONFIG = {
    "responsive": True,
    "displaylogo": False,
    "displayModeBar": "hover",
    "modeBarButtonsToRemove": ["lasso2d", "select2d", "autoScale2d", "toggleSpikelines"],
    "toImageButtonOptions": {"format": "png", "scale": 2},
}


def _axis() -> dict:
    return dict(gridcolor=GRID, gridwidth=1, zeroline=False, showline=True, linecolor=BORDER,
                ticks="outside", tickcolor=BORDER, ticklen=4, automargin=True,
                tickfont=dict(size=12, color=TEXT_MUTED), title=dict(font=dict(size=13, color=TEXT_MUTED)))


def build_template() -> go.layout.Template:
    """The dashboard's Plotly template. Charts sit on a transparent background over the card colour."""
    template = go.layout.Template()
    template.layout = go.Layout(
        font=dict(family=FONT_FAMILY, size=13, color=TEXT),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        colorway=list(CATEGORICAL),
        colorscale=dict(sequential=[[i / (len(SEQUENTIAL_BLUE) - 1), c] for i, c in enumerate(SEQUENTIAL_BLUE)],
                        diverging=[[0, DIVERGING[0]], [0.5, DIVERGING[1]], [1, DIVERGING[2]]]),
        title=dict(font=dict(size=15, color=TEXT, weight=600), x=0, xanchor="left", y=0.98, yanchor="top"),
        xaxis=_axis(),
        yaxis=_axis(),
        legend=dict(orientation="h", yanchor="bottom", y=1.03, xanchor="left", x=0,
                    font=dict(size=12, color=TEXT_MUTED), bgcolor="rgba(0,0,0,0)", title_text=""),
        hoverlabel=dict(bgcolor=RAISED_BG, bordercolor=BORDER, font=dict(family=FONT_FAMILY, size=13, color=TEXT)),
        hovermode="closest",
        margin=dict(l=8, r=16, t=56, b=8),
        bargap=0.25,
        separators=".,",
    )
    # Mark defaults: thin 2px lines, markers of at least 8px, a 2px surface gap between bars.
    template.data.scatter = [go.Scatter(line=dict(width=2), marker=dict(size=8, line=dict(width=0)))]
    template.data.bar = [go.Bar(marker=dict(line=dict(width=2, color=CARD_BG)))]
    return template


def register_template() -> str:
    """Register the template with Plotly (idempotent) and return its name."""
    if TEMPLATE_NAME not in pio.templates:
        pio.templates[TEMPLATE_NAME] = build_template()
    return TEMPLATE_NAME


# Plotly titles never wrap. At about 7.3 px a character, 40 characters fit a 375 px phone screen beside the
# vertical toolbar, so longer titles are broken onto extra lines at word boundaries.
TITLE_LINE_CHARS = 40
TITLE_LINE_PX = 22
# Plotly anchors a multi-line title as if it had one line, so its first line would rise above the figure:
# each extra line is pushed down by this much padding (measured in the browser).
TITLE_LINE_SHIFT_PX = 16


def wrap_title(text: str, width: int = TITLE_LINE_CHARS) -> str:
    """Break a title into lines of at most ``width`` characters with <br>; a title already broken is kept."""
    if "<br>" in text or len(text) <= width:
        return text
    lines, line = [], ""
    for word in text.split(" "):
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    return "<br>".join(lines + [line])


def style_figure(figure: go.Figure, title: str | None = None, height: int = 380) -> go.Figure:
    """Apply the dashboard theme to a figure, in place, and return it."""
    figure.update_layout(template=register_template(), height=height)
    if title is not None:
        figure.update_layout(title_text=wrap_title(title))
    elif figure.layout.title.text:
        figure.update_layout(title_text=wrap_title(figure.layout.title.text))
    extra_lines = (figure.layout.title.text or "").count("<br>")
    # A legend sits between the title and the plot, so give it room instead of letting it overlap.
    with_legend = figure.layout.showlegend is not False and \
        sum(1 for trace in figure.data if trace.showlegend is not False) >= 2
    figure.update_layout(margin=dict(t=(92 if with_legend else 56) + TITLE_LINE_PX * extra_lines),
                         title_pad=dict(t=TITLE_LINE_SHIFT_PX * extra_lines),
                         # A vertical toolbar (shown on hover) takes a narrow strip at the top right instead of
                         # covering the end of the title.
                         modebar=dict(orientation="v"))
    return figure


def colour_map(categories) -> dict:
    """Fixed colour per category, in the order given. More than 8 categories is refused:
    fold the rest into "Other" or use small multiples instead of generating extra colours."""
    categories = list(dict.fromkeys(categories))
    if len(categories) > len(CATEGORICAL):
        raise ValueError(f"{len(categories)} categories exceed the {len(CATEGORICAL)} validated colours; "
                         "group the smallest into 'Other' or split the chart")
    return dict(zip(categories, CATEGORICAL))


PANEL_LEGEND_ROOM = 56   # top margin above the plot when a legend is drawn there (room for two legend rows)
PANEL_PLAIN_TOP = 14


def _has_legend(figure: go.Figure) -> bool:
    return figure.layout.showlegend is not False and \
        sum(1 for trace in figure.data if trace.showlegend is not False) >= 2


def panel_title(figure: go.Figure) -> str:
    """For a chart in a panel: return its title as plain text for an HTML heading, which wraps to any width.

    The title stays in the figure (tests and the table views refer to it) but is drawn transparent, and the
    top margin keeps only the room a legend needs. Layout only; no data is touched."""
    text = (figure.layout.title.text or "").replace("<br>", " ")
    shared = (figure.layout.meta or {}).get("mi_top") if isinstance(figure.layout.meta, dict) else None
    top = shared if shared is not None else (PANEL_LEGEND_ROOM if _has_legend(figure) else PANEL_PLAIN_TOP)
    if figure.layout.xaxis.side == "top":   # axis labels drawn above the plot need their own room
        top += 26
    figure.update_layout(margin_t=top, title_font_color="rgba(0,0,0,0)", title_pad_t=0)
    return text


def match_heights(*figures: go.Figure, share_top: bool = True) -> None:
    """Give charts shown side by side the same height and the same room above the plot, so their panels,
    legends and plot areas line up. ``share_top=False`` matches the heights only: a chart without a legend
    then keeps no empty legend room (it stays empty on a phone, where the charts stack). Layout only."""
    tallest = max(f.layout.height or 0 for f in figures)
    top = PANEL_LEGEND_ROOM if any(_has_legend(f) for f in figures) else PANEL_PLAIN_TOP
    for figure in figures:
        figure.update_layout(height=tallest, meta=dict(mi_top=top) if share_top else None)
