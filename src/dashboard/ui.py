"""Shared page furniture for the executive dashboard: CSS, the synthetic-data notice and HTML building blocks.

Every function that takes text escapes it, so values read from report files cannot inject HTML.
"""

from __future__ import annotations

import re
from html import escape

import streamlit as st

from dashboard import charts

APP_TITLE = "MedInsight Analytics"
SYNTHETIC_BANNER = ("<strong>Synthetic data.</strong> Every appointment, patient, doctor and payment in this "
                    "dashboard comes from a simulated hospital network (Module 1). The figures describe the "
                    "simulation, not a real hospital, and this is not live data.")

CSS = f"""
<style>
  /* ---- Layout: one wide content column, tighter on phones ---- */
  [data-testid="stMainBlockContainer"] {{ max-width: 1560px; padding: 1.75rem 2.25rem 3rem; }}
  @media (max-width: 640px) {{ [data-testid="stMainBlockContainer"] {{ padding: 4.75rem 1rem 2.5rem; }} }}  /* clears the 60 px sticky header */
  /* Side-by-side rows stack when the content area itself is narrow (for example a tablet with the sidebar open),
     not only on phone-width windows, so no chart is squeezed below a readable width. */
  [data-testid="stMainBlockContainer"] {{ container-type: inline-size; container-name: mi-main; }}
  @container mi-main (max-width: 720px) {{
      [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap; }}
      [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ flex: 1 1 100% !important; width: 100% !important;
                                                                       min-width: 100% !important; }} }}

  /* ---- Page header ---- */
  .mi-header {{ display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between;
                gap: 0.75rem 1.5rem; margin-bottom: 1.1rem; }}
  .mi-header-text {{ flex: 1 1 32rem; min-width: 0; }}
  .mi-eyebrow {{ color: {charts.ELECTRIC_BLUE}; font-size: 0.76rem; font-weight: 600; letter-spacing: 0.12em;
                 text-transform: uppercase; margin-bottom: 0.3rem; }}
  h1.mi-title {{ color: {charts.TEXT}; font-size: 1.95rem !important; font-weight: 700 !important;
                 line-height: 1.2 !important; margin: 0 !important; padding: 0 !important; letter-spacing: -0.01em; }}
  h1.mi-title.mi-balance {{ text-wrap: balance; }}
  .mi-lede {{ color: {charts.TEXT_MUTED}; font-size: 1rem; line-height: 1.55; max-width: 60rem;
              margin: 0.45rem 0 0; }}
  .mi-header + .mi-notice, .mi-lede + .mi-notice {{ margin-top: 0; }}
  .mi-chip {{ display: inline-flex; align-items: center; gap: 0.45rem; white-space: nowrap;
              background: {charts.CARD_BG}; border: 1px solid {charts.BORDER}; border-radius: 0.6rem;
              color: {charts.TEXT}; font-size: 0.85rem; font-weight: 500; padding: 0.5rem 0.8rem; }}
  .mi-chip svg {{ width: 16px; height: 16px; color: {charts.TEXT_MUTED}; flex: none; }}
  @media (max-width: 640px) {{ h1.mi-title {{ font-size: 1.5rem !important; }}
                              .mi-lede {{ font-size: 0.95rem; }} .mi-chip {{ white-space: normal; }} }}

  /* ---- Synthetic-data notice: always shown, slim ---- */
  .mi-notice {{ border: 1px solid rgba(242, 196, 109, 0.45); border-left: 4px solid {charts.NOTICE_AMBER};
                border-radius: 0.6rem; background: rgba(242, 196, 109, 0.07); color: {charts.TEXT};
                font-size: 0.92rem; padding: 0.65rem 1rem; line-height: 1.5; margin: 1rem 0 1.4rem; }}
  .mi-notice strong {{ color: {charts.NOTICE_AMBER}; }}

  /* ---- Section headings ---- */
  h2.mi-h2 {{ color: {charts.TEXT}; font-size: 1.15rem !important; font-weight: 650 !important;
               line-height: 1.3 !important; margin: 2rem 0 0.85rem !important;
               padding: 0 0 0.5rem !important; border-bottom: 1px solid {charts.BORDER}; }}

  /* ---- Cards and panels share one surface ---- */
  .mi-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(265px, 1fr)); gap: 1rem; }}
  /* At most two columns, one below about 660 px: for an even number of cards. */
  .mi-grid.mi-grid-2 {{ grid-template-columns: repeat(auto-fill, minmax(min(100%, max(320px, calc(50% - 0.5rem))), 1fr)); }}
  .mi-card, .mi-kpi, .mi-takeaways, .mi-status {{ background: {charts.CARD_BG}; border: 1px solid {charts.BORDER};
              border-radius: 0.85rem; box-shadow: 0 10px 28px rgba(0, 0, 0, 0.28); }}
  .mi-card {{ padding: 1.05rem 1.15rem 1.1rem; display: flex; flex-direction: column; gap: 0.55rem; }}
  .mi-card h3 {{ color: {charts.TEXT}; font-size: 1rem !important; font-weight: 650 !important;
                 line-height: 1.35 !important; margin: 0 !important; padding: 0 !important; }}
  .mi-card p {{ color: {charts.TEXT_MUTED}; font-size: 0.93rem; line-height: 1.5; margin: 0; }}
  .mi-card code {{ color: {charts.SOFT_PURPLE}; background: transparent; font-size: 0.8rem; padding: 0; }}
  .mi-num {{ color: {charts.ELECTRIC_BLUE}; font-weight: 700; font-size: 0.78rem; letter-spacing: 0.06em; }}
  .mi-badge {{ align-self: flex-start; border: 1px solid {charts.SOFT_PURPLE}; color: {charts.SOFT_PURPLE};
               border-radius: 999px; font-size: 0.75rem; font-weight: 600; padding: 0.1rem 0.6rem; }}
  .mi-badge.mi-live {{ border-color: {charts.ELECTRIC_BLUE}; color: {charts.ELECTRIC_BLUE}; }}
  .mi-list {{ color: {charts.TEXT_MUTED}; line-height: 1.65; margin: 0; padding-left: 1.2rem; }}
  .mi-list strong {{ color: {charts.TEXT}; }}
  .mi-footer {{ color: {charts.TEXT_SUBTLE}; font-size: 0.83rem; border-top: 1px solid {charts.BORDER};
                margin-top: 2.5rem; padding-top: 1rem; }}

  /* Chart panels: st.container(border=True) styled as a card. Plotly draws the title inside the panel. */
  div[class*="st-key-mi-panel"] {{ background: {charts.CARD_BG}; border: 1px solid {charts.BORDER};
      border-radius: 0.85rem; box-shadow: 0 10px 28px rgba(0, 0, 0, 0.28); padding: 0.85rem 1rem 1rem; }}
  @media (max-width: 640px) {{ div[class*="st-key-mi-panel"] {{ padding: 0.75rem 0.6rem 0.85rem; }} }}
  div[class*="st-key-mi-panel"] .mi-caption {{ margin: 0 0 0.35rem; font-size: 0.85rem; }}
  .modebar-container .modebar {{ background: transparent !important; }}
  div[class*="st-key-mi-panel"] [data-testid="stWidgetLabel"] p {{ color: {charts.TEXT_MUTED}; font-size: 0.82rem;
      font-weight: 600; letter-spacing: 0.02em; }}
  div[class*="st-key-mi-panel"] [data-testid="stTable"], div[class*="st-key-mi-panel"] [data-testid="stDataFrame"] {{
      margin-bottom: 0.5rem; }}
  div[class*="st-key-mi-panel"] .mi-takeaways {{ box-shadow: none; }}
  .mi-nowrap {{ white-space: nowrap; }}
  .mi-chart-title {{ color: {charts.TEXT}; font-size: 0.98rem; font-weight: 650; line-height: 1.35;
                     margin: 0.1rem 0.25rem 0.1rem; }}
  /* Side-by-side columns: the last panel or takeaways box in each column fills the row, so neighbours end level. */
  [data-testid="stColumn"] > [data-testid="stVerticalBlock"] {{ height: 100%; }}
  [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > :last-child:has(div[class*="st-key-mi-panel"]),
  [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > :last-child:has(.mi-takeaways),
  [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > :last-child:has(.mi-kv) {{ flex: 1 1 auto; }}
  [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > :last-child > div[class*="st-key-mi-panel"] {{ flex: 1 1 auto; }}
  [data-testid="stColumn"] [data-testid="stElementContainer"]:last-child:has(.mi-takeaways, .mi-kv, .mi-fill),
  [data-testid="stColumn"] [data-testid="stElementContainer"]:last-child:has(.mi-takeaways, .mi-kv, .mi-fill) [data-testid="stMarkdown"],
  [data-testid="stColumn"] [data-testid="stElementContainer"]:last-child:has(.mi-takeaways, .mi-kv, .mi-fill) [data-testid="stMarkdown"] > div,
  [data-testid="stColumn"] [data-testid="stElementContainer"]:last-child:has(.mi-takeaways, .mi-kv, .mi-fill) [data-testid="stMarkdownContainer"] {{
      height: 100%; margin-bottom: 0; }}
  [data-testid="stColumn"] [data-testid="stElementContainer"]:last-child .mi-takeaways,
  [data-testid="stColumn"] [data-testid="stElementContainer"]:last-child .mi-kpis:has(.mi-kv) {{ height: 100%;
      box-sizing: border-box; margin-bottom: 0; }}
  [data-testid="stColumn"] [data-testid="stElementContainer"]:last-child .mi-kpis:has(.mi-kv) > .mi-card {{ height: 100%;
      box-sizing: border-box; }}
  [data-testid="stColumn"] [data-testid="stElementContainer"]:last-child .mi-kpi-wrap:has(.mi-fill) {{ height: 100%;
      margin-bottom: 0; }}
  [data-testid="stColumn"] [data-testid="stElementContainer"]:last-child .mi-kpis.mi-fill {{ height: 100%;
      box-sizing: border-box; margin-bottom: 0; }}
  .mi-kpis.mi-fill:not(.mi-two) > .mi-kpi {{ align-content: center; justify-content: center; }}

  /* ---- KPI cards ---- */
  .mi-kpis {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 0.85rem;
              margin-bottom: 0.75rem; }}
  .mi-kpis.mi-stretch {{ grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); }}
  /* Headline cards: columns follow the width actually available, so values and definitions stay readable. */
  .mi-kpi-wrap {{ container-type: inline-size; margin-bottom: 1rem; }}
  .mi-kpis.mi-hero {{ grid-template-columns: 1fr; }}
  @container (min-width: 400px) {{ .mi-kpis.mi-hero {{ grid-template-columns: repeat(2, 1fr); }} }}
  @container (min-width: 880px) {{ .mi-kpis.mi-hero {{ grid-template-columns: repeat(3, 1fr); }} }}
  @container (min-width: 1480px) {{ .mi-kpis.mi-hero {{ grid-template-columns: repeat(6, 1fr); }} }}
  /* Four cards: 2 then 4 across. Five cards: 3 above 2 (wider) on mid widths, 5 across when wide. */
  @container (min-width: 880px) {{ .mi-kpis.mi-hero.mi-n4 {{ grid-template-columns: repeat(4, 1fr); }}
      .mi-kpis.mi-hero.mi-n5 {{ grid-template-columns: repeat(6, 1fr); }}
      .mi-kpis.mi-hero.mi-n5 > :nth-child(-n+3) {{ grid-column: span 2; }}
      .mi-kpis.mi-hero.mi-n5 > :nth-child(n+4) {{ grid-column: span 3; }} }}
  @container (min-width: 1480px) {{ .mi-kpis.mi-hero.mi-n5 {{ grid-template-columns: repeat(5, 1fr); }}
      .mi-kpis.mi-hero.mi-n5 > * {{ grid-column: auto !important; }} }}
  @container (min-width: 880px) {{ .mi-kpis.mi-hero.mi-lead4 {{ grid-template-columns: repeat(12, 1fr); }}
      .mi-kpis.mi-hero.mi-lead4 > :nth-child(-n+4) {{ grid-column: span 3; }}
      .mi-kpis.mi-hero.mi-lead4 > :nth-child(n+5) {{ grid-column: span 6; }} }}
  @container (min-width: 400px) {{ .mi-kpis.mi-hero.mi-two {{ grid-template-columns: repeat(2, 1fr) !important; }} }}
  .mi-kpi {{ padding: 0.95rem 1.05rem 1rem; display: flex; flex-direction: column; gap: 0.35rem; min-width: 0; }}
  .mi-kpi[style*="border-top-color"] {{ border-top-width: 3px; }}
  .mi-kpi.mi-has-icon {{ display: grid; grid-template-columns: auto minmax(0, 1fr); column-gap: 0.6rem;
                         row-gap: 0.35rem; align-content: start; }}
  .mi-kpi.mi-has-icon .mi-icon {{ grid-column: 1; grid-row: 1; }}
  .mi-kpi.mi-has-icon .mi-kpi-label {{ grid-column: 2; grid-row: 1; align-self: center; }}
  .mi-kpi.mi-has-icon .mi-kpi-value, .mi-kpi.mi-has-icon .mi-kpi-sub {{ grid-column: 1 / -1; }}
  .mi-icon {{ display: inline-flex; align-items: center; justify-content: center; flex: none; width: 34px;
              height: 34px; border-radius: 0.6rem; background: rgba(111, 92, 242, 0.18); color: {charts.SOFT_PURPLE}; }}
  .mi-icon svg {{ width: 18px; height: 18px; }}
  .mi-kpi-label {{ color: {charts.TEXT_MUTED}; font-size: 0.85rem; font-weight: 600; line-height: 1.25;
                   text-wrap: balance; }}
  .mi-kpi-value {{ color: {charts.TEXT}; font-size: 1.8rem; font-weight: 700; line-height: 1.15; margin-top: 0.2rem;
                   font-variant-numeric: tabular-nums; letter-spacing: -0.01em; }}
  .mi-kpi-sub {{ color: {charts.TEXT_SUBTLE}; font-size: 0.8rem; line-height: 1.45; }}
  .mi-kpi.mi-highlight {{ border-color: color-mix(in srgb, var(--mi-accent) 70%, transparent);
      border-top-width: 3px; border-top-color: var(--mi-accent); padding-top: calc(0.95rem - 2px);
      background: linear-gradient(180deg, color-mix(in srgb, var(--mi-accent) 16%, transparent),
                  color-mix(in srgb, var(--mi-accent) 4%, transparent) 75%), {charts.CARD_BG}; }}
  .mi-kpi.mi-highlight .mi-icon {{ background: color-mix(in srgb, var(--mi-accent) 22%, transparent);
      color: var(--mi-accent); }}
  .mi-kpi.mi-highlight .mi-kpi-label {{ color: {charts.TEXT}; }}

  /* ---- Takeaways / insight panel ---- */
  .mi-takeaways {{ border-color: rgba(111, 92, 242, 0.45); background: linear-gradient(180deg,
                   rgba(111, 92, 242, 0.10), rgba(111, 92, 242, 0.03)) , {charts.CARD_BG};
                   padding: 1rem 1.25rem 1.05rem; }}
  .mi-takeaways h3 {{ display: flex; align-items: center; gap: 0.5rem; color: {charts.TEXT};
                      font-size: 1rem !important; font-weight: 650 !important;
                      margin: 0 0 0.55rem !important; padding: 0 !important; }}
  .mi-takeaways h3 svg {{ width: 17px; height: 17px; color: {charts.SOFT_PURPLE}; }}
  .mi-takeaways .mi-list li {{ margin-bottom: 0.2rem; }}

  /* ---- Grouped KPI lists ---- */
  .mi-kv {{ display: flex; flex-direction: column; gap: 0.75rem; margin-top: 0.2rem; }}
  .mi-kv-row {{ border-top: 1px solid {charts.BORDER}; padding-top: 0.65rem; }}
  .mi-kv-row:first-child {{ border-top: none; padding-top: 0; }}
  .mi-kv-head {{ display: flex; justify-content: space-between; align-items: baseline; gap: 0.75rem; }}
  .mi-kv-name {{ color: {charts.TEXT}; font-size: 0.92rem; font-weight: 600; }}
  .mi-kv-value {{ color: {charts.TEXT}; font-size: 1.03rem; font-weight: 700; white-space: nowrap;
                  font-variant-numeric: tabular-nums; }}
  .mi-kv-def {{ color: {charts.TEXT_SUBTLE}; font-size: 0.8rem; line-height: 1.4; margin-top: 0.15rem; }}
  .mi-caption {{ color: {charts.TEXT_MUTED}; font-size: 0.86rem; line-height: 1.5; margin: 0.25rem 0 1.4rem; }}

  /* ---- Expanders and tables blend into the surface ---- */
  [data-testid="stExpander"] details {{ background: {charts.CARD_BG}; border-color: {charts.BORDER};
                                        border-radius: 0.75rem; }}

  /* ---- Sidebar: brand, compact navigation, status card ---- */
  [data-testid="stSidebar"] {{ border-right: 1px solid {charts.BORDER}; }}
  [data-testid="stSidebarHeader"] {{ padding-top: 1.4rem; padding-bottom: 0.6rem; }}
  [data-testid="stSidebarNav"] {{ padding-top: 0.25rem; }}
  [data-testid="stNavSectionHeader"] {{ color: {charts.TEXT_SUBTLE} !important; font-size: 0.72rem !important;
      font-weight: 600 !important; letter-spacing: 0.1em; text-transform: uppercase; margin-top: 0.5rem; }}
  [data-testid="stSidebarNavLink"] {{ border-radius: 0.6rem; padding: 0.42rem 0.7rem; margin: 0.08rem 0;
      border: 1px solid transparent; }}
  [data-testid="stSidebarNavLink"] span {{ color: {charts.TEXT_MUTED}; font-size: 0.93rem; }}
  [data-testid="stSidebarNavLink"]:hover {{ background: {charts.RAISED_BG}; }}
  [data-testid="stSidebarNavLink"][aria-current="page"] {{ background: rgba(111, 92, 242, 0.20);
      border-color: rgba(111, 92, 242, 0.55); }}
  [data-testid="stSidebarNavLink"][aria-current="page"] span {{ color: {charts.TEXT}; font-weight: 600; }}
  [data-testid="stSidebarNavSeparator"] {{ display: none; }}
  .mi-status {{ padding: 0.85rem 0.95rem; margin-top: 0.5rem; }}
  .mi-status-title {{ color: {charts.TEXT}; font-size: 0.88rem; font-weight: 650; margin-bottom: 0.45rem; }}
  .mi-status-row {{ display: flex; align-items: center; gap: 0.5rem; color: {charts.TEXT_MUTED};
                    font-size: 0.83rem; line-height: 1.45; }}
  .mi-status-row + .mi-status-row {{ margin-top: 0.2rem; }}
  .mi-dot {{ width: 8px; height: 8px; border-radius: 50%; flex: none; }}
  .mi-status-note {{ color: {charts.TEXT_SUBTLE}; font-size: 0.78rem; line-height: 1.45; margin-top: 0.5rem; }}
  .mi-about {{ background: {charts.CARD_BG}; border: 1px solid {charts.BORDER}; border-radius: 0.85rem;
               padding: 0.85rem 0.95rem; margin-top: 0.5rem; }}
  .mi-about-title {{ display: flex; align-items: center; gap: 0.45rem; color: {charts.TEXT}; font-size: 0.88rem;
                     font-weight: 650; margin-bottom: 0.4rem; }}
  .mi-about-title svg {{ width: 17px; height: 17px; color: {charts.ELECTRIC_BLUE}; flex: none; }}
  .mi-about p {{ color: {charts.TEXT_MUTED}; font-size: 0.83rem; line-height: 1.45; margin: 0 0 0.55rem; }}
  .mi-about-badge {{ display: inline-block; background: rgba(111, 92, 242, 0.22); border: 1px solid rgba(111, 92, 242, 0.6);
                     color: {charts.TEXT}; border-radius: 999px; font-size: 0.75rem; font-weight: 600; padding: 0.15rem 0.6rem; }}
  [data-testid="stSidebar"] [data-testid="stElementContainer"]:has(.mi-about) {{ margin-bottom: 0.35rem; }}
</style>
"""


