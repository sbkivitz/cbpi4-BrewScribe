"""Optional CraftBeerPi registration and authenticated HTTP transport."""

import asyncio
import json
import logging
import sqlite3

from aiohttp import web
from cbpi.api import CBPiExtension, request_mapping

from .__main__ import MAX_BODY_BYTES, _reject_constant, _unique_keys
from .assets import Asset, read_asset
from .bridge import CraftBeerPiBridge
from .service import APIError
from .summary import Download, download_disposition

logger = logging.getLogger(__name__)


class BrewScribeExtension(CBPiExtension):
    def __init__(self, cbpi):
        self.cbpi = cbpi
        self.bridge = CraftBeerPiBridge(cbpi)
        self._recipe_task = None
        self._stopping = False
        cbpi.app.on_startup.append(self._start_recipe_observer)
        cbpi.app.on_cleanup.append(self._stop_recipe_observer)
        cbpi.register(self, url_prefix="/brewscribe")
        logger.info("BrewScribe dashboard: /brewscribe/ (no equipment controls)")

    async def _start_recipe_observer(self, app):
        self.bridge.enable_native_reminder()
        await self.bridge.start_native_checkpoints()
        self._recipe_task = asyncio.create_task(self._observe_recipe())

    async def _observe_recipe(self):
        while not self._stopping:
            try:
                await self.bridge.observe_recipe()
            except APIError as error:
                logger.debug("Recipe observation will retry: %s", error)
            await asyncio.sleep(1)

    async def _stop_recipe_observer(self, app):
        self._stopping = True
        if self._recipe_task is not None:
            await self._recipe_task
        await self.bridge.stop_native_checkpoints()

    @staticmethod
    def _response(status, value):
        headers = {
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        }
        if isinstance(value, Download):
            headers["Content-Disposition"] = download_disposition(value.filename)
            headers["Content-Type"] = value.content_type
            return web.FileResponse(value.path, headers=headers)
        if isinstance(value, Asset):
            headers["Content-Security-Policy"] = value.content_security_policy
            headers["Cache-Control"] = value.cache_control
            headers["Content-Type"] = value.content_type
            return web.Response(body=value.content, status=status, headers=headers)
        if isinstance(value, dict) and isinstance(value.get("summary"), dict):
            summary = value["summary"]
            value = {**value, "summary": {
                **summary, **{
                    key: "/brewscribe" + summary[key]
                    for key in ("download_url", "view_url") if key in summary
                },
            }}
        return web.json_response(value, status=status, headers=headers, dumps=lambda item: json.dumps(item, allow_nan=False))

    @request_mapping(path="/", auth_required=False)
    async def dashboard(self, request):
        # Mounted at /brewscribe/, so CraftBeerPi's Brew Day (/#/) and its /ws are one level up from the page.
        return self._response(200, read_asset("/", craftbeerpi_root="../"))

    @request_mapping(path="/status/reminder", auth_required=False)
    async def public_reminder_status(self, request):
        if request.query_string:
            return self._response(400, {"error": "Reminder status does not accept query parameters"})
        try:
            status = self.bridge._reminder()
        except APIError as error:
            return self._response(error.status, {"error": str(error)})
        except (OSError, ValueError, TypeError):
            logger.exception("Could not read the public native reminder state")
            return self._response(503, {"error": "Native reminder state is unavailable; check pH manually."})
        return self._response(200, {key: status[key] for key in ("enabled", "state")})

    @request_mapping(path="/{asset}", auth_required=False)
    async def asset(self, request):
        return self._asset_response("/" + request.match_info["asset"])

    @request_mapping(path="/fonts/{asset}", auth_required=False)
    async def font_asset(self, request):
        return self._asset_response("/fonts/" + request.match_info["asset"])

    def _asset_response(self, path):
        value = read_asset(path)
        if value is None:
            raise web.HTTPNotFound()
        return self._response(200, value)

    async def _api(self, request, writing=False):
        try:
            body = None
            if writing:
                origin = request.headers.get("Origin")
                if origin is not None and origin != f"{request.scheme}://{request.host}":
                    raise APIError(403, "Cross-origin changes are not allowed")
                if request.content_type != "application/json":
                    raise APIError(415, "Send changes as application/json")

                async def read_body():
                    raw = bytearray()
                    async for chunk in request.content.iter_chunked(16384):
                        raw.extend(chunk)
                        if len(raw) > MAX_BODY_BYTES:
                            raise APIError(413, "Request body must not exceed 1 MiB")
                    return raw

                try:
                    raw = await asyncio.wait_for(read_body(), timeout=5)
                except asyncio.TimeoutError as error:
                    raise APIError(408, "Request upload timed out") from error
                try:
                    body = json.loads(raw, parse_constant=_reject_constant, object_pairs_hook=_unique_keys)
                except (ValueError, UnicodeDecodeError, RecursionError) as error:
                    raise APIError(400, "Send JSON with unique keys and finite numbers") from error
            target = "/api/" + request.match_info["tail"]
            if request.query_string:
                target += "?" + request.query_string
            status, value = await self.bridge.handle(request.method, target, body)
            return self._response(status, value)
        except APIError as error:
            return self._response(error.status, {"error": str(error)})
        except (sqlite3.Error, OSError):
            logger.exception("BrewScribe could not access its local storage")
            return self._response(503, {"error": "BrewScribe storage is unavailable; retry the operation"})
        except ValueError as error:
            return self._response(400, {"error": str(error)})

    @request_mapping(path="/api/{tail:.*}", auth_required=True)
    async def get_api(self, request):
        return await self._api(request)

    @request_mapping(path="/api/{tail:.*}", method="POST", auth_required=True)
    async def post_api(self, request):
        return await self._api(request, writing=True)
