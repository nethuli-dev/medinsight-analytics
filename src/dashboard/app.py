"""MedInsight Analytics: executive dashboard (Streamlit). Entry point: navigation, the sidebar and the About page.

Run from the repository root, so Streamlit finds .streamlit/config.toml:
    venv/bin/streamlit run src/dashboard/app.py

A presentation layer alongside the Power BI report (Module 8). It reads only the committed outputs in
reports/ and never recalculates or invents figures. All appointment data is SYNTHETIC.

Home (views/home.py) is the default page: a welcome page with no figures. The overview below, which explains
how the dashboard works and checks every source, is the hidden "About this dashboard" page (views/about.py).
"""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

import streamlit as st

SRC_DIR = Path(__file__).resolve().parents[1]
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from dashboard import charts, data, ui  # noqa: E402
from dashboard.ui import APP_TITLE, html  # noqa: E402

# The eight analytical sections. Sources are paths under reports/.
PLANNED_SECTIONS = (
    ("Executive Summary", "Headline KPIs with their stored definitions and units, and network-level "
     "monthly trends for 2025.", ("sql/overall_kpis.csv", "sql/monthly_trends.csv")),
    ("Operations & Capacity", "Booking, attended and clinical-time utilisation (clinical time assumes "
     "30-minute slots) by branch, department, clinic, doctor and month, with the network capacity KPIs.",
     ("sql/branch_performance.csv", "sql/department_utilisation.csv", "sql/department_performance.csv",
      "sql/branch_department_matrix.csv", "sql/doctor_utilisation.csv", "sql/overall_kpis.csv",
      "sql/monthly_trends.csv")),
    ("No-Shows & Booking Behaviour", "The two no-show rates, no-show rates by booking lead time and by one "
     "factor at a time, and lead time by department. Descriptive patterns, not causes.",
     ("sql/no_show_by_factor.csv", "sql/lead_time_bands.csv", "sql/lead_time_by_department.csv",
      "sql/overall_kpis.csv")),
    ("Revenue & Collections", "Billed, collected and pending amounts by month and one breakdown at a time, and "
     "the estimated potential billing linked to no-shows, which is an estimate, not confirmed lost revenue.",
     ("sql/revenue_breakdown.csv", "sql/estimated_noshow_billing_by_dept.csv", "sql/monthly_trends.csv",
      "sql/overall_kpis.csv")),
    ("Patient Experience", "Average satisfaction of survey respondents with its response count and rate, by "
     "branch and by month, and waiting and consultation times. Satisfaction covers survey respondents only.",
     ("sql/overall_kpis.csv", "sql/branch_performance.csv", "sql/monthly_trends.csv",
      "sql/data_quality_checks.csv")),
    ("No-Show Prediction", "How well the Module 4 model ranks no-shows on held-out test bookings, compared "
     "with a lead-time-only baseline it does not outperform. Evaluation only: no patient-level risk scores.",
     ("noshow/final_test_metrics.json", "noshow/threshold_comparison_test.csv", "noshow/subgroup_evaluation.csv",
      "noshow/feature_importance_permutation.csv")),
    ("Forecast Accuracy", "Test-period accuracy of the Module 5 demand forecasts at network, branch, department "
     "and clinic level, with forecast versus actual bookings. A 2025 historical backtest, not a forecast of future "
     "demand.",
     ("forecasting/final_test_metrics.json", "forecasting/model_comparison_test.csv",
      "forecasting/metrics_by_series_test.csv", "forecasting/metrics_by_horizon_test.csv",
      "forecasting/forecasts_selected_test.csv")),
    ("Data Quality & Methodology", "Provenance of the synthetic dataset and the separate, unanalysed Brazil "
     "dataset, the 67 SQL data-quality checks and source checksums, the analytical workflow and the documented "
     "limitations.",
     ("sql/data_quality_checks.csv", "sql/sql_run_summary.json", "sql/overall_kpis.csv",
      "noshow/final_test_metrics.json", "forecasting/final_test_metrics.json")),
)

# Sections that have been built: title -> page file, relative to this file.
BUILT_PAGES = {"Executive Summary": "views/executive_summary.py",
               "Operations & Capacity": "views/operations_capacity.py",
               "No-Shows & Booking Behaviour": "views/no_shows_booking.py",
               "Revenue & Collections": "views/revenue_collections.py",
               "Patient Experience": "views/patient_experience.py",
               "No-Show Prediction": "views/noshow_prediction.py",
               "Forecast Accuracy": "views/forecast_accuracy.py",
               "Data Quality & Methodology": "views/data_quality_methodology.py"}
