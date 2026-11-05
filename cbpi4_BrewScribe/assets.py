"""The same small dashboard is served locally and inside CraftBeerPi."""

from dataclasses import dataclass
from importlib.resources import files
from typing import Optional


CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/storage.js": ("storage.js", "text/javascript; charset=utf-8"),
    "/math.js": ("math.js", "text/javascript; charset=utf-8"),
    "/vessels.js": ("vessels.js", "text/javascript; charset=utf-8"),
    "/recipe.js": ("recipe.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/service-worker.js": ("service-worker.js", "text/javascript; charset=utf-8"),
}


@dataclass(frozen=True)
class Asset:
    content: bytes
    content_type: str
    content_security_policy: str = CONTENT_SECURITY_POLICY
    cache_control: str = "no-cache"


def read_asset(path: str) -> Optional[Asset]:
    selected = ASSETS.get(path)
    if selected is None:
        return None
    name, content_type = selected
    return Asset(files(__package__).joinpath("web").joinpath(name).read_bytes(), content_type)
