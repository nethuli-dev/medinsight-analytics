"""Home page: the welcome page that introduces MedInsight Analytics before the eight analytical sections.

An introduction only. It reads no report files and shows no figures, KPIs or charts: every number on the
analytical pages comes from the committed outputs in reports/, and none is repeated or summarised here.
The photographs are stock images stored with the app (assets/home/, see CREDITS.md there), embedded in the
page so nothing is fetched from an external site at runtime. All appointment data is SYNTHETIC.
"""

from __future__ import annotations

import base64
from functools import lru_cache
from html import escape
from pathlib import Path

import streamlit as st

from dashboard import charts, ui

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "home"

# Destinations, as page files relative to the main script (app.py), so every button stays inside the app.
EXECUTIVE_SUMMARY = "views/executive_summary.py"

HERO = {"file": "hero-doctor-patient.jpg",
        "alt": "A smiling doctor in a white coat showing an older patient something on a tablet as they sit side by side"}
TITLE = ("MedInsight", "Analytics")
HEADLINE = "A Smarter Perspective on Healthcare."
DESCRIPTION = ("Explore a comprehensive healthcare analytics platform designed to understand hospital operations, "
               "appointment patterns, patient experience and predictive insights.")
CTA_LABEL = "Explore the Platform"
CTA_NOTE = "Discover how data drives better healthcare decisions."
PERIOD = "2025 · Synthetic data"

CARDS_HEADING = "Understanding Healthcare from Different Perspectives"
# title, description, icon, photo, alt text, (destination page, section number, section name)
CARDS = (
    ("Patient Experience", "Understand patient feedback and appointment experiences.", "users",
     "card-patient-experience.jpg", "A nurse smiling with an elderly patient",
     ("views/patient_experience.py", 5, "Patient Experience")),
    ("Clinical Operations", "Explore departments, doctors and appointment activity.", "stethoscope",
     "card-clinical-operations.jpg", "Two doctors in white coats reviewing information on a tablet together",
     ("views/operations_capacity.py", 2, "Operations & Capacity")),
    ("Hospital Performance", "Examine capacity, demand and operational patterns.", "hospital",
     "card-hospital-performance.jpg", "A hospital reception desk and lobby with a directional sign",
     ("views/executive_summary.py", 1, "Executive Summary")),
    ("Data Intelligence", "Use analytics, forecasting and predictive modelling.", "bars",
     "card-data-intelligence.jpg", "Two clinicians reviewing medical scans on computer monitors",
     ("views/noshow_prediction.py", 6, "No-Show Prediction")),
)

BANNER_HEADING = "One Platform. Multiple Analytical Perspectives."
BANNER_TEXT = "Navigate through eight specialised sections to explore every aspect of healthcare analytics."
BANNER_CTA = "Get Started"

FOOTER_BRAND = "MedInsight Analytics | 2025"
DISCLAIMER = "A synthetic healthcare analytics project. Not a live hospital information system."

ARROW = ":material/arrow_forward:"


@lru_cache(maxsize=None)
def image_uri(filename: str) -> str:
    """A stored photograph as a data URI, so the page needs no external image host. Raises if it is missing."""
    path = ASSETS / filename
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


# ------------------------------------------------------------------------------------ markup
def hero_media() -> str:
    return (f'<div class="mi-hero-media"><img src="{image_uri(HERO["file"])}" alt="{escape(HERO["alt"])}">'
            f'<div class="mi-hero-period">{ui.icon("calendar")}<span>{escape(PERIOD)}</span></div></div>')


def hero_text() -> str:
    first, accent = TITLE
    return ('<div class="mi-hero-text">'
            f'<h1 class="mi-hero-title">{escape(first)} <span class="mi-gradient-text">{escape(accent)}</span></h1>'
            f'<p class="mi-hero-headline">{escape(HEADLINE)}</p>'
            f'<p class="mi-hero-desc">{escape(DESCRIPTION)}</p></div>')