def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def apply_style() -> None:
    html(CSS)


# Simple stroke icons (24 px grid, drawn in currentColor), so cards need no icon font or network access.
ICONS = {
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    "missed": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4M10 13l4 4M14 13l-4 4"/>',
    "gauge": '<path d="M4 18a8 8 0 1 1 16 0"/><path d="m12 18 4-6"/>',
    "money": '<rect x="3" y="6" width="18" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M6 9v.01M18 15v.01"/>',
    "smile": '<circle cx="12" cy="12" r="9"/><path d="M8.5 14a4.5 4.5 0 0 0 7 0M9 9.5v.01M15 9.5v.01"/>',
    "spark": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.2a6.5 6.5 0 0 1 3.5 5.8"/>',
    "chat": '<path d="M4 5h16v11H9l-5 4z"/>',
    "pending": '<path d="M7 3h10M7 21h10M8 3c0 5 8 5 8 9s-8 4-8 9M16 3c0 5-8 5-8 9s8 4 8 9"/>',
    "target": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    "scale": '<path d="M12 4v16M5 20h14M4 8h16M7 8l-3 6a3 3 0 0 0 6 0zM17 8l-3 6a3 3 0 0 0 6 0z"/>',
    "layers": '<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>',
    "trend": '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    "shield": '<path d="M12 3 4 6v6c0 4.5 3.4 8 8 9 4.6-1 8-4.5 8-9V6z"/><path d="m9 12 2 2 4-4"/>',
    "database": '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    "file": '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 13l2 2 4-4"/>',
    "grid": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 12h16M12 4v16"/>',
    # Home page and sidebar
    "stethoscope": '<path d="M6 3v5a4 4 0 0 0 8 0V3"/><path d="M10 12v3a5 5 0 0 0 10 0v-2"/><circle cx="20" cy="11" r="2"/>',
    "hospital": '<path d="M4 21V7l8-4 8 4v14"/><path d="M2 21h20M10 21v-4h4v4M12 7.5v5M9.5 10h5"/>',
    "bars": '<path d="M4 20h16"/><path d="M7 16v-4M12 16V8M17 16V5"/>',
    "bulb": '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8v.01"/>',
}


