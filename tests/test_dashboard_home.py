"""Home page tests (src/dashboard/views/home.py) and the navigation around it.

Run from the project root:
    python -m unittest discover -s tests -p test_dashboard_home.py -v

  1 Home is the default page, renders without errors and shows the agreed wording
  2 every button and card link opens the intended analytical section
  3 Home is an introduction: no charts, KPI cards, metrics or figures, and it reads no report file
  4 every photograph is stored locally, embedded with alt text and credited under the Unsplash License
  5 the former landing page is the hidden "About this dashboard" page, linked from the sidebar
  6 the synthetic-data disclaimer is in plain view on Home and in the sidebar on every page
Read-only: the committed reports are never written.
"""

from __future__ import annotations

import ast
import re
import unittest
from html import unescape

from helpers import PROJECT_ROOT

from dashboard import data, ui  # noqa: E402
from dashboard.views import home  # noqa: E402

APP = PROJECT_ROOT / "src" / "dashboard" / "app.py"
ASSETS = PROJECT_ROOT / "src" / "dashboard" / "assets" / "home"
SECTIONS = {"Executive Summary": "executive-summary", "Operations & Capacity": "operations-capacity",
            "No-Show Prediction": "noshow-prediction", "Patient Experience": "patient-experience"}


def visible_text(markup: str) -> str:
    """Page text without tags, inline styles or embedded image data."""
    markup = re.sub(r"<style.*?</style>", " ", markup, flags=re.S)
    markup = re.sub(r'src="data:[^"]+"', "", markup)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


class HomePageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from streamlit.testing.v1 import AppTest
        cls.loaded = []
        original = data.load

        def recording_load(key, *args, **kwargs):
            cls.loaded.append(key)
            return original(key, *args, **kwargs)

        data.load = recording_load
        try:
            cls.app = AppTest.from_file(str(APP), default_timeout=90).run()
        finally:
            data.load = original
        cls.main_html = " ".join(m.value for m in cls.app.main.markdown)
        cls.text = visible_text(cls.main_html)
        cls.links = [(link.proto.label, link.proto.page) for link in cls.app.main.get("page_link")]

    # 1 ------------------------------------------------------------------------------------------------------
    def test_home_is_the_default_page_and_renders_cleanly(self):
        source = APP.read_text(encoding="utf-8")
        self.assertRegex(source, r'st\.Page\(HOME_PAGE, title="Home", icon=":material/home:", default=True\)')
        self.assertEqual(source.count("default=True"), 1)
        self.assertEqual([e.message for e in self.app.exception], [])
        self.assertEqual([e.value for e in self.app.error], [])
        self.assertEqual([w.value for w in self.app.warning], [])
        self.assertIn("A Smarter Perspective on Healthcare.", self.text)     # the default run rendered Home

    def test_agreed_wording_is_shown(self):
        for phrase in ("MedInsight Analytics", home.HEADLINE, home.DESCRIPTION, home.CTA_NOTE, home.CARDS_HEADING,
                       home.BANNER_HEADING, home.BANNER_TEXT, home.FOOTER_BRAND, home.DISCLAIMER, home.PERIOD):
            self.assertIn(phrase, self.text)
        self.assertEqual(home.HEADLINE, "A Smarter Perspective on Healthcare.")
        self.assertEqual(home.DESCRIPTION, "Explore a comprehensive healthcare analytics platform designed to "
                         "understand hospital operations, appointment patterns, patient experience and predictive "
                         "insights.")
        self.assertEqual(home.DISCLAIMER, "A synthetic healthcare analytics project. Not a live hospital "
                         "information system.")
        cards = [(title, text) for title, text, *_ in home.CARDS]
        self.assertEqual(cards, [
            ("Patient Experience", "Understand patient feedback and appointment experiences."),
            ("Clinical Operations", "Explore departments, doctors and appointment activity."),
            ("Hospital Performance", "Examine capacity, demand and operational patterns."),
            ("Data Intelligence", "Use analytics, forecasting and predictive modelling.")])
        for title, text in cards:
            self.assertIn(title, self.text)
            self.assertIn(text, self.text)

    def test_page_title_is_the_only_h1(self):
        self.assertEqual(self.main_html.count("<h1"), 1)
        self.assertIn('class="mi-hero-title"', self.main_html)

    # 2 ------------------------------------------------------------------------------------------------------
    def test_buttons_open_the_executive_summary(self):
        self.assertIn(("Explore the Platform", SECTIONS["Executive Summary"]), self.links)
        self.assertIn(("Get Started", SECTIONS["Executive Summary"]), self.links)

    def test_each_card_links_to_its_section(self):
        expected = [(f"Open Section {number}", SECTIONS[section]) for *_, (_, number, section) in home.CARDS]
        self.assertEqual([link for link in self.links if link[0].startswith("Open ")], expected)
        # The section numbers match the numbered navigation in app.py.
        source = APP.read_text(encoding="utf-8")
        for *_, (page, number, _) in home.CARDS:
            key = next(k for k, v in ast.literal_eval(next(
                node.value for node in ast.parse(source).body
                if isinstance(node, ast.Assign) and node.targets[0].id == "BUILT_PAGES")).items() if v == page)
            self.assertRegex(source, rf'BUILT_PAGES\["{re.escape(key)}"\], title="{number} · ')

    def test_every_link_target_is_a_registered_page_that_opens(self):
        from streamlit.testing.v1 import AppTest
        built = ast.literal_eval(next(node.value for node in ast.parse(APP.read_text(encoding="utf-8")).body
                                      if isinstance(node, ast.Assign) and node.targets[0].id == "BUILT_PAGES"))
        targets = {home.EXECUTIVE_SUMMARY} | {page for *_, (page, _, _) in home.CARDS}
        self.assertTrue(targets <= set(built.values()), targets - set(built.values()))
        for page in sorted(targets):
            with self.subTest(page=page):
                app = AppTest.from_file(str(APP), default_timeout=90).run()
                app.switch_page(page).run()
                self.assertEqual([e.message for e in app.exception], [])
                self.assertNotIn(home.HEADLINE, visible_text(" ".join(m.value for m in app.main.markdown)))

    # 3 ------------------------------------------------------------------------------------------------------
    def test_no_charts_kpis_or_figures(self):
        self.assertEqual(len(self.app.get("plotly_chart")), 0)
        self.assertEqual(len(self.app.metric), 0)
        self.assertEqual(len(self.app.dataframe), 0)
        self.assertNotRegex(self.main_html, r'class="mi-kpis?[ "]')             # no KPI card or card row
        # The only number in the page's own text is the reporting year.
        self.assertEqual(sorted(set(re.findall(r"\d+(?:[.,]\d+)*%?", self.text))), ["2025"])

    def test_home_reads_no_report_file(self):
        # Only the sidebar's shell source is read; Home itself loads nothing from reports/.
        self.assertEqual(set(self.loaded), set(data.SHELL_SOURCE_KEYS))

    # 4 ------------------------------------------------------------------------------------------------------
    def test_photographs_are_local_embedded_and_described(self):
        photos = [home.HERO["file"]] + [card[3] for card in home.CARDS]
        self.assertEqual(len(set(photos)), 5)
        for name in photos:
            with self.subTest(photo=name):
                path = ASSETS / name
                self.assertTrue(path.is_file())
                self.assertEqual(path.read_bytes()[:3], b"\xff\xd8\xff")         # a real JPEG
                self.assertIn(home.image_uri(name), self.main_html)
        images = re.findall(r"<img\b[^>]*>", self.main_html)
        self.assertEqual(len(images), 5)
        for tag in images:
            self.assertRegex(tag, r'src="data:image/jpeg;base64,')
            self.assertRegex(tag, r'alt="[^"]{20,}"')
        self.assertNotRegex(self.main_html, r'src="https?://')                    # nothing fetched at runtime

    def test_every_image_has_a_recorded_source(self):
        credits = (ASSETS / "CREDITS.md").read_text(encoding="utf-8")
        # The hero image was generated by the project owner; the card photos are Unsplash photos.
        self.assertRegex(credits, rf"`{re.escape(home.HERO['file'])}` \| Generated by the project owner \| \S")
        self.assertIn('"Free to use under the Unsplash License"', credits)
        for name in [card[3] for card in home.CARDS]:
            self.assertRegex(credits, rf"`{re.escape(name)}` \| https://unsplash\.com/photos/\S+ \| \S")
        self.assertEqual(sorted(p.name for p in ASSETS.glob("*.jpg")),
                         sorted([home.HERO["file"]] + [card[3] for card in home.CARDS]))

    # 6 ------------------------------------------------------------------------------------------------------
    def test_disclaimer_is_in_plain_view(self):
        self.assertIn('class="mi-home-disclaimer"', self.main_html)
        self.assertNotIn("title=", re.search(r'<div class="mi-home-footer">.*?</div></div>', self.main_html).group(0))
        self.assertIn("Synthetic data", self.text)                                 # the period chip in the hero