def card_markup(title: str, text: str, icon_name: str, photo: str, alt: str) -> str:
    return (f'<div class="mi-feature"><div class="mi-feature-media"><img src="{image_uri(photo)}" '
            f'alt="{escape(alt)}" loading="lazy"></div>'
            f'<div class="mi-feature-body"><span class="mi-feature-icon">{ui.icon(icon_name)}</span>'
            f'<h3>{escape(title)}</h3><p>{escape(text)}</p></div></div>')


def card_link_label(section_number: int) -> str:
    """Short enough to stay on one line on the narrowest four-across card; the number matches the sidebar navigation."""
    return f"Open Section {section_number}"


def section_heading(text: str) -> str:
    return f'<div class="mi-rule-heading"><i class="mi-rule"></i><h2>{escape(text)}</h2><i class="mi-rule"></i></div>'


def banner_text() -> str:
    return (f'<div class="mi-banner-text"><span class="mi-banner-icon">{ui.icon("bulb")}</span>'
            f'<div><h2>{escape(BANNER_HEADING)}</h2><p>{escape(BANNER_TEXT)}</p></div></div>')


def footer() -> str:
    return (f'<div class="mi-home-footer"><div class="mi-home-disclaimer">{ui.icon("info")}'
            f'<span>{escape(DISCLAIMER)}</span></div><div class="mi-home-brand">{escape(FOOTER_BRAND)}</div></div>')