def icon(name: str) -> str:
    """An inline SVG icon from ICONS; unknown names are refused rather than drawn blank."""
    return ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true">{ICONS[name]}</svg>')


def page_header(eyebrow: str, title: str, lede: str, meta: str = "", balance: bool = False) -> None:
    """Section label, title and subtitle; ``meta`` adds a context chip (for example the reporting period).
    ``balance`` evens out the lines of a title that wraps, so no word is left alone on the last line."""
    chip = f'<div class="mi-chip">{icon("calendar")}<span>{escape(meta)}</span></div>' if meta else ""
    title_class = "mi-title mi-balance" if balance else "mi-title"
    html(f'<div class="mi-header"><div class="mi-header-text"><div class="mi-eyebrow">{escape(eyebrow)}</div>'
         f'<h1 class="{title_class}">{escape(title)}</h1><p class="mi-lede">{escape(lede)}</p></div>{chip}</div>')


def synthetic_notice() -> None:
    html(f'<div class="mi-notice" role="note">{SYNTHETIC_BANNER}</div>')


def heading(text: str) -> None:
    html(f'<h2 class="mi-h2">{escape(text)}</h2>')


def caption(text: str) -> None:
    html(f'<p class="mi-caption">{escape(text)}</p>')


def kpi_card(label: str, value: str, sub: str = "", tooltip: str = "", accent: str = "", icon_name: str = "",
             highlight: bool = False) -> str:
    """``accent`` (a #RRGGBB colour) adds a coloured top border, to tie a card to a chart series;
    ``icon_name`` (a key of ICONS) adds an icon tile beside the label; ``highlight`` (needs ``accent``) also
    tints the card and its icon in the accent colour, to draw the eye to one figure."""
    if highlight and not accent:
        raise ValueError("highlight needs an accent colour")
    attributes = f' title="{escape(tooltip)}"' if tooltip else ""
    if accent:
        if not (len(accent) == 7 and accent.startswith("#")
                and all(c in "0123456789abcdefABCDEF" for c in accent[1:])):
            raise ValueError(f"accent must be a #RRGGBB colour, got {accent!r}")
        attributes += f' style="border-top-color: {accent}; --mi-accent: {accent}"' if highlight else \
            f' style="border-top-color: {accent}"'
    sub_html = f'<div class="mi-kpi-sub">{escape(sub)}</div>' if sub else ""
    # The icon is a sibling placed by CSS grid, so the label is always immediately followed by its value.
    icon_html = f'<span class="mi-icon">{icon(icon_name)}</span>' if icon_name else ""
    css_class = ("mi-kpi mi-has-icon" if icon_name else "mi-kpi") + (" mi-highlight" if highlight else "")
    return (f'<div class="{css_class}"{attributes}>{icon_html}<div class="mi-kpi-label">{escape(label)}</div>'
            f'<div class="mi-kpi-value">{escape(value)}</div>{sub_html}</div>')


