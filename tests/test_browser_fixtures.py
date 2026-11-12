import unittest
import re
from unittest.mock import patch

from browser_runner import BrowserCheckHandler
from cbpi4_BrewScribe import __version__
from cbpi4_BrewScribe.assets import read_asset


class BrowserFixtureTests(unittest.TestCase):
    def test_dashboard_displays_the_installed_package_version(self):
        page = read_asset("/").content
        self.assertIn(b'id="app-version"', page)
        self.assertIn(f"Local pre-alpha &middot; {__version__}".encode(), page)
        self.assertNotIn(b"{{app_version}}", page)

    def test_version_badge_follows_future_package_versions(self):
        with patch("cbpi4_BrewScribe.assets.__version__", "9.8.7.dev6"):
            self.assertIn(b"Local pre-alpha &middot; 9.8.7.dev6", read_asset("/").content)

    def test_page_says_where_craftbeerpi_is_only_when_served_inside_it(self):
        self.assertIn(b'<meta name="brewscribe-craftbeerpi" content="">', read_asset("/").content)
        self.assertIn(b'<meta name="brewscribe-craftbeerpi" content="../">',
                      read_asset("/", craftbeerpi_root="../").content)
        self.assertIn(b'content="&quot;&gt;&lt;x"', read_asset("/", craftbeerpi_root='"><x').content)
        self.assertIn(b'<meta name="brewscribe-brew-day" content="">', read_asset("/").content)
        self.assertIn(b'<meta name="brewscribe-brew-day" content="../cbpi_ui/static/index.html">',
                      read_asset("/", brew_day_page="../cbpi_ui/static/index.html").content)
        self.assertIn(b'<meta name="brewscribe-brew-day" content="&quot;&gt;&lt;x">',
                      read_asset("/", brew_day_page='"><x').content)

    def test_isolated_dashboard_identifies_fake_data_in_title_and_page(self):
        page = BrowserCheckHandler.dashboard()
        self.assertIn(b"<title>BrewScribe - isolated test data</title>", page.content)
        self.assertIn(b'id="test-fixture-banner"', page.content)
        self.assertIn(b"fake vessels", page.content)
        self.assertIn(b"not your CraftBeerPi brew log", page.content)
        self.assertIn(b'id="entry-form"', page.content)

    def test_fixture_warning_does_not_change_the_real_dashboard(self):
        original = read_asset("/").content
        BrowserCheckHandler.dashboard()
        self.assertEqual(read_asset("/").content, original)
        self.assertNotIn(b"test-fixture-banner", original)
        self.assertIn(b"<title>BrewScribe</title>", original)

    def test_every_font_stylesheet_url_has_a_local_asset_and_unknown_paths_are_rejected(self):
        css = read_asset("/fonts/barlow.css").content.decode()
        names = re.findall(r"url\(\./([^)]+)\)", css)
        self.assertEqual(len(names), 18)
        self.assertNotIn("https:", css)
        for name in names:
            with self.subTest(font=name):
                self.assertEqual(read_asset(f"/fonts/{name}").content_type, "font/woff2")
        for path in ("/fonts/../store.py", "/fonts/../../pyproject.toml", "/fonts/unknown.css"):
            self.assertIsNone(read_asset(path))


if __name__ == "__main__":
    unittest.main()
