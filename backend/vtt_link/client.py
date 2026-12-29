"""Thin HTTP client for the virtual tabletop (``vtt/``), called server-side.

Inside docker compose the VTT is ``http://vtt:8000``; set ``VTT_URL`` when running elsewhere. In multi-user mode the
VTT runs one table per DM behind a gateway (``vtt/backend/gateway``): every call names the signed-in user's table and
carries ``VTT_ENGINE_KEY``, so only the engine can act on a table by name.
"""
from __future__ import annotations

import json
from typing import Any

import httpx

from config import get_settings


class VTTError(RuntimeError):
    pass


def base_url() -> str:
    return get_settings().vtt_url.rstrip("/")


def configured() -> bool:
    return bool(base_url())


def _headers() -> dict[str, str]:
    import auth
    s = get_settings()
    if not auth.multi_user(s):
        return {}
    return {"X-LWE-Table": auth.current().name, "X-LWE-Engine-Key": s.vtt_engine_key}


def _call(method: str, path: str, timeout: float | None = None, **kw) -> Any:
    if not configured():
        raise VTTError("The virtual tabletop isn't linked (set VTT_URL)")
    try:
        r = httpx.request(method, base_url() + path, timeout=timeout or get_settings().vtt_timeout_seconds,
                          headers=_headers(),
                          **kw)
    except httpx.HTTPError as e:
        raise VTTError(f"Can't reach the virtual tabletop at {base_url()}: {e}") from e
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text[:200]
        raise VTTError(f"VTT said {r.status_code}: {detail}")
    return r.json() if r.content else None


def status() -> dict[str, Any]:
    if not configured():
        return {"configured": False, "reachable": False}
    try:
        info = _call("GET", "/api/config")
        return {"configured": True, "reachable": True, "mock": info.get("mock"), "version": info.get("version")}
    except VTTError as e:
        return {"configured": True, "reachable": False, "error": str(e)}


def maps() -> list[dict[str, Any]]:
    return _call("GET", "/api/maps", params={"type": "map"})


def get_map(map_id: str) -> dict[str, Any]:
    return _call("GET", f"/api/maps/{map_id}")


def map_view(map_id: str) -> dict[str, Any]:
    return _call("GET", f"/api/maps/{map_id}/view")


def push_map(map_id: str) -> None:
    _call("POST", f"/api/maps/{map_id}/push")


def send_scene(scene: dict[str, Any]) -> None:
    _call("POST", "/api/scene", json=scene)


def clear_scene() -> None:
    _call("DELETE", "/api/scene")


def media(path: str) -> httpx.Response:
    """Fetch a VTT media file (thumbnail / still / video) to re-serve same-origin to the dashboard."""
    if not configured():
        raise VTTError("The virtual tabletop isn't linked (set VTT_URL)")
    if not path.startswith(("maps/", "thumbs/", "starter_pack/")) or ".." in path:
        raise VTTError("Not a VTT media path")
    try:
        r = httpx.get(f"{base_url()}/media/{path}", timeout=30, headers=_headers())
    except httpx.HTTPError as e:
        raise VTTError(str(e)) from e
    if r.status_code != 200:
        raise VTTError(f"VTT media {r.status_code}")
    return r


def generate_map(description: str, *, title: str | None = None, tags: list[str] | None = None,
                 style: str = "", animate: bool = False) -> dict[str, Any]:
    """Queue an AI battle map on the VTT. Returns the job (poll with :func:`job`)."""
    return _call("POST", "/api/generate", json={"description": description[:600], "title": title, "style": style,
                                                "tags": tags or [], "animate": animate, "push": False})


def render_battlemap(plan: dict[str, Any], *, at: str, land: dict[str, Any] | None = None, description: str = "",
                     condition: str | None = None, climate: str | None = None, culture: str | None = None,
                     people: str | None = None, title: str | None = None,
                     subtitle: str | None = None, tags: list[str] | None = None, size: str = "40x28",
                     margin: int = 0, context: list[dict[str, Any]] | None = None,
                     push: bool = False) -> dict[str, Any]:
    """Queue a battle map rendered from a town plan by the VTT's battle-map worker (Blender + ComfyUI). ``plan`` is
    the plan's GeoJSON (here: as laid on the globe), ``at`` where to centre it (``lonlat:LON,LAT``), ``condition``
    how well kept the place is (None: from ``description``), ``climate`` dry|warm|temperate|wet|cold (what neglect looks
    like there and what houses are built of), ``culture`` the town's culture type (naval, highland, river, lake,
    nomadic, hunting: shifts what it builds with), ``people`` who builds it (a faction's ``building_style``; None:
    the worker reads it from ``description``).
    ``margin`` squares are rendered round it and painted to match ``context``: the maps already made next door
    (``{"map_id", "dx", "dy"}``, their centres in metres east and north of this one's). Returns the job (poll with
    :func:`job`)."""
    return _call("POST", "/api/battlemaps", timeout=120, json={
        "plan": plan, "land": land, "at": at, "size": size, "condition": condition, "climate": climate,
        "culture": culture, "people": people, "description": description[:4000],
        "title": (title or "")[:80] or None, "subtitle": (subtitle or "")[:120] or None, "tags": tags or [],
        "margin": margin, "context": context or [], "push": push})