class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from streamlit.testing.v1 import AppTest
        cls.app = AppTest.from_file(str(APP), default_timeout=90).run()
        cls.source = APP.read_text(encoding="utf-8")

    # 5 ------------------------------------------------------------------------------------------------------
    def test_about_page_is_hidden_and_linked_from_the_sidebar(self):
        self.assertRegex(self.source, r'st\.Page\(ABOUT_PAGE, title="About this dashboard", icon=":material/info:", '
                                      r'url_path="about",\s+visibility="hidden"\)')
        sidebar_links = [(link.proto.label, link.proto.page) for link in self.app.sidebar.get("page_link")]
        self.assertIn(("About this dashboard", "about"), sidebar_links)

    def test_about_page_is_the_former_landing_page(self):
        self.app.switch_page("views/about.py").run()
        try:
            text = " ".join(m.value for m in self.app.markdown)
            self.assertEqual([e.message for e in self.app.exception], [])
            self.assertIn("Executive Analytics Dashboard", text)
            self.assertEqual(text.count("mi-badge mi-live"), 8)
            self.assertIn(f"All {len(data.SOURCES)} report files", self.app.success[0].value)
        finally:
            self.app.switch_page("views/home.py").run()

    def test_navigation_lists_home_then_the_eight_sections(self):
        titles = re.findall(r'st\.Page\((?:HOME_PAGE|ABOUT_PAGE|BUILT_PAGES\["[^"]+"\]), title="([^"]+)"', self.source)
        self.assertEqual(titles[0], "Home")
        self.assertEqual([t for t in titles if re.match(r"\d · ", t)],
                         [f"{n} · {name}" for n, name in enumerate(
                             ("Executive Summary", "Operations & Capacity", "No-Shows & Booking", "Revenue & Collections",
                              "Patient Experience", "No-Show Prediction", "Forecast Accuracy",
                              "Data Quality & Methodology"), start=1)])

    # 6 ------------------------------------------------------------------------------------------------------
    def test_sidebar_about_panel_states_the_data_is_synthetic(self):
        sidebar = " ".join(m.value for m in self.app.sidebar.markdown)
        self.assertIn("About This Project", sidebar)
        self.assertIn(ui.ABOUT_TEXT, sidebar)
        self.assertIn("Not a live system", sidebar)
        self.assertIn(ui.about_card(), sidebar)


if __name__ == "__main__":
    unittest.main()