HERO_LAYOUTS = {"": "", "lead4": " mi-lead4", "two": " mi-two"}


def kpi_cards(cards: list[str], stretch: bool = False, hero: bool = False, layout: str = "",
              fill: bool = False) -> None:
    """``stretch`` lets a short row of cards fill the width instead of leaving empty columns. ``hero`` sets
    the headline grid: columns follow the width available and the number of cards (4, 5 or 6 tuned).
    ``layout`` (hero only): "lead4" puts the first four cards in one row and the rest below, wider; "two" keeps
    the cards two by two. ``fill`` (in a column) stretches the cards to the height of the row beside them."""
    if layout not in HERO_LAYOUTS or (layout and not hero):
        raise ValueError(f"unknown hero layout {layout!r}")
    extra = HERO_LAYOUTS[layout] + (" mi-fill" if fill else "")
    if hero:
        html(f'<div class="mi-kpi-wrap"><div class="mi-kpis mi-hero mi-n{len(cards)}{extra}">'
             f'{"".join(cards)}</div></div>')
    else:
        html(f'<div class="mi-kpis{" mi-stretch" if stretch else ""}{extra}">{"".join(cards)}</div>')


def panel(key: str):
    """A bordered panel (use as ``with ui.panel(key):``) for a control and the chart it drives."""
    return st.container(key=f"mi-panel-{key}")