HOME_PAGE = "views/home.py"
ABOUT_PAGE = "views/about.py"


def section_cards() -> str:
    cards = []
    for number, (title, summary, sources) in enumerate(PLANNED_SECTIONS, start=1):
        files = "<br>".join("<code>" + escape(f"reports/{path}").replace("/", "/<wbr>").replace("_", "_<wbr>")
                            + "</code>" for path in sources)
        cards.append(f'<div class="mi-card"><span class="mi-num">SECTION {number}</span>'
                     f"<h3>{escape(title)}</h3><p>{escape(summary)}</p><p>{files}</p>"
                     + ('<span class="mi-badge mi-live">Available</span>' if title in BUILT_PAGES
                        else '<span class="mi-badge">Planned</span>') + "</div>")
    return f'<div class="mi-grid">{"".join(cards)}</div>'


def model_caveat() -> str:
    """The no-show model caveat, with both ROC-AUC values read from the committed report."""
    metrics = data.load("ns_final_test_metrics")
    model = metrics["test_metrics"]["roc_auc"]
    baseline = metrics["test_baselines"]["baseline_lead_time_only"]["roc_auc"]
    return (f"<strong>No-show prediction is modest.</strong> On held-out test data the selected model scores a "
            f"ROC-AUC of {model:.3f}, while a rule using booking lead time alone scores {baseline:.3f}.")


def overview() -> None:
    html('<div class="mi-eyebrow">Healthcare appointment analytics</div>'
         '<h1 class="mi-title">Executive Analytics Dashboard</h1>'
         '<p class="mi-lede">A presentation layer for the MedInsight Analytics project: appointment demand, '
         "no-shows, capacity, revenue, patient experience and model performance across a four-branch hospital "
         "network in 2025. It sits alongside the Power BI report, which is built from the same validated SQL and "
         "forecasting outputs.</p>")
    ui.synthetic_notice()

    html('<h2 class="mi-h2">How this dashboard works</h2>')
    blocks = (
        ("Source of every figure", "Each value is read from the committed outputs in <code>reports/</code>, "
         "produced by the SQL, forecasting and no-show modules; values are recalculated only to check them. "
         "Section 8 also quotes provenance facts from the committed data documentation."),
        ("Same numbers as Power BI", "The Power BI report (Module 8) is built from the same SQL and forecasting "
         "outputs. The no-show model evaluation and the methodology page appear only here. This dashboard is an "
         "additional view, not a replacement."),
        ("Missing data is shown, not hidden", "If a report file is missing or has unexpected columns, "
         "the dashboard shows an error. It never substitutes sample or default values."),
    )
    html('<div class="mi-grid">' + "".join(f'<div class="mi-card"><h3>{title}</h3><p>{text}</p></div>'
                                           for title, text in blocks) + "</div>")

    html('<h2 class="mi-h2">Analytical sections</h2>')
    html(section_cards())

    html('<h2 class="mi-h2">Reading the results responsibly</h2>')
    try:
        caveat = model_caveat()
    except data.DataSourceError as error:
        caveat = "<strong>No-show prediction is modest.</strong> (Model metrics could not be loaded.)"
        st.error(f"Could not load the no-show test metrics: {error}")
    html('<ul class="mi-list">'
         f"<li>{caveat}</li>"
         "<li><strong>Forecasts are historical backtests.</strong> They measure how well 2025 demand could have "
         "been predicted; they are not predictions of future demand.</li>"
         "<li><strong>Potential no-show billing is an estimate</strong>, not confirmed lost revenue.</li>"
         "<li><strong>Satisfaction reflects survey respondents only</strong>, so it may not represent every "
         "patient.</li>"
         "<li><strong>Rates are never added or averaged across rows</strong>; breakdowns are shown one factor "
         "or dimension at a time, because they describe the same bookings.</li>"
         "<li><strong>Not included:</strong> the experimental operations-optimisation results (Module 6).</li>"
         "</ul>")

    html('<h2 class="mi-h2">Data sources</h2>')
    results = data.check_sources()
    available = sum(result["ok"] for result in results)
    if available == len(results):
        st.success(f"All {len(results)} report files the dashboard uses are present and have the expected columns.")
    else:
        st.error(f"{len(results) - available} of {len(results)} report files are missing or invalid. "
                 "The affected sections will show an error instead of data.")
    with st.expander("Show every source file"):
        st.dataframe([{"File": r["path"], "Status": "OK" if r["ok"] else "Problem", "Detail": r["message"]}
                      for r in results], hide_index=True, width="stretch")

    unbuilt = [title for title, _, _ in PLANNED_SECTIONS if title not in BUILT_PAGES]
    ui.footer(data.SYNTHETIC_NOTE + (" Sections marked Planned are not yet built." if unbuilt else ""))


