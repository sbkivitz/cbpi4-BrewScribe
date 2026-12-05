"""A brew day in the real CraftBeerPi and a real browser: no login, typing, and clicking Save.

The other browser tests run BrewScribe on its own stand-in server, which has no CraftBeerPi login layer, and the host
tests sign in through a route made for them, which no browser has. Neither sees what a brewer's browser sees.

This test starts CraftBeerPi itself from a fresh `cbpi setup` folder, with three vessels and Fahrenheit, on a free port
that only this computer can reach. CraftBeerPi loads the BrewScribe under test the way it loads every plugin. Headless
Edge then opens BrewScribe without logging in, once at laptop size with a mouse and once at phone size with taps, and
does what a brewer does: Current brew, start a brew, choose a vessel, type 20 US gal and pH 5.11, click Save, record a
gravity with the sample temperature dragged on its slider, click Save, and reload. A reading counts as saved only when
BrewScribe's server returns it. Every check that fails is listed, in a brewer's words, so one run shows everything that
would go wrong.

A third test raises two copies of a warning and an error in that CraftBeerPi, OKs the warning as Brew Day's OK does, and
checks that the warning leaves BrewScribe while the error stays. It then takes the tab offline, as a sleeping phone is,
OKs a later warning, and checks that warning has gone once the tab is back online. It needs a CraftBeerPi that tells
pages what was OK'd (the notification_seen message); with one that doesn't, it is skipped and says why.

The brew day runs on stock CraftBeerPi 4 as well. There BrewScribe's mash pH reminder status answers 503, because
CraftBeerPi has no mash pH reminder of its own, and the brew day expects that.

It needs the CraftBeerPi environment on the path, as the other host tests do, and Microsoft Edge or Chrome. Without them
it is skipped and says why, unless BREWSCRIBE_REQUIRE_BROWSER_TEST=1 makes that a failure.
BREWSCRIBE_BUILD_UNDER_TEST names a wheel or folder to test instead of this checkout. BREWSCRIBE_TEST_CRAFTBEERPI names
the CraftBeerPi checkout to run instead of the one on the path. BREWSCRIBE_TEST_ARTIFACTS names a folder to keep
screenshots and CraftBeerPi's logs in. BREWSCRIBE_TEST_BROWSER names the browser to use.
"""

import asyncio
import base64
import contextlib
import http.client
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

try:
    import aiohttp
except ModuleNotFoundError:
    aiohttp = None

REPO = Path(__file__).resolve().parents[1]
REQUIRED = os.environ.get("BREWSCRIBE_REQUIRE_BROWSER_TEST") == "1"
ARTIFACTS = os.environ.get("BREWSCRIBE_TEST_ARTIFACTS")
VESSELS = (("hlt", "HLT"), ("mash-tun", "Mash Tun"), ("boil-kettle", "Boil Kettle"))
BREW = "Browser test brew"
# A laptop, and a phone tapped with a finger: the phone must do everything the desktop can.
SCREENS = {
    "laptop": {"width": 1366, "height": 768, "deviceScaleFactor": 1, "mobile": False},
    "phone": {"width": 390, "height": 844, "deviceScaleFactor": 3, "mobile": True},
}
# CraftBeerPi's usual port, where a real controller may already be running. The test's own server never uses it.
KNOWN_PORTS = {8000}
# A port free_port chooses is free then, but another program can take it before CraftBeerPi binds it. CraftBeerPi then
# stops at once, saying so in its log, and the test starts it again on another port, up to this many tries in all.
PORT_TRIES = 5
# Words in CraftBeerPi's log when another program had its port: its own check before it binds ("Port 5000 is already in
# use!"), then asyncio's, Windows' and Linux's when the port is taken between that check and the bind.
PORT_TAKEN = ("already in use", "error while attempting to bind", "only one usage of each socket address")

# Test-only. On some Windows machines the WMI service hangs, and Python's platform module waits on it forever, which
# stops CraftBeerPi starting. Skipping WMI makes platform use the Win32 API instead. Never part of a BrewScribe build.
WMI_SKIP = '''import platform


def _no_wmi(*args, **kwargs):
    raise OSError("WMI skipped for BrewScribe's browser test")


platform._wmi_query = _no_wmi
'''

# CraftBeerPi's own command line, with its web server kept to this computer.
LAUNCH = """import sys
from aiohttp import web
run_app = web.run_app
web.run_app = lambda app, **options: run_app(app, **dict(options, host="127.0.0.1"))
from cbpi.cli import main
sys.exit(main())
"""

# Test-only, loaded only by the warning test: raises a plain warning or error the way a sensor or kettle does, and
# drops every page's /ws link, as a phone's sleep or a Wi-Fi blip does. Never part of a BrewScribe build.
HELPER = '''import asyncio

from aiohttp import web
from cbpi.api.dataclasses import NotificationType


def setup(cbpi):
    async def notify(request):
        body = await request.json()
        kind = NotificationType.ERROR if body.get("type") == "error" else NotificationType.WARNING
        return web.json_response({"id": cbpi.notification.notify(body["title"], body["message"], kind)})

    async def drop_pages(request):
        pages = list(cbpi.ws._clients)
        for page in pages:
            # Without waiting for the page's reply: a page that is offline never sends one.
            asyncio.ensure_future(page.close())
        return web.json_response({"dropped": len(pages)})

    cbpi.app.router.add_post("/brewscribe-test/notify", notify)
    cbpi.app.router.add_post("/brewscribe-test/drop-pages", drop_pages)
'''


def craftbeerpi_core():
    """The CraftBeerPi checkout to run: BREWSCRIBE_TEST_CRAFTBEERPI, else the one on the path."""
    named = os.environ.get("BREWSCRIBE_TEST_CRAFTBEERPI")
    return Path(named) if named else Path(importlib.util.find_spec("cbpi").origin).parents[1]


def tells_pages_what_was_seen(core):
    """Whether this CraftBeerPi tells pages about a warning OK'd in Brew Day (the notification_seen message)."""
    try:
        return "notification_seen" in (core / "cbpi" / "controller" / "notification_controller.py").read_text(encoding="utf-8")
    except OSError:
        return False


