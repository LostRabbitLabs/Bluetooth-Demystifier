#!/usr/bin/env python3
import os
from typing import Optional
from urllib.parse import quote

import httpx

try:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _ServerClass
except ModuleNotFoundError:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _ServerClass

BASE_URL = os.environ.get("BT_DEMYSTIFIER_URL", "http://localhost:5000").rstrip("/")
REQUEST_TIMEOUT_SECONDS = 60.0
MCP_TRANSPORT = os.environ.get("BT_DEMYSTIFIER_MCP_TRANSPORT", "streamable-http")
MCP_HOST = os.environ.get("BT_DEMYSTIFIER_MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.environ.get("BT_DEMYSTIFIER_MCP_PORT", "5001"))

mcp = _ServerClass("bluetooth-demystifier")

FILTER_HELP = """\
`q` is a filter query over the device fields. Grammar:
  - `+` joins AND groups (all must match); `;` joins OR alternatives within a group.
  - A bare word matches as a substring across all searchable text.
  - `field:"value"` restricts to one field. Substring fields support a trailing
    `*` wildcard; enum fields match exactly.
  - Searchable fields: mac_addr, alias, mac_type, manufacturer_name,
    manufacturer_id, oui_id, oui_name, category_names, category_description,
    color, uuid, data, tags, bt_type, named.
  - `named` is a boolean: `named:"true"` keeps only devices with a real human
    alias; `named:"false"` keeps only unnamed / MAC-only devices.
  - Escape a literal `+` or `;` with a backslash.
`mode` is "equals" (keep matches, default) or "not-equals" (keep everything
that does NOT match)."""

LIST_DEVICES_DESC = f"""List devices for the dashboard's presence chart (GET /api/dots).

Returns one entry per device shown, with address, resolved alias, the
[start, end) presence window, obs_count, rssi_last, uuid_count, tags,
classification icons/color, org_name, bearer, and multi_alias flag.

`start`/`end` are ISO-8601 timestamps bounding the time window (optional).
`top` caps the result to the N devices with the most observations.

{FILTER_HELP}"""

GET_STATS_DESC = f"""Aggregate stats for the currently-filtered devices (GET /api/stats).

Returns ranked counts under keys `oui`, `manufacturer`, `alias`, and `uuid`
(top MAC vendors, manufacturer IDs, observed aliases, top UUIDs) for the same
window/filter/top-N the chart would show.

{FILTER_HELP}"""

GET_POINTS_DESC = f"""Point-level observations, one entry per raw advert (GET /api/points).

The point-level counterpart to list_devices: individual observations with their
seen_at/rssi instead of folded presence windows. May be downsampled for large
windows.

{FILTER_HELP}"""

EXPORT_DEVICES_CSV_DESC = f"""Combined CSV export of every device in the filtered view (GET /api/export.csv).

Returns the CSV text (full service/UUID history rows for all matching devices,
merged and sorted by seen_at) for the same start/end/q/mode/top filters as the
dashboard.

{FILTER_HELP}"""

def _request(method: str, path: str, *, params: Optional[dict] = None,
             json: Optional[dict] = None) -> httpx.Response:
    if params is not None:
        params = {k: v for k, v in params.items() if v is not None}
    try:
        with httpx.Client(base_url=BASE_URL, timeout=REQUEST_TIMEOUT_SECONDS) as client:
            resp = client.request(method, path, params=params, json=json)
    except httpx.ConnectError as exc:
        raise RuntimeError(
            f"Could not reach Bluetooth Demystifier at {BASE_URL}. Start the web "
            f"app with `python3 app.py`, or set BT_DEMYSTIFIER_URL to its address."
        ) from exc
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Request to {BASE_URL}{path} failed: {exc}") from exc

    if not resp.is_success:
        detail = None
        try:
            body = resp.json()
            if isinstance(body, dict):
                detail = body.get("error")
        except ValueError:
            detail = (resp.text or "").strip()[:500] or None
        suffix = f": {detail}" if detail else ""
        raise RuntimeError(
            f"API error {resp.status_code} for {method} {path}{suffix}"
        )
    return resp


def _get_json(path: str, params: Optional[dict] = None):
    return _request("GET", path, params=params).json()


def _get_text(path: str, params: Optional[dict] = None) -> str:
    return _request("GET", path, params=params).text


# --- Read / query tools -------------------------------------------------------
@mcp.tool(description=LIST_DEVICES_DESC)
def list_devices(start: Optional[str] = None, end: Optional[str] = None,
                 q: Optional[str] = None, mode: Optional[str] = None,
                 top: Optional[int] = None) -> list:
    return _get_json("/api/dots", {
        "start": start, "end": end, "q": q, "mode": mode, "top": top,
    })


@mcp.tool(description=GET_STATS_DESC)
def get_stats(start: Optional[str] = None, end: Optional[str] = None,
              q: Optional[str] = None, mode: Optional[str] = None,
              top: Optional[int] = None) -> dict:
    return _get_json("/api/stats", {
        "start": start, "end": end, "q": q, "mode": mode, "top": top,
    })


@mcp.tool(description=GET_POINTS_DESC)
def get_points(start: Optional[str] = None, end: Optional[str] = None,
               q: Optional[str] = None, mode: Optional[str] = None,
               top: Optional[int] = None) -> list:
    return _get_json("/api/points", {
        "start": start, "end": end, "q": q, "mode": mode, "top": top,
    })


@mcp.tool()
def get_device(address: str, start: Optional[str] = None,
               end: Optional[str] = None) -> dict:
    """Full detail for one device by MAC address (GET /api/device/<address>).

    Includes alias history, advertised service/solicited UUIDs, service-data
    history, classifications, manufacturer info and tags. Only the unique-alias
    list honors `start`/`end`; every other field is all-time.

    `address` is a colon-separated MAC, e.g. "AA:BB:CC:DD:EE:FF".
    """
    return _get_json(f"/api/device/{quote(address, safe='')}", {
        "start": start, "end": end,
    })


@mcp.tool(description=EXPORT_DEVICES_CSV_DESC)
def export_devices_csv(start: Optional[str] = None, end: Optional[str] = None,
                       q: Optional[str] = None, mode: Optional[str] = None,
                       top: Optional[int] = None) -> str:
    return _get_text("/api/export.csv", {
        "start": start, "end": end, "q": q, "mode": mode, "top": top,
    })


@mcp.tool()
def export_device_csv(address: str, start: Optional[str] = None,
                      end: Optional[str] = None) -> str:
    """CSV export of a single device's full history (GET /api/device/<address>/export.csv).

    Returns the CSV text for the given device, optionally bounded by
    `start`/`end`. `address` is a colon-separated MAC.
    """
    return _get_text(f"/api/device/{quote(address, safe='')}/export.csv", {
        "start": start, "end": end,
    })


@mcp.tool()
def get_connect_status(address: str) -> dict:
    return _get_json(f"/api/device/{quote(address, safe='')}/connect-status")


@mcp.tool()
def list_device_connections() -> dict:
    return _get_json("/api/device-connections")


@mcp.tool()
def get_auto_connect_success_count() -> dict:
    return _get_json("/api/auto-connect-successes/count")


@mcp.tool()
def get_monitor_status() -> dict:
    return _get_json("/api/monitor/status")


@mcp.tool()
def get_interface() -> dict:
    return _get_json("/api/interface")


@mcp.tool()
def get_scan_mode() -> dict:
    return _get_json("/api/scan-mode")


@mcp.tool()
def get_auto_start() -> dict:
    return _get_json("/api/auto-start")


@mcp.tool()
def get_connect_timeout() -> dict:
    return _get_json("/api/connect-timeout")


@mcp.tool()
def get_auto_connect_latest() -> dict:
    return _get_json("/api/auto-connect-latest")


@mcp.tool()
def get_auto_connect_latest_interval() -> dict:
    return _get_json("/api/auto-connect-latest-interval")


@mcp.tool()
def get_periodic_restart() -> dict:
    return _get_json("/api/periodic-restart")


@mcp.tool()
def get_periodic_restart_interval() -> dict:
    return _get_json("/api/periodic-restart-interval")


@mcp.tool()
def get_columns() -> dict:
    return _get_json("/api/columns")


@mcp.tool()
def get_theme_colors() -> dict:
    return _get_json("/api/theme-colors")


@mcp.tool()
def list_tags() -> list:
    return _get_json("/api/tags")


@mcp.tool()
def create_tag(name: str) -> dict:
    return _request("POST", "/api/tags", json={"name": name}).json()


@mcp.tool()
def rename_tag(name: str, new_name: str) -> dict:
    return _request(
        "PATCH", f"/api/tags/{quote(name, safe='')}", json={"name": new_name},
    ).json()


@mcp.tool()
def delete_tag(name: str) -> dict:
    return _request("DELETE", f"/api/tags/{quote(name, safe='')}").json()


@mcp.tool()
def add_device_tag(address: str, tag: str) -> dict:
    return _request(
        "POST", f"/api/device/{quote(address, safe='')}/tags", json={"tag": tag},
    ).json()


@mcp.tool()
def remove_device_tag(address: str, tag: str) -> dict:
    return _request(
        "DELETE",
        f"/api/device/{quote(address, safe='')}/tags/{quote(tag, safe='')}",
    ).json()


if __name__ == "__main__":
    if MCP_TRANSPORT == "stdio":
        mcp.run(transport="stdio")
    else:
        from mcp.server.transport_security import TransportSecuritySettings
        mcp.run(
            transport=MCP_TRANSPORT,
            host=MCP_HOST,
            port=MCP_PORT,
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=False,
            ),
        )