# Brand mark: a pulse line on a violet tile, with the product name. Plain SVG, so no image file or font download.
_MARK = (f'<rect width="36" height="36" rx="9" fill="{charts.ACCENT_VIOLET}"/>'
         '<path d="M7 19h5l3-7 5 13 3-6h6" fill="none" stroke="#FFFFFF" stroke-width="2.4" '
         'stroke-linecap="round" stroke-linejoin="round"/>')
LOGO_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 196 36">' + _MARK
            + f'<text x="46" y="24.5" fill="{charts.TEXT}" font-family="Helvetica, Arial, sans-serif" '
            'font-size="19" font-weight="700">MedInsight</text></svg>')
ICON_SVG = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 36 36">{_MARK}</svg>'


def data_status() -> dict | None:
    """The recorded data-quality results for the sidebar, or None if they cannot be read or contradict
    themselves. Section 8 reports the details and any error; the sidebar never raises."""
    try:
        return data.quality_status(data.load(data.SHELL_SOURCE_KEYS[0]))
    except (data.DataSourceError, ValueError, TypeError, KeyError):
        return None


def sidebar() -> None:
    with st.sidebar:
        # Rendered with st.html, outside the page's own markdown: these figures come from data_quality_checks.csv
        # through data.quality_status and are tested in tests/test_dashboard.py.
        st.html(ui.status_card(data_status()))
        st.page_link(BUILT_PAGES["Data Quality & Methodology"], label="View data quality checks",
                     icon=":material/fact_check:")
        html(ui.about_card())
        st.page_link(ABOUT_PAGE, label="About this dashboard", icon=":material/info:")
        html(f'<p style="color:{charts.TEXT_SUBTLE};font-size:0.8rem;line-height:1.5;margin:0.75rem 0 0">'
             "Executive dashboard. All data is synthetic.</p>")
        planned = [(number, title) for number, (title, _, _) in enumerate(PLANNED_SECTIONS, start=1)
                   if title not in BUILT_PAGES]
        if planned:
            st.caption("Coming next")
            html('<ol class="mi-list" style="font-size:0.9rem">'
                 + "".join(f'<li value="{number}">{escape(title)}</li>' for number, title in planned) + "</ol>")


def main() -> None:
    st.set_page_config(page_title=f"{APP_TITLE} · Executive Dashboard", page_icon=":material/monitor_heart:",
                       layout="wide", initial_sidebar_state="auto")
    ui.apply_style()
    st.logo(LOGO_SVG, size="large", icon_image=ICON_SVG)
    page = st.navigation({
        "Home": [st.Page(HOME_PAGE, title="Home", icon=":material/home:", default=True),
                 st.Page(ABOUT_PAGE, title="About this dashboard", icon=":material/info:", url_path="about",
                         visibility="hidden")],
        "Analysis": [st.Page(BUILT_PAGES["Executive Summary"], title="1 · Executive Summary",
                             icon=":material/insights:", url_path="executive-summary"),
                     st.Page(BUILT_PAGES["Operations & Capacity"], title="2 · Operations & Capacity",
                             icon=":material/event_available:", url_path="operations-capacity"),
                     st.Page(BUILT_PAGES["No-Shows & Booking Behaviour"], title="3 · No-Shows & Booking",
                             icon=":material/event_busy:", url_path="no-shows-booking"),
                     st.Page(BUILT_PAGES["Revenue & Collections"], title="4 · Revenue & Collections",
                             icon=":material/payments:", url_path="revenue-collections"),
                     st.Page(BUILT_PAGES["Patient Experience"], title="5 · Patient Experience",
                             icon=":material/sentiment_satisfied:", url_path="patient-experience"),
                     st.Page(BUILT_PAGES["No-Show Prediction"], title="6 · No-Show Prediction",
                             icon=":material/model_training:", url_path="noshow-prediction"),
                     st.Page(BUILT_PAGES["Forecast Accuracy"], title="7 · Forecast Accuracy",
                             icon=":material/query_stats:", url_path="forecast-accuracy"),
                     st.Page(BUILT_PAGES["Data Quality & Methodology"], title="8 · Data Quality & Methodology",
                             icon=":material/fact_check:", url_path="data-quality-methodology")],
    })
    sidebar()
    page.run()


# Streamlit runs this file as the main script; views/about.py imports it only for overview().
if __name__ == "__main__":
    main()
