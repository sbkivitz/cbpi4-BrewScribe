import unittest

from browser_runner import BrowserCheckHandler
from cbpi4_BrewScribe.assets import read_asset


class BrowserFixtureTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