# ------------------------------------------------------------------------------------ styles
# Page-specific layout. Colours and type come from the shared tokens, so Home matches the analytical pages.
_GRADIENT = f"linear-gradient(120deg, {charts.ACCENT_VIOLET}, #2F6BE0)"   # white label clears 4.5:1 at both ends
HOME_CSS = f"""
<style>
  /* ---- Hero: text on the left, photograph on the right, fading into the navy surface ---- */
  .st-key-mi-home-hero {{ position: relative; overflow: hidden; border-radius: 1.1rem; border: 1px solid {charts.BORDER};
      background: radial-gradient(120% 140% at 0% 0%, #142046 0%, {charts.CARD_BG} 45%, {charts.PAGE_BG} 100%);
      min-height: 470px; padding: 3.4rem 2.6rem 2.6rem; gap: 0 !important; justify-content: center;
      box-shadow: 0 18px 44px rgba(0, 0, 0, 0.35); }}
  .st-key-mi-home-hero > div:has(.mi-hero-media) {{ position: absolute; inset: 0 0 0 auto; width: 58%; margin: 0; }}
  .st-key-mi-home-hero > div:not(:has(.mi-hero-media)) {{ position: relative; z-index: 1; max-width: 50%; }}
  .mi-hero-media {{ position: absolute; inset: 0; }}
  .mi-hero-media img {{ width: 100%; height: 100%; object-fit: cover; object-position: 0% 30%;   /* keeps the patient, the doctor and the tablet in frame */ display: block;
      -webkit-mask-image: linear-gradient(90deg, transparent 0%, transparent 15%, #000 34%);
      mask-image: linear-gradient(90deg, transparent 0%, transparent 15%, #000 34%); }}   /* nothing of the photo under the text column */
  .mi-hero-media::before {{ content: ""; position: absolute; inset: 0; z-index: 1; pointer-events: none;
      background: linear-gradient(0deg, rgba(10, 15, 28, 0.5) 0%, rgba(10, 15, 28, 0) 32%); }}
  .mi-hero-period {{ position: absolute; top: 1rem; right: 1rem; z-index: 2; height: auto !important;
      display: inline-flex; align-items: center; gap: 0.45rem; padding: 0.45rem 0.8rem; border-radius: 999px;
      background: rgba(10, 15, 28, 0.78); border: 1px solid rgba(255, 255, 255, 0.16); color: {charts.TEXT};
      font-size: 0.82rem; font-weight: 600; backdrop-filter: blur(6px); }}
  .mi-hero-period svg {{ width: 16px; height: 16px; color: {charts.ELECTRIC_BLUE}; }}
  h1.mi-hero-title {{ color: #FFFFFF; font-size: clamp(2.2rem, 3.2vw, 3.5rem) !important; font-weight: 750 !important;
      line-height: 1.05 !important; letter-spacing: -0.02em; margin: 0 0 0.7rem !important; padding: 0 !important; }}
  .mi-gradient-text {{ background: linear-gradient(90deg, {charts.ELECTRIC_BLUE}, {charts.SOFT_PURPLE});
      -webkit-background-clip: text; background-clip: text; color: transparent; }}
  .mi-hero-headline {{ color: {charts.TEXT}; font-size: clamp(1.25rem, 2vw, 1.7rem) !important; font-weight: 600;
      line-height: 1.25 !important; margin: 0 0 1rem !important; }}
  .mi-hero-desc {{ color: {charts.TEXT_MUTED}; font-size: 1.05rem !important; line-height: 1.6 !important;
      margin: 0 0 1.6rem !important; max-width: 34rem; }}
  .st-key-mi-home-cta {{ align-items: center !important; gap: 1.1rem !important; flex-wrap: nowrap !important; }}
  .st-key-mi-home-cta > div:last-child {{ flex: 1 1 auto; min-width: 0; width: auto !important; }}
  .mi-cta-note {{ color: {charts.TEXT_MUTED}; font-size: 0.9rem; line-height: 1.45; border-left: 1px solid {charts.BORDER};
      padding-left: 1.1rem; max-width: 15rem; }}

  /* ---- Buttons: the page links styled as gradient pills ---- */
  .st-key-mi-home-cta [data-testid="stPageLink"] a, .st-key-mi-home-banner [data-testid="stPageLink"] a {{
      background: {_GRADIENT}; border-radius: 999px; padding: 0.72rem 1.4rem; border: 0;
      box-shadow: 0 10px 26px rgba(111, 92, 242, 0.42); transition: transform 0.15s ease, box-shadow 0.15s ease; }}
  .st-key-mi-home-cta [data-testid="stPageLink"] a:hover, .st-key-mi-home-banner [data-testid="stPageLink"] a:hover {{
      transform: translateY(-1px); box-shadow: 0 14px 32px rgba(111, 92, 242, 0.55); background: {_GRADIENT}; }}
  .st-key-mi-home-cta [data-testid="stPageLink"] a *, .st-key-mi-home-banner [data-testid="stPageLink"] a * {{
      color: #FFFFFF !important; font-weight: 650; font-size: 1rem; }}
  [data-testid="stPageLink"] a:focus-visible {{ outline: 2px solid {charts.ELECTRIC_BLUE}; outline-offset: 3px; }}

  /* ---- Section heading with rules either side ---- */
  .mi-rule-heading {{ display: flex; align-items: center; gap: 1.1rem; margin: 2.4rem 0 1.2rem; }}
  .mi-rule-heading .mi-rule {{ flex: 1 1 2rem; height: 1px; background: linear-gradient(90deg, transparent, {charts.BORDER}); }}
  .mi-rule-heading .mi-rule:last-child {{ background: linear-gradient(90deg, {charts.BORDER}, transparent); }}
  .mi-rule-heading h2 {{ color: {charts.TEXT}; font-size: clamp(1.15rem, 1.8vw, 1.45rem) !important; font-weight: 650 !important;
      text-align: center; margin: 0 !important; padding: 0 !important; text-wrap: balance; }}

  /* ---- Feature cards: four across, two across, then one ---- */
  .st-key-mi-home-cards [data-testid="stHorizontalBlock"] {{ display: grid !important; gap: 1.1rem !important;
      grid-template-columns: repeat(4, minmax(0, 1fr)); }}
  @container mi-main (max-width: 900px) {{
      .st-key-mi-home-cards [data-testid="stHorizontalBlock"] {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
  @container mi-main (max-width: 520px) {{
      .st-key-mi-home-cards [data-testid="stHorizontalBlock"] {{ grid-template-columns: minmax(0, 1fr); }}
      .mi-feature-media {{ aspect-ratio: 2 / 1; }} }}
  .st-key-mi-home-cards [data-testid="stColumn"] {{ width: auto !important; min-width: 0 !important; }}
  .st-key-mi-home-cards [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] {{
      flex: 1 1 auto; }}   /* each card fills its column, so a row of cards shares one height */
  div[class*="st-key-mi-home-card-"] {{ height: 100%; background: {charts.CARD_BG}; border: 1px solid {charts.BORDER};
      border-radius: 1rem; overflow: hidden; gap: 0 !important; box-shadow: 0 12px 30px rgba(0, 0, 0, 0.3);
      transition: border-color 0.15s ease, transform 0.15s ease; }}
  div[class*="st-key-mi-home-card-"]:hover {{ border-color: rgba(111, 92, 242, 0.6); transform: translateY(-2px); }}
  div[class*="st-key-mi-home-card-"] > div:has([data-testid="stPageLink"]) {{ margin-top: auto; }}   /* link at the card foot */
  .mi-feature-media {{ aspect-ratio: 16 / 10; overflow: hidden; }}
  .mi-feature-media img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
  .mi-feature-body {{ position: relative; padding: 2rem 1.15rem 0.4rem; }}
  .mi-feature-icon {{ position: absolute; top: -1.55rem; left: 1.1rem; width: 3.1rem; height: 3.1rem; border-radius: 50%;
      display: grid; place-items: center; background: {_GRADIENT}; color: #FFFFFF;
      border: 3px solid {charts.CARD_BG}; box-shadow: 0 6px 16px rgba(0, 0, 0, 0.35); }}
  .mi-feature-icon svg {{ width: 22px; height: 22px; }}
  .mi-feature h3 {{ color: {charts.TEXT}; font-size: clamp(0.98rem, 1.1vw, 1.1rem) !important; font-weight: 650 !important; line-height: 1.3 !important;
      margin: 0 0 0.35rem !important; padding: 0 !important; }}
  .mi-feature p {{ color: {charts.TEXT_MUTED}; font-size: 0.93rem !important; line-height: 1.5 !important; margin: 0 !important; }}
  div[class*="st-key-mi-home-card-"] [data-testid="stPageLink"] {{ padding: 0.75rem 1.15rem 1.05rem; }}
  div[class*="st-key-mi-home-card-"] [data-testid="stPageLink"] a {{ padding: 0.2rem 0; background: transparent; }}
  div[class*="st-key-mi-home-card-"] [data-testid="stPageLink"] a * {{ color: {charts.ELECTRIC_BLUE} !important;
      font-size: 0.88rem; font-weight: 600; white-space: normal !important; overflow: visible !important;
      text-overflow: clip !important; }}   /* long section names wrap instead of being cut off */

  /* ---- Bottom banner ---- */
  .st-key-mi-home-banner {{ margin-top: 2.2rem; border-radius: 1rem; border: 1px solid rgba(111, 92, 242, 0.45);
      padding: 1.5rem 1.8rem; align-items: center !important; justify-content: space-between !important; gap: 1.2rem !important;
      background:
        radial-gradient(60% 160% at 85% 50%, rgba(111, 92, 242, 0.38), transparent 70%),
        radial-gradient(40% 120% at 10% 120%, rgba(61, 123, 242, 0.30), transparent 70%),
        repeating-linear-gradient(115deg, rgba(255, 255, 255, 0.025) 0 2px, transparent 2px 22px),
        linear-gradient(90deg, #121B3A, #17153D); }}
  .st-key-mi-home-banner > div:has(.mi-banner-text) {{ flex: 1 1 26rem; }}
  .mi-banner-text {{ display: flex; align-items: center; gap: 1.3rem; }}
  .mi-banner-icon {{ flex: none; width: 3.3rem; height: 3.3rem; display: grid; place-items: center; color: {charts.SOFT_PURPLE};
      border-right: 1px solid rgba(255, 255, 255, 0.18); padding-right: 1.3rem; box-sizing: content-box; }}
  .mi-banner-icon svg {{ width: 34px; height: 34px; }}
  .mi-banner-text h2 {{ color: #FFFFFF; font-size: clamp(1.1rem, 1.7vw, 1.35rem) !important; font-weight: 650 !important;
      line-height: 1.3 !important; margin: 0 0 0.25rem !important; padding: 0 !important; }}
  .mi-banner-text p {{ color: {charts.TEXT_MUTED}; font-size: 0.98rem !important; line-height: 1.5 !important; margin: 0 !important; }}

  /* ---- Footer: the synthetic-data disclaimer stays in plain view ---- */
  .mi-home-footer {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.6rem 1.5rem;
      margin-top: 1.6rem; padding: 0.9rem 1.1rem; border-radius: 0.8rem; border: 1px solid {charts.BORDER};
      background: {charts.CARD_BG}; }}
  .mi-home-disclaimer {{ display: flex; align-items: center; gap: 0.6rem; color: {charts.TEXT}; font-size: 0.92rem; }}
  .mi-home-disclaimer svg {{ width: 20px; height: 20px; flex: none; color: {charts.NOTICE_AMBER}; }}
  .mi-home-brand {{ color: {charts.TEXT_MUTED}; font-size: 0.88rem; }}

  /* ---- Narrow content area (phones, or a tablet with the sidebar open): the photo sits above the text ---- */
  @container mi-main (max-width: 760px) {{
      .st-key-mi-home-hero {{ padding: 0 1.25rem 1.6rem; min-height: 0; }}
      .st-key-mi-home-hero > div:has(.mi-hero-media) {{ position: relative; inset: auto; height: 230px;
          width: calc(100% + 2.5rem) !important; max-width: none; margin: 0 -1.25rem 1.4rem; }}
      .st-key-mi-home-hero > div:not(:has(.mi-hero-media)) {{ max-width: none; }}
      .mi-hero-media img {{ -webkit-mask-image: linear-gradient(0deg, transparent 0%, #000 45%);
                            mask-image: linear-gradient(0deg, transparent 0%, #000 45%); }}
      .mi-hero-period {{ top: auto; right: auto; bottom: 0.75rem; left: 1.25rem; }}   /* clear of the faces, on the faded edge */
      .st-key-mi-home-cta {{ flex-wrap: wrap !important; margin-top: 0.4rem; }}
      .mi-hero-desc {{ font-size: 1rem !important; margin-bottom: 1.2rem !important; }}
      .mi-cta-note {{ border-left: 0; padding-left: 0; max-width: none; }}
      .st-key-mi-home-banner {{ padding: 1.2rem; }}
      .mi-banner-icon {{ display: none; }} }}
</style>
"""


# ------------------------------------------------------------------------------------ page
def render() -> None:
    ui.html(HOME_CSS)

    with st.container(key="mi-home-hero"):
        ui.html(hero_media())
        ui.html(hero_text())
        with st.container(key="mi-home-cta", horizontal=True):
            st.page_link(EXECUTIVE_SUMMARY, label=CTA_LABEL, icon=ARROW, icon_position="right")
            ui.html(f'<div class="mi-cta-note">{escape(CTA_NOTE)}</div>')

    ui.html(section_heading(CARDS_HEADING))
    with st.container(key="mi-home-cards"):
        for number, (column, card) in enumerate(zip(st.columns(len(CARDS)), CARDS), start=1):
            title, text, icon_name, photo, alt, (page, section_number, _section) = card
            with column, st.container(key=f"mi-home-card-{number}"):
                ui.html(card_markup(title, text, icon_name, photo, alt))
                st.page_link(page, label=card_link_label(section_number), icon=ARROW, icon_position="right")

    with st.container(key="mi-home-banner", horizontal=True):
        ui.html(banner_text())
        st.page_link(EXECUTIVE_SUMMARY, label=BANNER_CTA, icon=ARROW, icon_position="right")

    ui.html(footer())


if __name__ == "__main__":
    render()
