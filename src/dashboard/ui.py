"""Shared page furniture for the executive dashboard: CSS, the synthetic-data notice and HTML building blocks.

Every function that takes text escapes it, so values read from report files cannot inject HTML.
"""

from __future__ import annotations

from html import escape

import streamlit as st

from dashboard import charts

APP_TITLE = "MedInsight Analytics"
SYNTHETIC_BANNER = ("<strong>Synthetic data.</strong> Every appointment, patient, doctor and payment in this "
                    "dashboard comes from a simulated hospital network (Module 1). The figures describe the "
                    "simulation, not a real hospital, and this is not live data.")

CSS = f"""
<style>
  [data-testid="stMainBlockContainer"] {{ max-width: 1240px; padding-top: 2.5rem; padding-bottom: 3rem; }}
  .mi-eyebrow {{ color: {charts.ELECTRIC_BLUE}; font-size: 0.8rem; font-weight: 600; letter-spacing: 0.12em;
                 text-transform: uppercase; margin-bottom: 0.35rem; }}
  h1.mi-title {{ color: {charts.TEXT}; font-size: 2.3rem !important; font-weight: 700 !important;
                 line-height: 1.15 !important; margin: 0 !important; padding: 0 !important; }}
  .mi-lede {{ color: {charts.TEXT_MUTED}; font-size: 1.08rem; line-height: 1.6; max-width: 62rem;
              margin: 0.75rem 0 1.5rem; }}
  .mi-notice {{ border: 1px solid {charts.NOTICE_AMBER}; border-left-width: 6px; border-radius: 0.6rem;
                background: rgba(242, 196, 109, 0.08); color: {charts.TEXT}; padding: 0.9rem 1.1rem;
                line-height: 1.55; margin-bottom: 2rem; }}
  .mi-notice strong {{ color: {charts.NOTICE_AMBER}; }}
  h2.mi-h2 {{ color: {charts.TEXT}; font-size: 1.35rem !important; font-weight: 650 !important;
               line-height: 1.3 !important; margin: 2.2rem 0 0.9rem !important;
               padding: 0 0 0.45rem !important; border-bottom: 1px solid {charts.BORDER}; }}
  .mi-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(265px, 1fr)); gap: 1rem; }}
  .mi-card {{ background: {charts.CARD_BG}; border: 1px solid {charts.BORDER}; border-radius: 0.75rem;
              padding: 1.05rem 1.15rem 1.1rem; display: flex; flex-direction: column; gap: 0.55rem; }}
  .mi-card h3 {{ color: {charts.TEXT}; font-size: 1.02rem !important; font-weight: 650 !important;
                 line-height: 1.35 !important; margin: 0 !important; padding: 0 !important; }}
  .mi-card p {{ color: {charts.TEXT_MUTED}; font-size: 0.95rem; line-height: 1.5; margin: 0; }}
  .mi-card code {{ color: {charts.SOFT_PURPLE}; background: transparent; font-size: 0.8rem; padding: 0; }}
  .mi-num {{ color: {charts.ELECTRIC_BLUE}; font-weight: 700; font-size: 0.8rem; letter-spacing: 0.06em; }}
  .mi-badge {{ align-self: flex-start; border: 1px solid {charts.SOFT_PURPLE}; color: {charts.SOFT_PURPLE};
               border-radius: 999px; font-size: 0.75rem; font-weight: 600; padding: 0.1rem 0.6rem; }}
  .mi-badge.mi-live {{ border-color: {charts.ELECTRIC_BLUE}; color: {charts.ELECTRIC_BLUE}; }}
  .mi-list {{ color: {charts.TEXT_MUTED}; line-height: 1.65; margin: 0; padding-left: 1.2rem; }}
  .mi-list strong {{ color: {charts.TEXT}; }}
  .mi-footer {{ color: {charts.TEXT_MUTED}; font-size: 0.85rem; border-top: 1px solid {charts.BORDER};
                margin-top: 2.5rem; padding-top: 1rem; }}

  /* KPI cards */
  .mi-kpis {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 0.85rem; }}
  .mi-kpi {{ background: {charts.CARD_BG}; border: 1px solid {charts.BORDER}; border-top: 3px solid {charts.ELECTRIC_BLUE};
             border-radius: 0.75rem; padding: 0.9rem 1rem 1rem; display: flex; flex-direction: column; gap: 0.3rem; }}
  .mi-kpis.mi-stretch {{ grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); }}
  .mi-kpi-label {{ color: {charts.TEXT_MUTED}; font-size: 0.85rem; font-weight: 600; line-height: 1.3; }}
  .mi-kpi-value {{ color: {charts.TEXT}; font-size: 1.75rem; font-weight: 700; line-height: 1.15;
                   font-variant-numeric: tabular-nums; }}
  .mi-kpi-sub {{ color: {charts.TEXT_MUTED}; font-size: 0.8rem; line-height: 1.4; }}

  /* Takeaways */
  .mi-takeaways {{ background: {charts.CARD_BG}; border: 1px solid {charts.BORDER};
                   border-left: 4px solid {charts.SOFT_PURPLE}; border-radius: 0.75rem; padding: 1rem 1.2rem; }}
  .mi-takeaways h3 {{ color: {charts.TEXT}; font-size: 1rem !important; font-weight: 650 !important;
                      margin: 0 0 0.5rem !important; padding: 0 !important; }}

  /* Grouped KPI lists */
  .mi-kv {{ display: flex; flex-direction: column; gap: 0.75rem; margin-top: 0.2rem; }}
  .mi-kv-row {{ border-top: 1px solid {charts.BORDER}; padding-top: 0.65rem; }}
  .mi-kv-row:first-child {{ border-top: none; padding-top: 0; }}
  .mi-kv-head {{ display: flex; justify-content: space-between; align-items: baseline; gap: 0.75rem; }}
  .mi-kv-name {{ color: {charts.TEXT}; font-size: 0.93rem; font-weight: 600; }}
  .mi-kv-value {{ color: {charts.TEXT}; font-size: 1.05rem; font-weight: 700; white-space: nowrap;
                  font-variant-numeric: tabular-nums; }}
  .mi-kv-def {{ color: {charts.TEXT_MUTED}; font-size: 0.8rem; line-height: 1.4; margin-top: 0.15rem; }}
  .mi-caption {{ color: {charts.TEXT_MUTED}; font-size: 0.85rem; line-height: 1.5; margin: 0.25rem 0 1.5rem; }}
</style>
"""