def battlemap_health() -> dict[str, Any]:
    """Whether the VTT has a battle-map worker, and its Blender, textures and painter (ComfyUI)."""
    return _call("GET", "/api/battlemaps/health", timeout=20)


def make_token(name: str, description: str, tags: list[str] | None = None) -> dict[str, Any]:
    """Queue a round top-down portrait token for a character."""
    return _call("POST", "/api/tokens", json={"name": name[:80], "description": description[:600], "tags": tags or []})


def save_plan(url: str, *, title: str, tags: list[str] | None = None, push: bool = False,
              legend: dict[str, Any] | None = None) -> dict[str, Any]:
    """Queue rendering a town plan (a Watabou generator link) into the library, with a key of the town's places
    (``legend``: ``{"title", "places": [{"name", "kind", "faction"}]}``). Returns the job (poll with :func:`job`)."""
    return _call("POST", "/api/plans", json={"url": url, "title": title[:80], "tags": tags or [], "push": push,
                                             "legend": legend})


def upload_plan(png: bytes, geometry: dict[str, Any], *, title: str, tags: list[str] | None = None,
                push: bool = False, legend: dict[str, Any] | None = None, description: str = "") -> dict[str, Any]:
    """Add a town plan the engine drew itself (its picture and geometry) to the library, kept like a rendered one
    (bare picture, key, pins). Returns the asset."""
    meta = {"title": title[:80], "tags": tags or [], "push": push, "legend": legend, "description": description}
    return _call("POST", "/api/plans/upload", timeout=120, data={"meta": json.dumps(meta)},
                 files={"file": ("plan.png", png, "image/png"),
                        "geometry": ("plan.json", json.dumps(geometry).encode(), "application/json")})


def rekey_plan(asset_id: str, legend: dict[str, Any]) -> dict[str, Any]:
    """Redraw a saved plan's key and pins (``places[].pin``: [x, y] fractions of the plan) without rendering it
    again. VTTError (409) if it was saved before bare plans were kept."""
    return _call("POST", f"/api/plans/{asset_id}/key", json={"legend": legend})


def job(job_id: str) -> dict[str, Any]:
    return _call("GET", f"/api/jobs/{job_id}")


def jobs(timeout: float = 2.0) -> list[dict[str, Any]]:
    """The tabletop's recent jobs (newest first), wherever they were started: for the job tray."""
    return _call("GET", "/api/jobs", timeout=timeout)


def scene() -> dict[str, Any] | None:
    """The scene the tabletop's DM screen shows now (the engine's last one), or None."""
    return _call("GET", "/api/scene").get("scene")


def tokens() -> list[dict[str, Any]]:
    return _call("GET", "/api/maps", params={"type": "token"})


def session_log() -> list[dict[str, Any]]:
    return _call("GET", "/api/session-log")["entries"]


def add_note(text: str) -> dict[str, Any]:
    """A line in the table's session log (what feeds the next forecast)."""
    return _call("POST", "/api/session-log", json={"text": text})


def upload_map(data: bytes, filename: str, *, title: str, tags: list[str] | None = None,
               push: bool = False) -> dict[str, Any]:
    """Add a finished image to the VTT library as-is (no AI), optionally putting it on the table."""
    out = _call("POST", "/api/upload", data={"mode": "display", "push": str(push).lower(), "title": title[:80],
                                            "tags": ",".join(tags or [])},
                files={"file": (filename, data, "application/octet-stream")})
    return out["asset"]



def studio_create(doc: dict[str, Any]) -> dict[str, Any]:
    """A new Map Studio document (a dungeon level, ...): its row, with ``id``."""
    return _call("POST", "/api/studio", json={"doc": doc})


def studio_put(doc_id: str, doc: dict[str, Any]) -> dict[str, Any]:
    return _call("PUT", f"/api/studio/{doc_id}", json={"doc": doc})


def studio_export(doc_id: str, push: bool = False) -> dict[str, Any]:
    """Render the document's table copy into the library at true scale: ``{"asset", "view"}``."""
    return _call("POST", f"/api/studio/{doc_id}/export", json={"push": push}, timeout=300)


def set_map_tokens(map_id: str, tokens: list[dict[str, Any]]) -> int:
    """Lay out a library map's tokens (``name``, ``x``/``y`` 0..1, ``size`` squares, ``hidden``, ``color``)."""
    return _call("PUT", f"/api/maps/{map_id}/tokens", json=tokens)["tokens"]

def delete_map(map_id: str) -> None:
    _call("DELETE", f"/api/maps/{map_id}")


def table_state() -> dict[str, Any]:
    """What is on the table now (the map, its view, grid...). Never includes DM-only scene data."""
    return _call("GET", "/api/state")
