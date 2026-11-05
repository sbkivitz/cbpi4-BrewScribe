import http.client
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import Mock, patch

from cbpi4_BrewScribe.__main__ import DevelopmentServer
from cbpi4_BrewScribe.host import HostSignInRequired, ReadOnlyCraftBeerPi, session_cookie
from cbpi4_BrewScribe.store import BrewDayStore


class ReminderAuthTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.hits = []
        hits = self.hits

        class ProtectedHost(BaseHTTPRequestHandler):
            def do_GET(handler):
                cookie = handler.headers.get("Cookie")
                hits.append((handler.path, cookie))
                if handler.path == "/brewscribe/api/reminder":
                    if cookie not in {"AIOHTTP_SESSION=browser-one", "AIOHTTP_SESSION=browser-two"}:
                        handler.send_response(403)
                        handler.end_headers()
                        return
                    body = json.dumps({"enabled": True, "state": "waiting_for_mash_in"}).encode()
                    handler.send_response(200)
                    handler.send_header("Content-Type", "application/json")
                    handler.send_header("Set-Cookie", cookie + "-renewed; Path=/; HttpOnly")
                    handler.send_header("Set-Cookie", "unrelated=never-copy; Path=/")
                    handler.end_headers()
                    handler.wfile.write(body)
                    return
                handler.send_response(302)
                handler.send_header("Location", "https://example.invalid/")
                handler.end_headers()

            def log_message(handler, *_args):
                pass

        self.host_server = ThreadingHTTPServer(("127.0.0.1", 0), ProtectedHost)
        self.host_thread = threading.Thread(target=self.host_server.serve_forever)
        self.host_thread.start()
        self.host = ReadOnlyCraftBeerPi(f"http://127.0.0.1:{self.host_server.server_port}")
        self.server = DevelopmentServer(0, BrewDayStore(Path(self.directory.name) / "proxy.sqlite3"),
                                        reminder_client=self.host)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        for server, thread in ((self.server, self.thread), (self.host_server, self.host_thread)):
            server.shutdown()
            thread.join(timeout=10)
            server.server_close()
            self.assertFalse(thread.is_alive())

    def request(self, cookie=None, path="/api/reminder", method="GET", hostname="127.0.0.1"):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            headers = {"Host": f"{hostname}:{self.server.server_port}"}
            if cookie is not None:
                headers["Cookie"] = cookie
            connection.request(method, path, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read()), response.getheaders()
        finally:
            connection.close()

    def test_browser_session_is_forwarded_only_to_the_fixed_protected_status_get(self):
        status, value, headers = self.request("unrelated=not-forwarded; AIOHTTP_SESSION=browser-one")
        self.assertEqual((status, value), (200, {"enabled": True, "state": "waiting_for_mash_in"}))
        self.assertEqual(self.hits, [("/brewscribe/api/reminder", "AIOHTTP_SESSION=browser-one")])
        self.assertIn(("Cache-Control", "no-store"), headers)
        cookies = [value for name, value in headers if name == "Set-Cookie"]
        self.assertEqual(cookies, ["AIOHTTP_SESSION=browser-one-renewed; Path=/; HttpOnly; SameSite=Lax"])
        self.assertEqual(self.server.service.store.list_days(), [])

    def test_missing_expired_and_different_hostname_sessions_require_sign_in(self):
        for cookie, hostname in ((None, "127.0.0.1"), ("AIOHTTP_SESSION=expired", "127.0.0.1"),
                                 ("AIOHTTP_SESSION=browser-one", "localhost")):
            with self.subTest(cookie=cookie, hostname=hostname):
                status, value, headers = self.request(cookie, hostname=hostname)
                self.assertEqual(status, 401)
                self.assertEqual(value["sign_in_url"], self.host.url + "/")
                self.assertIn("same hostname", value["error"])
                self.assertFalse(any(name == "Set-Cookie" for name, _ in headers))
        self.assertEqual(self.hits, [("/brewscribe/api/reminder", "AIOHTTP_SESSION=expired")])

    def test_sessions_are_request_scoped_not_reused_by_other_browsers_or_tabs(self):
        self.assertEqual(self.request("AIOHTTP_SESSION=browser-one")[0], 200)
        self.assertEqual(self.request()[0], 401)
        self.assertEqual(self.request("AIOHTTP_SESSION=browser-two")[0], 200)
        self.assertEqual(self.request("AIOHTTP_SESSION=expired")[0], 401)
        self.assertEqual([cookie for _, cookie in self.hits],
                         ["AIOHTTP_SESSION=browser-one", "AIOHTTP_SESSION=browser-two", "AIOHTTP_SESSION=expired"])

    def test_invalid_queries_and_post_cannot_forward_cookies_or_arm_a_reminder(self):
        for path, method, expected in (("/api/reminder?confirmed_at=1000", "GET", 400),
                                       ("/api/reminder", "POST", 415),
                                       ("/api/health", "GET", 200)):
            self.assertEqual(self.request("AIOHTTP_SESSION=browser-one", path, method)[0], expected)
        self.assertEqual(self.hits, [])

    def test_cookie_filter_rejects_ambiguous_malformed_or_oversized_input(self):
        for header in (None, "", "unrelated=value", "AIOHTTP_SESSION=", "AIOHTTP_SESSION=a\r\nX: b",
                       "AIOHTTP_SESSION=a; AIOHTTP_SESSION=b", "AIOHTTP_SESSION=" + "a" * 17000):
            self.assertIsNone(session_cookie(header))
        self.assertEqual(session_cookie("unrelated=x; AIOHTTP_SESSION=opaque-value"),
                         "AIOHTTP_SESSION=opaque-value")

    def test_redirects_are_not_followed_and_auth_errors_do_not_become_storage_errors(self):
        with self.assertRaisesRegex(ValueError, "does not follow redirects"):
            self.host.get("/redirect")
        for status in (401, 403):
            with patch.object(self.host, "get", side_effect=HTTPError(
                    self.host.url, status, "not authenticated", {}, None)):
                with self.assertRaises(HostSignInRequired):
                    self.host.reminder("AIOHTTP_SESSION=expired")


if __name__ == "__main__":
    unittest.main()
