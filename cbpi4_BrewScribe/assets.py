"""The same small dashboard is served locally and inside CraftBeerPi."""

from dataclasses import dataclass
from html import escape
from importlib.resources import files
from typing import Optional

from . import __version__


CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/alarms.js": ("alarms.js", "text/javascript; charset=utf-8"),
    "/storage.js": ("storage.js", "text/javascript; charset=utf-8"),
    "/math.js": ("math.js", "text/javascript; charset=utf-8"),
    "/vessels.js": ("vessels.js", "text/javascript; charset=utf-8"),
    "/recipe.js": ("recipe.js", "text/javascript; charset=utf-8"),
    "/history.js": ("history.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/service-worker.js": ("service-worker.js", "text/javascript; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/icon-32.png": ("icon-32.png", "image/png"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/icon-maskable-512.png": ("icon-maskable-512.png", "image/png"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
}
FONT_FILES = (
    "barlow.css", "OFL-Barlow.txt", "OFL-BarlowCondensed.txt",
) + tuple(
    f"{family}-{weight}-{subset}.woff2"
    for family, weights in (("Barlow", (400, 500, 600)), ("BarlowCondensed", (500, 600, 700)))
    for weight in weights
    for subset in ("latin", "latin-ext", "vietnamese")
)
for name in FONT_FILES:
    content_type = "font/woff2" if name.endswith(".woff2") else (
        "text/css; charset=utf-8" if name.endswith(".css") else "text/plain; charset=utf-8"
    )
    ASSETS[f"/fonts/{name}"] = (f"fonts/{name}", content_type)


@dataclass(frozen=True)
class Asset:
    content: bytes
    content_type: str
    content_security_policy: str = CONTENT_SECURITY_POLICY
    cache_control: str = "no-cache"


def read_asset(path: str, craftbeerpi_root: str = "", brew_day_page: str = "") -> Optional[Asset]:
    """One of the dashboard's files. For the page itself, craftbeerpi_root says where CraftBeerPi serves /ws, relative
    to the page; empty when BrewScribe runs on its own, with no Brew Day to link to. brew_day_page is Brew Day's own
    page, relative to the page too; empty when unknown, and Brew Day is then reached through craftbeerpi_root."""
    selected = ASSETS.get(path)
    if selected is None:
        return None
    name, content_type = selected
    resource = files(__package__).joinpath("web")
    for part in name.split("/"):
        resource = resource.joinpath(part)
    content = resource.read_bytes()
    if name == "index.html":
        content = content.replace(b"{{app_version}}", __version__.encode("ascii"))
        content = content.replace(b"{{craftbeerpi_root}}", escape(craftbeerpi_root, quote=True).encode("utf-8"))
        content = content.replace(b"{{brew_day_page}}", escape(brew_day_page, quote=True).encode("utf-8"))
    return Asset(content, content_type)