def has_mash_ph_reminder(core):
    """Whether this CraftBeerPi has its own mash pH reminder (StepController.enable_mash_ph_reminder)."""
    try:
        return "enable_mash_ph_reminder" in (core / "cbpi" / "controller" / "step_controller.py").read_text(encoding="utf-8")
    except OSError:
        return False


def find_browser():
    named = os.environ.get("BREWSCRIBE_TEST_BROWSER")
    candidates = [named] if named else [
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), r"Google\Chrome\Application\chrome.exe"),
        shutil.which("msedge"), shutil.which("google-chrome"), shutil.which("chromium"),
    ]
    return next((path for path in candidates if path and os.path.isfile(path)), None)


def missing_requirements():
    missing = [f"the {name} package" for name in ("cbpi", "aiohttp") if importlib.util.find_spec(name) is None]
    if find_browser() is None:
        missing.append("Microsoft Edge or Chrome (or BREWSCRIBE_TEST_BROWSER)")
    return missing


def free_port():
    while True:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        if port not in KNOWN_PORTS:
            return port


def remove_folder(path):
    for _ in range(20):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        time.sleep(0.5)


def build_under_test(scratch):
    named = os.environ.get("BREWSCRIBE_BUILD_UNDER_TEST")
    if not named:
        return REPO
    path = Path(named)
    if path.suffix == ".whl":
        target = scratch / "build"
        with zipfile.ZipFile(path) as wheel:
            wheel.extractall(target)
        return target
    return path


def build_version(build):
    source = (build / "cbpi4_BrewScribe" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__\s*=\s*"([^"]+)"', source).group(1)


def get_json(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=5) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


async def until(check, seconds):
    """Ask `check` again every half second until it answers, or the time is up."""
    deadline = time.monotonic() + seconds
    while True:
        value = await asyncio.to_thread(check)
        if value or time.monotonic() >= deadline:
            return value
        await asyncio.sleep(0.5)


class CraftBeerPiHost:
    """CraftBeerPi itself, run by `cbpi setup` and `cbpi start`, in a folder and on a port of the test's own."""

    def __init__(self, root, build, core=None, helper=False):
        self.root, self.build, self.core, self.helper = root, build, core, helper
        self.config = root / "config"
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.log_path = root / "craftbeerpi.log"
        self.process = None
        self._log = None

    def _environment(self):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
        startup = self.root / "startup"
        startup.mkdir(exist_ok=True)
        if sys.platform == "win32":
            (startup / "sitecustomize.py").write_text(WMI_SKIP, encoding="utf-8")
        # CraftBeerPi loads a plugin only if it can read its installed version, which a source folder doesn't have.
        if not any(self.build.glob("cbpi4_brewscribe-*.dist-info")):
            self._dist_info(startup, "cbpi4_BrewScribe", build_version(self.build))
        if self.helper:
            package = startup / "cbpi4_brewscribe_browser_test"
            package.mkdir(exist_ok=True)
            (package / "__init__.py").write_text(HELPER, encoding="utf-8")
            self._dist_info(startup, "cbpi4_brewscribe_browser_test", "0.0.0")
        # The build under test before CraftBeerPi's own folders, so CraftBeerPi loads it rather than any BrewScribe
        # installed beside CraftBeerPi.
        paths = [str(startup), str(self.build)] + ([str(self.core)] if self.core else [])
        for name in ("cbpi", "aiohttp"):
            paths.append(str(Path(importlib.util.find_spec(name).origin).parents[1]))
        inherited = [path for path in env.get("PYTHONPATH", "").split(os.pathsep) if path]
        env["PYTHONPATH"] = os.pathsep.join(paths + inherited)
        return env

    @staticmethod
    def _dist_info(folder, name, version):
        info = folder / f"{name.lower()}-{version}.dist-info"
        info.mkdir(exist_ok=True)
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")

    def _command(self, *arguments):
        return [sys.executable, "-c", LAUNCH, "-c", str(self.config), *arguments]

    def _prepare(self):
        yaml = self.config / "config.yaml"
        text, count = re.subn(r"(?m)^port:\s*\d+", f"port: {self.port}", yaml.read_text(encoding="utf-8"))
        if count != 1:
            raise RuntimeError("`cbpi setup` wrote a config.yaml without one port line")
        yaml.write_text(text, encoding="utf-8")
        settings = json.loads((self.config / "config.json").read_text(encoding="utf-8"))
        settings["TEMP_UNIT"]["value"] = "F"
        (self.config / "config.json").write_text(json.dumps(settings, indent=2), encoding="utf-8")
        # CraftBeerPi's built-in types, so the test doesn't depend on which other plugins are installed.
        sensors = [{"id": f"{key}-temp", "name": f"{name} Temp", "type": "CustomSensor", "props": {}, "state": False}
                   for key, name in VESSELS]
        actors = [{"id": f"{key}-heat", "name": f"{name} Heater", "type": "DummyActor", "props": {}, "state": False,
                   "power": 100, "output": 100, "maxoutput": 100, "timer": 0} for key, name in VESSELS]
        kettles = [{"id": key, "name": name, "type": "Hysteresis", "sensor": f"{key}-temp", "heater": f"{key}-heat",
                    "agitator": "", "target_temp": 0, "props": {}, "props_by_type": {}, "state": False}
                   for key, name in VESSELS]
        for file, data in (("sensor.json", sensors), ("actor.json", actors), ("kettle.json", kettles)):
            (self.config / file).write_text(json.dumps({"data": data}, indent=2), encoding="utf-8")

    def start(self):
        env = self._environment()
        setup = subprocess.run(self._command("setup"), cwd=self.root, env=env, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=180)
        if setup.returncode or not (self.config / "config.yaml").is_file():
            raise RuntimeError(f"`cbpi setup` failed:\n{setup.stdout[-1500:]}\n{setup.stderr[-1500:]}")
        for _ in range(PORT_TRIES):
            self._prepare()
            if self._serve(env):
                return
            self.port = free_port()
            self.base = f"http://127.0.0.1:{self.port}"
        raise RuntimeError(f"Another program took CraftBeerPi's port {PORT_TRIES} times running:\n{self.log_tail()}")

    def _serve(self, env):
        """Starts CraftBeerPi on self.port and waits for BrewScribe's page from it: True once it answers, False when
        another program had taken the port, so CraftBeerPi stopped. Only an answer after CraftBeerPi's log says it's
        serving there counts: before that, whatever answers on the port is another program."""
        if self._log:
            self._log.close()
        self._log = open(self.log_path, "w", encoding="utf-8", errors="replace")
        self.process = subprocess.Popen(self._command("start"), cwd=self.root, env=env,
                                        stdout=self._log, stderr=subprocess.STDOUT)
        serving = f"Running on {self.base}"
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                if any(words in self.log_tail(None).lower() for words in PORT_TAKEN):
                    return False
                raise RuntimeError(f"CraftBeerPi stopped while starting on {self.base}:\n{self.log_tail()}")
            if serving not in self.log_tail(None):
                time.sleep(0.5)
                continue
            try:
                with urllib.request.urlopen(self.base + "/brewscribe/", timeout=5):
                    return True
            except urllib.error.HTTPError as error:
                # CraftBeerPi serves only once every plugin has loaded: BrewScribe's page missing now means it didn't.
                raise RuntimeError(f"CraftBeerPi started without BrewScribe ({error.code} for /brewscribe/):\n"
                                   f"{self.log_tail()}") from error
            except (OSError, http.client.HTTPException):
                time.sleep(0.5)
        raise RuntimeError(f"CraftBeerPi didn't start on {self.base}:\n{self.log_tail()}")

    def log_tail(self, size=3000):
        """The end of CraftBeerPi's log, size characters of it, or all of it with size None."""
        if self._log:
            self._log.flush()
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return "(no log)"
        return text if size is None else text[-size:]

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
        if self._log:
            self._log.close()
            self._log = None