def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def apply_style() -> None:
    html(CSS)


def page_header(eyebrow: str, title: str, lede: str) -> None:
    html(f'<div class="mi-eyebrow">{escape(eyebrow)}</div><h1 class="mi-title">{escape(title)}</h1>'
         f'<p class="mi-lede">{escape(lede)}</p>')


def synthetic_notice() -> None:
    html(f'<div class="mi-notice" role="note">{SYNTHETIC_BANNER}</div>')


def heading(text: str) -> None:
    html(f'<h2 class="mi-h2">{escape(text)}</h2>')


def caption(text: str) -> None:
    html(f'<p class="mi-caption">{escape(text)}</p>')


def kpi_card(label: str, value: str, sub: str = "", tooltip: str = "", accent: str = "") -> str:
    """``accent`` (a #RRGGBB colour) recolours the top border, to tie a card to a chart series."""
    attributes = f' title="{escape(tooltip)}"' if tooltip else ""
    if accent:
        if not (len(accent) == 7 and accent.startswith("#")
                and all(c in "0123456789abcdefABCDEF" for c in accent[1:])):
            raise ValueError(f"accent must be a #RRGGBB colour, got {accent!r}")
        attributes += f' style="border-top-color: {accent}"'
    sub_html = f'<div class="mi-kpi-sub">{escape(sub)}</div>' if sub else ""
    return (f'<div class="mi-kpi"{attributes}><div class="mi-kpi-label">{escape(label)}</div>'
            f'<div class="mi-kpi-value">{escape(value)}</div>{sub_html}</div>')


def kpi_cards(cards: list[str], stretch: bool = False) -> None:
    """``stretch`` lets a short row of cards fill the width instead of leaving empty columns."""
    html(f'<div class="mi-kpis{" mi-stretch" if stretch else ""}">{"".join(cards)}</div>')


def kpi_list_card(title: str, rows: list[tuple[str, str, str]]) -> str:
    """A card listing (name, formatted value, definition) rows."""
    body = "".join(f'<div class="mi-kv-row"><div class="mi-kv-head"><span class="mi-kv-name">{escape(name)}</span>'
                   f'<span class="mi-kv-value">{escape(value)}</span></div>'
                   f'<div class="mi-kv-def">{escape(definition)}</div></div>' for name, value, definition in rows)
    return f'<div class="mi-card"><h3>{escape(title)}</h3><div class="mi-kv">{body}</div></div>'


def takeaways(title: str, points: list[str]) -> None:
    """Points are escaped; wrap a lead phrase in **...** to bold it."""
    items = []
    for point in points:
        text = escape(point)
        if text.startswith("**") and "**" in text[2:]:
            lead, rest = text[2:].split("**", 1)
            text = f"<strong>{lead}</strong>{rest}"
        items.append(f"<li>{text}</li>")
    html(f'<div class="mi-takeaways"><h3>{escape(title)}</h3><ul class="mi-list">{"".join(items)}</ul></div>')


def footer(text: str) -> None:
    html(f'<div class="mi-footer">{escape(text)}</div>')


def source_error(error: Exception) -> None:
    st.error(f"This section could not be shown because a report file is missing or invalid: {error}")
