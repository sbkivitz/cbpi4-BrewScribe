"""Times of day: BrewScribe's page and its report write them by one rule, following CraftBeerPi's clock setting."""

import json
import shutil
import subprocess
import unittest
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from cbpi4_BrewScribe.time_of_day import clock_text, read_clock_format

WEB = Path(__file__).resolve().parents[1] / "cbpi4_BrewScribe" / "web"
# Each moment's time of day in 12-hour form, then with seconds, then the same two in 24-hour form.
FORMS = {
    (0, 0, 0): ("12:00 AM", "12:00:00 AM", "00:00", "00:00:00"),
    (0, 5, 0): ("12:05 AM", "12:05:00 AM", "00:05", "00:05:00"),
    (7, 0, 0): ("7:00 AM", "7:00:00 AM", "07:00", "07:00:00"),
    (12, 0, 0): ("12:00 PM", "12:00:00 PM", "12:00", "12:00:00"),
    (12, 30, 0): ("12:30 PM", "12:30:00 PM", "12:30", "12:30:00"),
    (23, 15, 40): ("11:15 PM", "11:15:40 PM", "23:15", "23:15:40"),
    (23, 59, 59): ("11:59 PM", "11:59:59 PM", "23:59", "23:59:59"),
}
CASES = [(moment, setting, seconds)
         for moment in FORMS for setting in ("12-hour", "24-hour") for seconds in (False, True)]


class TimeOfDayTests(unittest.TestCase):
    def node(self, script, *arguments):
        """What a script, run as a module in Node.js with these arguments, printed as JSON."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("Needs Node.js to run BrewScribe's page code")
        result = subprocess.run([node, "--input-type=module", "-e", script, *arguments],
                                capture_output=True, text=True, timeout=60, check=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(result.stdout)

    def test_the_report_writes_each_time_of_day_in_both_forms(self):
        for (moment, setting, seconds), written in zip(CASES, [text for forms in FORMS.values() for text in forms]):
            with self.subTest(moment=moment, setting=setting, seconds=seconds):
                self.assertEqual(clock_text(time(*moment), setting, seconds), written)
        # A moment already in its time zone gives its own hour, and no moment gives no time.
        evening = datetime(2026, 11, 22, 22, 41, 7, tzinfo=timezone.utc).astimezone(timezone(timedelta(hours=-8)))
        self.assertEqual(clock_text(evening, "12-hour", seconds=True), "2:41:07 PM")
        self.assertEqual(clock_text(evening, "24-hour"), "14:41")
        self.assertEqual(clock_text(None, "12-hour"), "")

    def test_the_page_writes_each_time_of_day_as_the_report_does(self):
        script = ("const page = await import(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2])"
                  ".map(([[hour, minute, second], setting, seconds]) => page.clockText(hour, minute, second, setting, "
                  "seconds))));")
        page = self.node(script, (WEB / "math.js").as_uri(), json.dumps(CASES))
        self.assertEqual(page, [clock_text(time(*moment), setting, seconds) for moment, setting, seconds in CASES])

    def test_the_page_and_the_server_read_the_clock_setting_alike(self):
        settings = ["12-hour", "24-hour", "12-HOUR", "24-Hour", " 12-hour", "12-hour ", "12h", "24", "", None, 12, True,
                    ["12-hour"]]
        script = ("const page = await import(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2])"
                  ".map(page.readClockFormat)));")
        page = self.node(script, (WEB / "math.js").as_uri(), json.dumps(settings))
        server = [read_clock_format(setting) for setting in settings]
        self.assertEqual(page, server)
        # As CraftBeerPi reads it: exactly "12-hour" is 12-hour; anything else, or no setting, is 24-hour.
        self.assertEqual(server, ["12-hour"] + ["24-hour"] * 12)


if __name__ == "__main__":
    unittest.main()