class HeadlessBrowser:
    """Edge (or Chrome) with a profile of its own, at laptop size, driven through its DevTools port."""

    def __init__(self, root):
        self.profile = root / "browser-profile"
        self.process = None
        self.endpoint = None

    def start(self):
        self.profile.mkdir()
        self.process = subprocess.Popen([
            find_browser(), "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            "--disable-background-mode", "--disable-extensions", "--disable-sync", "--remote-debugging-port=0",
            f"--user-data-dir={self.profile}", "--window-size=1366,768", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file = self.profile / "DevToolsActivePort"
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and self.process.poll() is None:
            try:
                port, path = port_file.read_text(encoding="utf-8").split()[:2]
                self.endpoint = f"ws://127.0.0.1:{port}{path}"
                return
            except (OSError, ValueError):
                time.sleep(0.2)
        raise RuntimeError("The headless browser didn't open its DevTools port")

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)


class DevTools:
    """Just enough of the Chrome DevTools Protocol: commands, and events passed to listeners."""

    def __init__(self, socket):
        self.socket = socket
        self.next_id = 0
        self.waiting = {}
        self.listeners = []
        self.reader = asyncio.create_task(self._read())

    @classmethod
    async def connect(cls, session, endpoint):
        return cls(await session.ws_connect(endpoint, max_msg_size=0))

    async def _read(self):
        try:
            async for message in self.socket:
                if message.type != aiohttp.WSMsgType.TEXT:
                    continue
                data = json.loads(message.data)
                if "id" in data:
                    future = self.waiting.pop(data["id"], None)
                    if future and not future.done():
                        if "error" in data:
                            future.set_exception(RuntimeError(data["error"].get("message", "DevTools error")))
                        else:
                            future.set_result(data.get("result", {}))
                else:
                    for listener in list(self.listeners):
                        listener(data.get("sessionId"), data.get("method"), data.get("params", {}))
        finally:
            for future in self.waiting.values():
                if not future.done():
                    future.set_exception(ConnectionError("The browser closed its DevTools connection"))

    async def call(self, method, session=None, **params):
        self.next_id += 1
        message = {"id": self.next_id, "method": method, "params": params}
        if session:
            message["sessionId"] = session
        future = asyncio.get_running_loop().create_future()
        self.waiting[self.next_id] = future
        await self.socket.send_json(message)
        return await asyncio.wait_for(future, 30)

    async def tab(self, screen, fresh=False):
        """The browser's first tab or, with fresh, a tab in a context of its own: no storage, cache or service worker
        shared with any other tab, as on another device."""
        context = None
        if fresh:
            context = (await self.call("Target.createBrowserContext"))["browserContextId"]
            target = (await self.call("Target.createTarget", url="about:blank", browserContextId=context))["targetId"]
        else:
            targets = (await self.call("Target.getTargets"))["targetInfos"]
            target = next(target for target in targets if target["type"] == "page")["targetId"]
        session = (await self.call("Target.attachToTarget", targetId=target, flatten=True))["sessionId"]
        tab = Tab(self, session, touch=screen["mobile"], target=target, context=context)
        for domain in ("Page", "Runtime", "Network"):
            await tab.send(f"{domain}.enable")
        await tab.send("Emulation.setDeviceMetricsOverride", **screen)
        if screen["mobile"]:
            await tab.send("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        return tab

    async def close(self):
        try:
            await asyncio.wait_for(self.call("Browser.close"), 5)
        except (asyncio.TimeoutError, ConnectionError, RuntimeError):
            pass
        await self.socket.close()
        self.reader.cancel()


# Page-side helpers, each a function called with JSON arguments.
# Like a brewer, a click waits for the control to stop moving: three frames in the same place, for up to 2 seconds.
POINT = r"""async (selector, across) => {
  const element = document.querySelector(selector);
  if (!element) return {problem: "it isn't on the page"};
  if (!element.checkVisibility()) return {problem: "it is hidden"};
  if (element.matches(":disabled")) return {problem: "it is greyed out"};
  const frame = () => new Promise(resolve => requestAnimationFrame(() => resolve()));
  const same = (a, b) => a.top === b.top && a.left === b.left && a.width === b.width && a.height === b.height;
  let box, still = 0;
  for (let frames = 0; still < 3; frames++) {
    if (frames >= 120) return {problem: "the page kept moving it"};
    const visible = box && box.top >= 0 && box.bottom <= innerHeight && box.left >= 0 && box.right <= innerWidth;
    if (!visible) element.scrollIntoView({block: "center", inline: "center", behavior: "instant"});
    await frame();
    const next = element.getBoundingClientRect();
    still = box && same(box, next) ? still + 1 : 0;
    box = next;
  }
  const x = box.left + box.width * across, y = box.top + box.height / 2;
  const hit = document.elementFromPoint(x, y);
  if (!hit || (hit !== element && !element.contains(hit))) {
    return {problem: `something else is on top of it (${hit ? hit.tagName.toLowerCase() + (hit.id ? "#" + hit.id : "") : "nothing"})`};
  }
  return {x, y};
}"""
CHOOSE = r"""(selector, label) => {
  const select = document.querySelector(selector);
  if (!select || select.matches(":disabled")) return false;
  const option = [...select.options].find(item => item.textContent.trim() === label);
  if (!option) return false;
  select.focus();
  select.value = option.value;
  select.dispatchEvent(new Event("input", {bubbles: true}));
  select.dispatchEvent(new Event("change", {bubbles: true}));
  return select.value === option.value;
}"""
TEXT = r"""(selector) => {
  const element = document.querySelector(selector);
  return element ? (element.checkVisibility() ? element.innerText : element.textContent).trim() : null;
}"""
SIGN_IN = r"""() => (document.body.innerText.split("\n").find(line => /\bsign(?:ing)?[\s-]?in\b/i.test(line)) || "").trim()"""


class Tab:
    """One browser tab, used the way a brewer uses it: real clicks or taps at the point on the screen, and real typing."""

    # A finger takes time to move from one control to the next. The browser reads a tap that follows another touch
    # within about 300 ms as part of the same gesture and sends no click, so taps keep this pace.
    FINGER_PAUSE = 0.4

    def __init__(self, devtools, session, touch=False, target=None, context=None):
        self.devtools, self.session, self.touch = devtools, session, touch
        self.target, self.context = target, context
        self.failed_requests, self.errors, self.dialogs = set(), [], []
        self._answers = set()
        self._last_touch = 0.0
        devtools.listeners.append(self._event)

    async def close(self):
        """Close a tab opened in a context of its own, and that context with it."""
        self.devtools.listeners.remove(self._event)
        await self.devtools.call("Target.closeTarget", targetId=self.target)
        if self.context:
            await self.devtools.call("Target.disposeBrowserContext", browserContextId=self.context)

    def _event(self, session, method, params):
        if session != self.session:
            return
        if method == "Network.responseReceived":
            response = params["response"]
            if "/brewscribe/api/" in response["url"] and response["status"] >= 400:
                path = response["url"].split("/brewscribe/", 1)[1].split("?", 1)[0]
                self.failed_requests.add(f"{response['status']} for {path}")
        elif method == "Runtime.exceptionThrown":
            details = params["exceptionDetails"]
            self.errors.append(details.get("exception", {}).get("description") or details.get("text", "script error"))
        elif method == "Page.javascriptDialogOpening":
            # A brewer would answer it; the test notes it and carries on, as one who chose to leave or go on would.
            self.dialogs.append("'Leave site? Changes you made may not be saved.'"
                                if params.get("type") == "beforeunload" else repr(params.get("message", "")))
            answer = asyncio.ensure_future(self.send("Page.handleJavaScriptDialog", accept=True))
            self._answers.add(answer)
            answer.add_done_callback(self._answers.discard)

    async def send(self, method, **params):
        return await self.devtools.call(method, session=self.session, **params)

    async def run(self, function, *arguments):
        expression = f"({function})(...{json.dumps(list(arguments))})"
        result = await self.send("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            raise RuntimeError(details.get("exception", {}).get("description") or details.get("text"))
        return result["result"].get("value")

    async def wait(self, function, seconds, *arguments):
        """The page's answer once it is truthy, or its last answer when the time is up."""
        deadline = time.monotonic() + seconds
        value = None
        while True:
            try:
                value = await self.run(function, *arguments)
            except RuntimeError:
                value = None  # the page is between documents
            if value or time.monotonic() >= deadline:
                return value
            await asyncio.sleep(0.2)

    async def text(self, selector):
        return await self.run(TEXT, selector)

    async def press(self, key, code):
        """Press and let go of a key, as on a keyboard."""
        for kind in ("keyDown", "keyUp"):
            await self.send("Input.dispatchKeyEvent", type=kind, key=key, code=key, windowsVirtualKeyCode=code)

    async def open(self, url):
        await self.send("Page.navigate", url=url)
        return await self.wait("() => document.readyState === 'complete' && !!document.getElementById('show-current-brew')", 30)

    async def reload(self):
        await self.run("() => { window.brewscribeBeforeReload = true; }")
        await self.send("Page.reload")
        return await self.wait("() => !window.brewscribeBeforeReload && document.readyState === 'complete' && "
                               "!!document.getElementById('show-current-brew')", 30)

    async def _finger_ready(self):
        wait = self._last_touch + self.FINGER_PAUSE - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)

    async def click(self, selector, across=0.5):
        """Click, or on a phone tap, where the control is on the screen. Returns what stopped it, or None."""
        point = await self.run(POINT, selector, across)
        if "problem" in point:
            return point["problem"]
        if self.touch:
            await self._finger_ready()
            await self.send("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": point["x"], "y": point["y"]}])
            await self.send("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            self._last_touch = time.monotonic()
            return None
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            await self.send("Input.dispatchMouseEvent", type=kind, x=point["x"], y=point["y"],
                            button="none" if kind == "mouseMoved" else "left", clickCount=0 if kind == "mouseMoved" else 1)
        return None

    async def drag(self, selector, start=0.5, end=0.75):
        """Drag along a control, such as a slider, with the mouse or a finger. Returns what stopped it, or None."""
        first = await self.run(POINT, selector, start)
        if "problem" in first:
            return first["problem"]
        last = await self.run(POINT, selector, end)
        if "problem" in last:
            return last["problem"]
        y = first["y"]
        steps = [first["x"] + (last["x"] - first["x"]) * step / 5 for step in range(1, 6)]
        if self.touch:
            await self._finger_ready()
            await self.send("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": first["x"], "y": y}])
            for x in steps:
                await self.send("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": x, "y": y}])
            await self.send("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            self._last_touch = time.monotonic()
            return None
        await self.send("Input.dispatchMouseEvent", type="mouseMoved", x=first["x"], y=y, button="none")
        await self.send("Input.dispatchMouseEvent", type="mousePressed", x=first["x"], y=y, button="left", buttons=1, clickCount=1)
        for x in steps:
            await self.send("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y, button="left", buttons=1)
        await self.send("Input.dispatchMouseEvent", type="mouseReleased", x=steps[-1], y=y, button="left", clickCount=1)
        return None

    async def type(self, selector, text):
        problem = await self.click(selector)
        if problem:
            return problem
        if not await self.wait("(selector) => document.activeElement === document.querySelector(selector)", 2, selector):
            return "clicking it didn't put the cursor in it"
        await self.send("Input.insertText", text=text)
        typed = await self.run("(selector) => document.querySelector(selector).value", selector)
        return None if typed == text else f"what was typed didn't stay in it (it holds {typed!r})"

    async def choose(self, selector, label):
        return await self.run(CHOOSE, selector, label)

    async def screenshot(self, path):
        image = await self.send("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        Path(path).write_bytes(base64.b64decode(image["data"]))


class BrewDay:
    """A brew day, step by step. Every check that fails is kept, in a brewer's words, and the walk goes on."""

    def __init__(self, tab, host, version):
        self.tab, self.host, self.version = tab, host, version
        self.problems = []
        self.sign_in = ""
        self.day = None

    def expect(self, ok, problem):
        if not ok:
            self.problems.append(problem)
        return bool(ok)

    async def step(self, name, action):
        """One part of the brew day. If it breaks, that is noted and the brew day goes on to the next part."""
        try:
            return await action()
        except (TimeoutError, RuntimeError, ConnectionError) as error:
            self.problems.append(f"{name} broke off: {type(error).__name__} {error}".strip() + ".")
            return False

    async def look_for_sign_in(self):
        if not self.sign_in:
            try:
                self.sign_in = await self.tab.run(SIGN_IN)
            except RuntimeError:
                pass

    async def walk(self):
        tab = self.tab
        await self.open_brewscribe()
        if await self.step("Starting a brew", self.start_brew):
            await self.step("Opening BrewScribe in another browser", self.another_browser)
            await self.step("Choosing the vessel", self.choose_vessel)
            await self.step("Saving 20 US gal and pH 5.11", self.save_volume_and_ph)
            await self.step("Saving a gravity", self.save_gravity)
            await self.step("Reloading the page", self.reload)
        await self.look_for_sign_in()
        self.expect(not self.sign_in, f"The page tells the brewer to sign in: {self.sign_in!r}.")
        refused = set(tab.failed_requests)
        if self.host.core and not has_mash_ph_reminder(self.host.core):
            # Without CraftBeerPi's own mash pH reminder, BrewScribe answers its status with 503, as it should.
            refused.discard("503 for api/reminder")
        self.expect(not refused, "BrewScribe's server refused or failed: " + ", ".join(sorted(refused)) + ".")
        self.expect(not tab.dialogs, "The page stopped the brewer with a dialog: " + " | ".join(tab.dialogs) + ".")
        self.expect(not tab.errors, "The page hit script errors: " + " | ".join(tab.errors[:3]))
        return self.problems

    async def open_brewscribe(self):
        tab = self.tab
        if not await tab.open(f"{self.host.base}/brewscribe/"):
            raise AssertionError("BrewScribe's page didn't load from CraftBeerPi")
        badge = await tab.text("#app-version") or ""
        self.expect(self.version in badge,
                    f"The page says {badge!r}, not the BrewScribe under test ({self.version}): CraftBeerPi loaded another copy.")
        connected = await tab.wait("() => document.getElementById('status').textContent.startsWith("
                                   "'BrewScribe server: connected') && document.getElementById('offline-bar').hidden", 25)
        if not connected:
            status, bar = await tab.text("#status"), await tab.text("#offline-text")
            self.expect(False, f"BrewScribe never connected to its server. The status line says {status!r}"
                               f" and the top bar says {bar!r}.")
        await self.look_for_sign_in()

    async def start_brew(self):
        tab = self.tab
        problem = await tab.click("#show-current-brew")
        if not self.expect(problem is None, f"Current brew couldn't be clicked: {problem}."):
            return False
        # With no brew open, Current brew puts the cursor in the brew name once the page is ready: a brewer types then.
        offered = await tab.wait("() => { const name = document.getElementById('brew-name');"
                                 " return name.checkVisibility() && document.activeElement === name; }", 10)
        if not self.expect(offered, "Current brew didn't offer a way to start a brew."):
            return False
        problem = await tab.type("#brew-name", BREW)
        if problem:
            problem = f"typing the brew name failed: {problem}"
        else:
            problem = await tab.click("#start")
        if not self.expect(problem is None, f"Starting a brew failed: {problem}."):
            return False
        opened = await tab.wait("(name) => document.getElementById('log-title').textContent.includes(name) &&"
                                " !document.getElementById('recording-fields').disabled", 15, BREW)
        if not self.expect(opened, "Start didn't open the new brew for recording."):
            return False
        days = lambda: next((day["day_id"] for day in (get_json(self.host.base, "/brewscribe/api/days") or {})
                             .get("days", []) if day.get("name") == BREW), None)
        self.day = await until(days, 20)
        self.expect(self.day, "The new brew never reached BrewScribe's server: it isn't in /brewscribe/api/days.")
        await self.look_for_sign_in()
        return True

    # As on a device whose offline copy is slow to set up: the page's service worker never reports that it's ready.
    NEVER_READY = ("if (self.ServiceWorkerContainer) Object.defineProperty(ServiceWorkerContainer.prototype, 'ready',"
                   " {get: () => new Promise(() => {})});")

    async def another_browser(self):
        """BrewScribe opened on another device while a brew is open shows that brew at once, not a way to start
        another, even while its offline copy is still being set up."""
        other = await self.tab.devtools.tab(SCREENS["laptop"], fresh=True)
        try:
            await other.send("Page.addScriptToEvaluateOnNewDocument", source=self.NEVER_READY)
            opened = time.monotonic()
            if not await other.open(f"{self.host.base}/brewscribe/"):
                return self.expect(False, "BrewScribe's page didn't load in a second browser.")
            shown = await other.wait("(name) => document.getElementById('log-title').textContent.includes(name) &&"
                                     " document.getElementById('start-panel').hidden", 5, BREW)
            return self.expect(shown, f"A second browser still offered to start a brew {time.monotonic() - opened:.0f} s"
                                      " after opening BrewScribe, though a brew was open.")
        finally:
            await other.close()

    async def choose_vessel(self):
        """Total volume says which vessel it's in, with Change to choose another. A fresh
        CraftBeerPi has no vessel roles, so a new brew starts with none chosen and the list opens there by itself."""
        tab = self.tab
        names = [name for _, name in VESSELS]
        where = await tab.wait("(names) => { const row = document.getElementById('volume-vessel'),"
                               " list = document.getElementById('vessel-field');"
                               " if (!list.hidden && row.hidden && list.closest('#volume-group')) return 'open';"
                               " return !row.hidden && names.some(name => row.textContent.includes(`In ${name}`)) && 'named'; }",
                               20, names)
        if where == "named":
            problem = await tab.click("#change-vessel")
            self.expect(problem is None, f"Change beside Total volume couldn't be clicked: {problem}.")
        elif not where:
            self.expect(False, "Total volume neither says which vessel it's in nor shows the list to choose one: it shows"
                               f" {await tab.text('#volume-vessel')!r} ({await tab.text('#vessel-status')!r}).")
        listed = await tab.wait("(names) => { const vessel = document.getElementById('vessel');"
                                " const shown = [...vessel.options].map(option => option.textContent.trim());"
                                " return !document.getElementById('vessel-field').hidden && !vessel.matches(':disabled') &&"
                                " names.every(name => shown.includes(name)); }",
                                20, names)
        if not listed:
            shown = await tab.run("() => [...document.getElementById('vessel').options].map(option => option.textContent.trim())")
            status = await tab.text("#vessel-status")
            self.expect(False, f"There's no vessel to choose: the Vessel list shows {shown} and says {status!r}."
                               f" CraftBeerPi has {', '.join(names)}.")
            return
        chosen = "() => document.getElementById('vessel').selectedOptions[0]?.textContent.trim()"
        if tab.touch:
            self.expect(await tab.choose("#vessel", "Mash Tun"), "Mash Tun couldn't be chosen as the vessel.")
        else:
            # With the arrow keys, each press chooses the next vessel at once, so the list has to stay put until the
            # brewer reaches the right one.
            await tab.run("() => document.getElementById('vessel').focus()")
            for _ in range(len(VESSELS) + 1):
                if await tab.run(chosen) == "Mash Tun":
                    break
                await tab.press("ArrowDown", 40)
                await asyncio.sleep(0.3)
        # The page has caught up with the choice once the line beside Total volume names it (hidden while the list is open).
        if await tab.run(chosen) == "Mash Tun":
            caught_up = await tab.wait("() => document.getElementById('volume-vessel').textContent.includes('In Mash Tun')", 5)
            self.expect(caught_up, "After choosing Mash Tun, BrewScribe never named it as the vessel for Total volume.")
            await asyncio.sleep(0.5)
        kept = await tab.run("(keys) => { const vessel = document.getElementById('vessel');"
                             " return !document.getElementById('vessel-field').hidden &&"
                             " vessel.selectedOptions[0]?.textContent.trim() === 'Mash Tun' &&"
                             " (!keys || document.activeElement === vessel); }", not tab.touch)
        if not kept:
            way = "with the arrow keys" if not tab.touch else "from the list"
            open_, vessel, cursor = await tab.run(
                "() => [!document.getElementById('vessel-field').hidden, document.getElementById('vessel')"
                ".selectedOptions[0]?.textContent.trim(), document.activeElement?.id || document.activeElement?.tagName]")
            self.expect(False, f"Choosing Mash Tun {way} didn't leave it chosen in an open list: the list is"
                               f" {'open' if open_ else 'closed'}, showing {vessel!r}, and the cursor is in {cursor!r}.")

    async def save(self, what):
        """Click Save readings as a brewer does; True once BrewScribe says the readings are on the server."""
        tab = self.tab
        before = await tab.text("#save-status-brief")
        if not await tab.wait("() => !document.getElementById('save').matches(':disabled')", 5):
            status = await tab.text("#vessel-status")
            return self.expect(False, f"Save readings stayed greyed out with {what} typed in, so it couldn't be saved"
                                      f" (under Vessel: {status!r}).")
        problem = await tab.click("#save")
        if not self.expect(problem is None, f"Save readings couldn't be clicked with {what} typed in: {problem}."):
            return False
        synced = await tab.wait("(before) => { const brief = document.getElementById('save-status-brief');"
                                " return brief.dataset.state === 'synced' && brief.textContent !== before; }", 20, before)
        if not synced:
            brief, errors = await tab.text("#save-status-brief"), await tab.text("#reading-errors")
            self.expect(False, f"After Save readings, {what} never reached the server. Beside Save: {brief!r}."
                               + (f" Errors: {errors!r}." if errors else ""))
        return bool(synced)

    async def on_server(self, kind, **expected):
        if not self.day:
            return None

        def find():
            snapshot = get_json(self.host.base, f"/brewscribe/api/days/{self.day}") or {}
            return next((entry for entry in snapshot.get("entries", []) if entry.get("kind") == kind and
                         all(entry.get("data", {}).get(key) == value for key, value in expected.items())), None)
        return await until(find, 10)

    async def save_volume_and_ph(self):
        tab = self.tab
        for selector, text in (("#volume", "20"), ("#ph", "5.11")):
            problem = await tab.type(selector, text)
            self.expect(problem is None, f"Typing {text} into {selector[1:]} failed: {problem}.")
        unit = await tab.run("() => document.getElementById('volume-unit').value")
        self.expect(unit == "us_gal", f"The volume unit starts as {unit!r}, not US gallons.")
        if await self.save("20 US gal and pH 5.11"):
            volume = await self.on_server("volume", value=20, unit="us_gal", vessel="Mash Tun")
            ph = await self.on_server("ph", value=5.11, vessel="Mash Tun")
            self.expect(volume, "The server has no 20 US gal volume in Mash Tun after Save.")
            self.expect(ph, "The server has no pH 5.11 in Mash Tun after Save.")
        await self.look_for_sign_in()

    async def save_gravity(self):
        tab = self.tab
        self.expect(await tab.choose("#instrument", "Hydrometer"), "Hydrometer couldn't be chosen.")
        self.expect(await tab.choose("#scale", "Specific gravity"), "Specific gravity couldn't be chosen.")
        problem = await tab.type("#gravity", "1.050")
        self.expect(problem is None, f"Typing 1.050 into the gravity failed: {problem}.")
        label = await tab.wait("() => { const text = document.getElementById('gravity-temperature-unit-label').textContent;"
                               " return text.includes('\u00b0F') && text; }", 10)
        if not label:
            shown = await tab.text("#gravity-temperature-unit-label")
            self.expect(False, f"The gravity sample temperature says {shown!r}, not CraftBeerPi's unit (Fahrenheit).")
        temperature = None
        # Slider handles show before there's a value. A tap on the handle where it rests enters that starting value;
        # then it is dragged, as sliders are used.
        rest = await tab.run("() => { const range = document.getElementById('gravity-temperature-range');"
                             " const box = range.getBoundingClientRect(), handle = 22;"
                             " const share = (range.value - range.min) / (range.max - range.min);"
                             " return (handle / 2 + share * (box.width - handle)) / box.width; }")
        problem = await tab.click("#gravity-temperature-range", rest)
        if self.expect(problem is None, f"The gravity sample-temperature slider's handle couldn't be tapped: {problem}."):
            tapped = await tab.wait("() => document.getElementById('gravity-temperature').value", 3)
            self.expect(tapped == "68", "Tapping the gravity sample-temperature slider's handle where it rests didn't enter"
                                        f" its starting 68 \u00b0F (the box holds {tapped!r}).")
        problem = await tab.drag("#gravity-temperature-range", rest, 0.75)
        if self.expect(problem is None, f"The gravity sample-temperature slider couldn't be used: {problem}."):
            typed = await tab.wait("() => document.getElementById('gravity-temperature').value !== '68' &&"
                                   " document.getElementById('gravity-temperature').value", 3)
            try:
                temperature = float(typed)
            except (TypeError, ValueError):
                pass
            self.expect(temperature is not None and 50 <= temperature <= 90,
                        f"Dragging the gravity sample-temperature slider didn't set a temperature (the box holds {typed!r}).")
        if await self.save("a 1.050 SG hydrometer reading"):
            expected = {"instrument": "hydrometer", "scale": "sg", "value": 1.05, "vessel": "Mash Tun"}
            if temperature is not None:
                expected.update(temperature=temperature, temperature_unit="f")
            self.expect(await self.on_server("gravity", **expected),
                        f"The server has no matching gravity after Save (expected {expected}).")
        await self.look_for_sign_in()

    async def reload(self):
        tab = self.tab
        if not self.expect(await tab.reload(), "BrewScribe didn't load again after a reload."):
            return
        await tab.click("#show-current-brew")
        kept = await tab.wait("() => { const rows = [...document.querySelectorAll('#entries > li[data-entry-id]')];"
                              " return rows.length >= 3 && !rows.some(row => row.classList.contains('pending'))"
                              " && document.getElementById('entry-count').textContent"
                              ".includes('all on the server'); }", 20)
        if not kept:
            shown = await tab.run("() => [...document.querySelectorAll('#entries > li')].map(item => item.innerText.replace(/\\s+/g, ' ').trim())")
            self.expect(False, f"After a reload, the brew log doesn't show the three readings on the server: {shown}.")


class BrewDayAlarms:
    """A warning OK'd in Brew Day must go from BrewScribe too, even from a tab that was asleep."""

    WARNING = "BrewScribe test: Mash Temp has not reported."
    LATER = "BrewScribe test: HLT Temp has not reported."
    ERROR = "BrewScribe test: Boil Heater is still on."

    def __init__(self, tab, host):
        self.tab, self.host = tab, host
        self.problems = []

    def expect(self, ok, problem):
        if not ok:
            self.problems.append(problem)
        return bool(ok)

    def _post(self, path, body=None):
        request = urllib.request.Request(self.host.base + path, data=json.dumps(body or {}).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, None
        except (OSError, ValueError) as error:
            return None, str(error)

    async def raise_alarm(self, kind, title, message):
        status, body = await asyncio.to_thread(self._post, "/brewscribe-test/notify",
                                               {"type": kind, "title": title, "message": message})
        if status != 200:
            raise RuntimeError(f"CraftBeerPi didn't raise the test {kind} ({status})")
        return body["id"]

    async def ok_in_brew_day(self, notification_id):
        """What Brew Day's OK on a plain warning or error sends."""
        return await asyncio.to_thread(self._post, f"/notification/{notification_id}/seen")

    async def showing(self, message, seconds=10):
        return await self.tab.wait("(message) => { const line = document.getElementById('cbpi-alarm');"
                                   " return !line.hidden && line.textContent.includes(message); }", seconds, message)

    async def gone(self, message, seconds=10):
        return await self.tab.wait("(message) => { const line = document.getElementById('cbpi-alarm');"
                                   " return line.hidden || !line.textContent.includes(message); }", seconds, message)

    async def network(self, online):
        await self.tab.send("Network.emulateNetworkConditions", offline=not online, latency=0,
                            downloadThroughput=-1, uploadThroughput=-1)

    async def walk(self):
        tab = self.tab
        if not await tab.open(f"{self.host.base}/brewscribe/"):
            raise AssertionError("BrewScribe's page didn't load from CraftBeerPi")
        watching = await tab.wait("() => ['clear', 'waiting'].includes(document.getElementById('brew-day-link').dataset.state)", 20)
        if not self.expect(watching, "BrewScribe never connected to CraftBeerPi's alarms."):
            return self.problems
        button = ("() => { const link = document.getElementById('brew-day-link');"
                  " return [link.dataset.state, link.dataset.tone, document.getElementById('brew-day-lamp').dataset.icon,"
                  " document.getElementById('brew-day-alarms').textContent]; }")
        # Brew Day's button in the colours of its own title bar: a green tick, then red for an error.
        shown = await tab.run(button)
        self.expect(shown == ["clear", "", "tick", "no alarms"], f"With nothing waiting, the Brew Day button shows {shown}.")
        first = await self.raise_alarm("warning", "Sensor", self.WARNING)
        copy = await self.raise_alarm("warning", "Sensor", self.WARNING)
        await self.raise_alarm("error", "Kettle", self.ERROR)
        self.expect(await self.showing(self.WARNING) and await self.showing(self.ERROR),
                    "BrewScribe didn't show the warning and the error CraftBeerPi raised.")
        shown = await tab.run(button)
        self.expect(shown == ["waiting", "error", "warn", "2 waiting"],
                    f"With an error and a warning waiting, the Brew Day button isn't red with a triangle: it shows {shown}.")
        status, body = await self.ok_in_brew_day(first)
        self.expect(status == 200 and body == {"retired": [first, copy]},
                    f"Brew Day's OK didn't retire the warning and its copy: {status} {body}.")
        self.expect(await self.gone(self.WARNING, 5),
                    "The warning OK'd in Brew Day is still waiting in BrewScribe.")
        self.expect(await self.showing(self.ERROR, 1), "The error, not OK'd anywhere, left BrewScribe too.")

        # A tab asleep (or a phone off Wi-Fi) when Brew Day's OK comes: no message reaches it.
        later = await self.raise_alarm("warning", "Sensor", self.LATER)
        self.expect(await self.showing(self.LATER), "BrewScribe didn't show the second warning.")
        await self.network(online=False)
        await asyncio.to_thread(self._post, "/brewscribe-test/drop-pages")
        asleep = await tab.wait("() => document.getElementById('cbpi-alarm').dataset.stale === 'true'", 20)
        if self.expect(asleep, "BrewScribe didn't notice its link to Brew Day's alarms had dropped."):
            status, _ = await self.ok_in_brew_day(later)
            self.expect(status == 200, f"Brew Day's OK on the second warning failed ({status}).")
            await self.network(online=True)
            self.expect(await self.gone(self.LATER, 40),
                        "After waking, BrewScribe still shows a warning OK'd in Brew Day while it was asleep.")
            self.expect(await tab.wait("() => document.getElementById('cbpi-alarm').dataset.stale === 'false'", 5),
                        "BrewScribe didn't reconnect to Brew Day's alarms after waking.")
            self.expect(await self.showing(self.ERROR, 1), "The error, not OK'd anywhere, went away while asleep.")
        else:
            await self.network(online=True)
        self.expect(not tab.errors, "The page hit script errors: " + " | ".join(tab.errors[:3]))
        return self.problems


@unittest.skipIf(aiohttp is None, "Needs aiohttp from the CraftBeerPi environment")
class InstalledBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_on_a_laptop_a_brewer_saves_readings_in_the_real_craftbeerpi_without_logging_in(self):
        await self.brew_day("laptop")

    async def test_on_a_phone_a_brewer_saves_readings_in_the_real_craftbeerpi_without_logging_in(self):
        await self.brew_day("phone")

    async def test_a_warning_okd_in_brew_day_goes_from_brewscribe_too_even_from_a_tab_that_was_asleep(self):
        await self.require()
        core = craftbeerpi_core()
        if not tells_pages_what_was_seen(core):
            self.skipTest(f"The CraftBeerPi at {core} can't tell pages a warning was OK'd in Brew Day: this test needs"
                          " a CraftBeerPi that sends notification_seen when a warning is OK'd in Brew Day. To run it,"
                          " set BREWSCRIBE_TEST_CRAFTBEERPI to the folder of a CraftBeerPi checkout that does.")
        async with self.real_craftbeerpi("laptop", "alarms", core=core, helper=True) as (host, tab, version):
            problems = await BrewDayAlarms(tab, host).walk()
        if problems:
            self.fail(f"Warnings OK'd in Brew Day, with BrewScribe {version} in the real CraftBeerPi at {core}:\n"
                      + "\n".join(f"{number}. {problem}" for number, problem in enumerate(problems, 1)))

    async def brew_day(self, screen):
        await self.require()
        core = craftbeerpi_core()
        async with self.real_craftbeerpi(screen, screen, core=core) as (host, tab, version):
            problems = await BrewDay(tab, host, version).walk()
        if problems:
            size = SCREENS[screen]
            self.fail(f"Brew day on a {screen} ({size['width']}x{size['height']}) with BrewScribe {version} in the real"
                      f" CraftBeerPi at {core}, no login:\n"
                      + "\n".join(f"{number}. {problem}" for number, problem in enumerate(problems, 1)))

    async def require(self):
        missing = await asyncio.to_thread(missing_requirements)
        if missing:
            message = f"Needs {', '.join(missing)}. Run the tests with the CraftBeerPi environment on PYTHONPATH."
            if REQUIRED:
                self.fail(message)
            self.skipTest(message)

    @contextlib.asynccontextmanager
    async def real_craftbeerpi(self, screen, name, core=None, helper=False):
        """CraftBeerPi and a browser of the test's own, both gone afterwards; kept evidence goes under `name`."""
        root = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="brewscribe-browser-test-"))
        self.addCleanup(remove_folder, root)
        build = await asyncio.to_thread(build_under_test, root)
        host, browser = CraftBeerPiHost(root, build, core, helper), HeadlessBrowser(root)
        self.addCleanup(host.stop)
        self.addCleanup(browser.stop)
        # Both start together; neither is left running if the other fails, since the cleanups wait for both.
        for outcome in await asyncio.gather(asyncio.to_thread(host.start), asyncio.to_thread(browser.start),
                                            return_exceptions=True):
            if isinstance(outcome, BaseException):
                raise outcome
        async with aiohttp.ClientSession() as session:
            devtools = await DevTools.connect(session, browser.endpoint)
            tab = None
            try:
                tab = await devtools.tab(SCREENS[screen])
                yield host, tab, build_version(build)
            finally:
                if ARTIFACTS and tab:
                    folder = Path(ARTIFACTS)
                    folder.mkdir(parents=True, exist_ok=True)
                    try:
                        await tab.screenshot(folder / f"brewscribe-{name}.png")
                    except (RuntimeError, ConnectionError, TimeoutError):
                        pass
                    (folder / f"craftbeerpi-{name}.log").write_text(host.log_tail(10 ** 7), encoding="utf-8")
                await devtools.close()


if __name__ == "__main__":
    unittest.main()
