import json
import unittest
import re
import struct
from html.parser import HTMLParser
from unittest.mock import patch
from urllib.parse import urljoin

from browser_runner import BrowserCheckHandler
from cbpi4_BrewScribe import __version__
from cbpi4_BrewScribe.assets import read_asset


class Links(HTMLParser):
    """The page's <link> elements, each as a dict of its attributes."""

    def __init__(self, page):
        super().__init__()
        self.found = []
        self.feed(page.decode("utf-8"))

    def handle_starttag(self, tag, attrs):
        if tag == "link":
            self.found.append(dict(attrs))


def png_size(data):
    """A PNG's width and height, from its header."""
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("Not a PNG")
    return struct.unpack(">II", data[16:24])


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

    def test_page_links_its_icons_and_manifest_by_relative_address(self):
        found = Links(read_asset("/").content).found
        for link in (
            {"rel": "icon", "href": "./icon.svg", "type": "image/svg+xml"},
            {"rel": "icon", "href": "./icon-32.png", "sizes": "32x32", "type": "image/png"},
            {"rel": "apple-touch-icon", "href": "./apple-touch-icon.png"},
            {"rel": "manifest", "href": "./manifest.webmanifest"},
        ):
            with self.subTest(href=link["href"]):
                self.assertIn(link, found)
                self.assertIsNotNone(read_asset(urljoin("/", link["href"])))
        self.assertEqual(png_size(read_asset("/icon-32.png").content), (32, 32))
        # The size iPhones and iPads use for a home-screen icon.
        self.assertEqual(png_size(read_asset("/apple-touch-icon.png").content), (180, 180))

    def test_every_icon_the_manifest_names_is_a_png_of_the_size_it_claims(self):
        manifest = json.loads(read_asset("/manifest.webmanifest").content)
        self.assertTrue(manifest["icons"])
        for icon in manifest["icons"]:
            with self.subTest(icon=icon["src"]):
                asset = read_asset(urljoin("/manifest.webmanifest", icon["src"]))
                self.assertIsNotNone(asset)
                self.assertEqual(asset.content_type, icon["type"])
                width, height = (int(side) for side in icon["sizes"].split("x"))
                self.assertEqual(png_size(asset.content), (width, height))


if __name__ == "__main__":
    unittest.main()