def chart_panel(figure, key: str, note: str = "", in_panel: bool = True) -> None:
    """A chart in a bordered panel, with an optional note under it. ``key`` must be unique on the page.
    ``in_panel=False`` draws into a panel already opened with ``panel``."""
    # Streamlit's chart theme paints a transparent background in the page colour; inside a panel use the panel's.
    figure.update_layout(paper_bgcolor=charts.CARD_BG, plot_bgcolor=charts.CARD_BG)
    if not in_panel:
        title = charts.panel_title(figure)
        if title:
            # A bracketed range such as "(1-5)" never breaks at its hyphen.
            heading = re.sub(r"\(\d+-\d+\)", lambda m: f'<span class="mi-nowrap">{m.group(0)}</span>', escape(title))
            html(f'<div class="mi-chart-title">{heading}</div>')
        st.plotly_chart(figure, config=charts.PLOTLY_CONFIG, key=key)
        if note:
            caption(note)
        return
    with panel(key):
        chart_panel(figure, key, note, in_panel=False)


def spacer(rem: float = 1.0) -> None:
    html(f'<div style="height:{rem}rem"></div>')


def kpi_list_card(title: str, rows: list[tuple[str, str, str]]) -> str:
    """A card listing (name, formatted value, definition) rows."""
    body = "".join(f'<div class="mi-kv-row"><div class="mi-kv-head"><span class="mi-kv-name">{escape(name)}</span>'
                   f'<span class="mi-kv-value">{escape(value)}</span></div>'
                   f'<div class="mi-kv-def">{escape(definition)}</div></div>' for name, value, definition in rows)
    return f'<div class="mi-card"><h3>{escape(title)}</h3><div class="mi-kv">{body}</div></div>'


def takeaways(title: str, points: list[str], icon_name: str = "") -> None:
    """Points are escaped; wrap a lead phrase in **...** to bold it."""
    items = []
    for point in points:
        text = escape(point)
        if text.startswith("**") and "**" in text[2:]:
            lead, rest = text[2:].split("**", 1)
            text = f"<strong>{lead}</strong>{rest}"
        items.append(f"<li>{text}</li>")
    title_html = (icon(icon_name) if icon_name else "") + escape(title)
    html(f'<div class="mi-takeaways"><h3>{title_html}</h3><ul class="mi-list">{"".join(items)}</ul></div>')


def footer(text: str) -> None:
    html(f'<div class="mi-footer">{escape(text)}</div>')


def source_error(error: Exception) -> None:
    st.error(f"This section could not be shown because a report file is missing or invalid: {error}")


def status_card(status: dict | None) -> str:
    """The sidebar's data-status card, built from ``data.quality_status``; None means the checks could not be read."""
    if status is None:
        rows = [(charts.TEXT_SUBTLE, "Validation results could not be read")]
    elif status["failed"]:
        rows = [(charts.STATUS["critical"], f"{status['failed']} of {status['total']} SQL checks failed"),
                (charts.STATUS["critical"], f"{status['violations']:,} violations recorded")]
    else:
        rows = [(charts.STATUS["good"], f"{status['passed']} of {status['total']} SQL checks passed"),
                (charts.STATUS["good"], f"{status['violations']:,} violations recorded")]
    body = "".join(f'<div class="mi-status-row"><span class="mi-dot" style="background:{colour}"></span>'
                   f"<span>{escape(text)}</span></div>" for colour, text in rows)
    return (f'<div class="mi-status"><div class="mi-status-title">Data status</div>{body}'
            '<div class="mi-status-note">Synthetic data from the committed Module 7 run; not live.</div></div>')


ABOUT_TEXT = "Synthetic data for analytical demonstration."


def about_card() -> str:
    """The sidebar's About This Project panel: what the data is, stated plainly, on every page."""
    return (f'<div class="mi-about"><div class="mi-about-title">{icon("info")}<span>About This Project</span></div>'
            f"<p>{escape(ABOUT_TEXT)}</p>"
            '<span class="mi-about-badge">Not a live system</span></div>')
