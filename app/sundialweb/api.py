"""FastAPI application: JSON API plus the static frontend."""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import math
import os
import queue
import re
import shutil
import statistics
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from starlette.datastructures import MutableHeaders

from . import solar
from .design import DesignParams, build_design, sun_table, accuracy_report
from .meshing import BodyGeometry, build_all, dish_depth, shadowed_days_report, continuity_report

log = logging.getLogger("sundialweb")

WEB_DIR = Path(__file__).resolve().parent.parent.parent / "web"
CACHE_DIR = Path(os.environ.get("SUNDIAL_CACHE", os.path.join(tempfile.gettempdir(), "sundial-web")))
CACHE_DIR.mkdir(parents=True, exist_ok=True)
# the opening dial built at image build time (see Dockerfile), copied into an empty cache at startup
SEED_DIR = Path(os.environ.get("SUNDIAL_SEED", "/srv/seed"))

CACHE_VERSION = "16"  # bump when the geometry changes so cached results are rebuilt


class SecurityHeaders:
    """Plain ASGI middleware (streams pass through untouched): browsers must
    not sniff content types, and cross-origin requests carry the origin only."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_wrapped(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            await send(message)

        await self.app(scope, receive, send_wrapped)


@asynccontextmanager
async def lifespan(_app):
    workers = os.environ.get("WEB_CONCURRENCY", "1").strip()
    if workers not in ("", "1"):
        log.error("WEB_CONCURRENCY=%s: this app must run as a single process (uvicorn --workers 1, as the "
                  "Dockerfile does). The job table and the build queue live in memory, so a second worker "
                  "answers 404 for jobs it never saw and builds the same dial twice.", workers)
    _warm_up()
    yield


app = FastAPI(title="Bernhardt sundial generator", version="1.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(SecurityHeaders)

VIEWER_FACES = {"dial": 60000, "roller_1": 24000, "roller_2": 24000, "stand": 24000}


def viewer_glb(meshes: dict) -> bytes:
    """One small GLB with all four parts for the browser: the print meshes
    decimated to a few tens of thousands of faces each (2 MB instead of
    28 MB of STL), vertex data untouched in orientation."""
    import trimesh
    slim = {}
    for name, m in meshes.items():
        target = VIEWER_FACES.get(name, 30000)
        try:
            slim[name] = m.simplify_quadric_decimation(face_count=target) if len(m.faces) > target else m
        except Exception:   # decimation library missing: ship the full mesh
            slim[name] = m
    return trimesh.Scene(slim).export(file_type="glb")


_TEXT_RE = r"^[^\x00-\x1f<>]*$"   # one line, no control characters, no markup


class GenerateRequest(BaseModel):
    lat: float = Field(..., ge=-89.9, le=89.9, allow_inf_nan=False)
    lon: float = Field(..., ge=-180.0, le=180.0, allow_inf_nan=False)
    utc_offset_h: float = Field(..., ge=-14.0, le=14.0, allow_inf_nan=False)
    zone_label: str = Field("", max_length=24, pattern=_TEXT_RE)      # engraved: every character is a boolean cut
    summer_label: str = Field("", max_length=12, pattern=_TEXT_RE)
    year: int = Field(default_factory=lambda: datetime.now(timezone.utc).year, ge=1900, le=2200)
    scale_radius: float = Field(75.0, ge=30.0, le=250.0, allow_inf_nan=False)
    min_roller_radius: float = Field(4.0, ge=2.0, le=15.0, allow_inf_nan=False)
    hour_first: Optional[int] = Field(None, ge=1, le=11)
    hour_last: Optional[int] = Field(None, ge=13, le=23)
    engrave: bool = True
    place_name: str = Field("", max_length=120, pattern=_TEXT_RE)   # for the zip name and the readme, not engraved
    tz_name: str = Field("", max_length=64, pattern=_TEXT_RE)       # IANA zone, so the viewer can show "now" with summer time

    @model_validator(mode="after")
    def _hours_together(self):
        if (self.hour_first is None) != (self.hour_last is None):
            raise ValueError("hour_first and hour_last go together: give both or neither")
        return self


def _latest_path():
    return CACHE_DIR / "latest.json"


def _slug(text: str, limit: int = 40, underscores: bool = False) -> str:
    """ASCII file-name slug, at most `limit` characters; '' when nothing of
    the text survives (Arabic, CJK, ...) so the caller picks its fallback."""
    import unicodedata
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    t = re.sub(r"[^A-Za-z0-9_]+" if underscores else r"[^A-Za-z0-9]+", "-", t).strip("-").lower()
    if len(t) > limit:   # cut between words, never inside one ("stuttgart-germany" stays whole, "stuttgart-germ" does not happen)
        cut = t.rfind("-", 0, limit + 1)
        t = t[:cut] if cut >= limit // 2 else t[:limit]
    return t.strip("-")


def _zip_name(place_name: str, lat: float, lon: float, scale_radius: float) -> str:
    place = _slug(place_name) or _slug(location_text_short(lat, lon)) or "sundial"
    return f"sundial-{place}-{int(round(2 * scale_radius))}mm.zip"


def _public_place(name: str) -> str:
    """Coarse form of a visitor's place name for what other visitors see:
    the last two comma parts (town, country), parts with digits dropped
    (house numbers, postcodes), 60 characters at most."""
    parts = [s.strip() for s in (name or "").split(",") if s.strip() and not re.search(r"\d", s)]
    return ", ".join(parts[-2:])[:60]


PLA_DENSITY = 1.24   # g/cm3
CACHE_MAX_MB = float(os.environ.get("SUNDIAL_CACHE_MAX_MB", "1500"))   # each dial is about 40 MB on disk
STALE_BUILD_S = 3600.0   # a folder without info.json untouched this long is a dead build


def prune_cache(keep: set = ()):
    """Drop the oldest dial folders until the cache is under CACHE_MAX_MB,
    never the ones in ``keep`` (the dial just made, the opening one).
    Folders without info.json (interrupted builds) go once they are stale."""
    try:
        latest = json.loads(_latest_path().read_text()).get("id")
    except Exception:
        latest = None
    keep = set(keep) | ({latest} if latest else set())
    now = time.time()
    dirs = []
    for d in CACHE_DIR.iterdir():
        if not d.is_dir():
            continue
        if (d / "info.json").exists():
            size = sum(f.stat().st_size for f in d.iterdir() if f.is_file())
            dirs.append((d.stat().st_mtime, size, d))
        elif now - d.stat().st_mtime > STALE_BUILD_S:
            shutil.rmtree(d, ignore_errors=True)
    total = sum(sz for _, sz, _ in dirs)
    for _, size, d in sorted(dirs):
        if total <= CACHE_MAX_MB * 1e6:
            break
        if d.name in keep:
            continue
        shutil.rmtree(d, ignore_errors=True)
        total -= size


BEDS_MM = (180, 220, 250, 300, 350, 400)


def _timezone_info(lat: float, lon: float, year: Optional[int] = None):
    """Standard (non-DST) offset of the time zone at a location, as the
    rules stand in `year` (the dial's year; zones do change their rules)."""
    try:
        from timezonefinder import TimezoneFinder
        from zoneinfo import ZoneInfo
        name = TimezoneFinder().timezone_at(lat=lat, lng=lon)
    except Exception:  # pragma: no cover - optional dependency
        name = None
    if not name:
        off = round(lon / 15.0)
        return {"tz": None, "utc_offset_h": float(off), "label": f"UTC{off:+d}", "dst": False}
    from zoneinfo import ZoneInfo
    z = ZoneInfo(name)
    year = year or datetime.now(timezone.utc).year
    jan = datetime(year, 1, 15, 12, tzinfo=z)
    jul = datetime(year, 7, 15, 12, tzinfo=z)
    o_jan = jan.utcoffset().total_seconds() / 3600.0
    o_jul = jul.utcoffset().total_seconds() / 3600.0
    std = min(o_jan, o_jul)
    std_dt = jan if o_jan <= o_jul else jul
    dst_dt = jul if o_jan <= o_jul else jan
    abbr = std_dt.tzname() or ""
    if abbr.startswith(("+", "-")) or not abbr:
        abbr = ""
    summer = ""
    if o_jan != o_jul:
        summer = dst_dt.tzname() or ""
        if summer.startswith(("+", "-")) or not summer:
            o = max(o_jan, o_jul); hs = int(abs(o)); ms = int(round((abs(o) - hs) * 60))
            summer = f"UTC{'+' if o >= 0 else '-'}{hs}" + (f":{ms:02d}" if ms else "")
    sign = "+" if std >= 0 else "-"
    h = int(abs(std)); m = int(round((abs(std) - h) * 60))
    utc = f"UTC{sign}{h}" + (f":{m:02d}" if m else "")
    label = f"{abbr}  {utc}" if abbr else utc
    return {"tz": name, "utc_offset_h": std, "label": label, "dst": o_jan != o_jul, "abbr": abbr, "utc": utc, "summer_label": summer}


# ---------------------------------------------------------------- request limits
# The query endpoints and the cached generate path are cheap to call and
# anonymous; a small token bucket per visitor keeps one script from pegging
# the CPU the builder needs.

_buckets: dict = {}
_bucket_lock = threading.Lock()
DESIGN_RATE = float(os.environ.get("SUNDIAL_DESIGN_RATE", "30"))       # /api/design + /api/sun calls per minute per visitor
GENERATE_RATE = float(os.environ.get("SUNDIAL_GENERATE_RATE", "20"))   # cached /api/generate answers per minute per visitor
TRUST_PROXY = os.environ.get("SUNDIAL_TRUST_PROXY", "auto").strip().lower()


def _allow(bucket: str, key: str, per_minute: float) -> bool:
    """Token bucket: `per_minute` requests a minute, bursts up to as many."""
    if not key or per_minute <= 0:
        return True
    now = time.time()
    with _bucket_lock:
        if len(_buckets) > 5000:
            _buckets.clear()
        tokens, t0 = _buckets.get((bucket, key), (per_minute, now))
        tokens = min(per_minute, tokens + (now - t0) * per_minute / 60.0)
        ok = tokens >= 1.0
        _buckets[(bucket, key)] = (tokens - 1.0 if ok else tokens, now)
        return ok


def _is_private(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def _client_addr(request: Optional[Request]) -> str:
    """The visitor's address.  X-Forwarded-For is client-controlled unless a
    proxy in front rewrites it, so it is honoured only behind one
    (SUNDIAL_TRUST_PROXY=1, or `auto`: the peer is a private/loopback
    address) and then the last entry, the one the proxy appended, counts."""
    if request is None:
        return ""
    peer = request.client.host if request.client else ""
    xff = request.headers.get("x-forwarded-for", "")
    trusted = TRUST_PROXY in ("1", "true", "yes") or (TRUST_PROXY not in ("0", "false", "no") and _is_private(peer))
    if xff and trusted:
        return xff.split(",")[-1].strip() or peer
    return peer


def _visitor(request: Optional[Request]) -> str:
    """Key for the per-visitor buckets: the session the page sends, else the address."""
    if request is None:
        return ""
    return request.headers.get("x-sundial-session", "")[:64] or _client_addr(request)


@app.get("/api/timezone")
def api_timezone(lat: float = Query(..., ge=-89.9, le=89.9, allow_inf_nan=False),
                 lon: float = Query(..., ge=-180.0, le=180.0, allow_inf_nan=False),
                 year: Optional[int] = Query(None, ge=1900, le=2200)):
    return _timezone_info(lat, lon, year)


@app.get("/api/sun")
def api_sun(request: Request,
            lat: float = Query(..., ge=-89.9, le=89.9, allow_inf_nan=False),
            lon: float = Query(..., ge=-180.0, le=180.0, allow_inf_nan=False),
            utc_offset_h: float = Query(..., ge=-14.0, le=14.0, allow_inf_nan=False),
            year: int = Query(..., ge=1900, le=2200), month: int = Query(..., ge=1, le=12), day: int = Query(..., ge=1, le=31),
            step_min: int = Query(5, ge=1, le=60)):
    if not _allow("design", _visitor(request), DESIGN_RATE):
        raise HTTPException(429, "too many requests; slow down a little")
    p = DesignParams(lat=lat, lon=lon, utc_offset_h=utc_offset_h, year=year)
    try:
        hours, v = sun_table(build_design_light(p), month, day, step_min)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"hours": hours.tolist(), "enu": np.round(v, 5).tolist()}


_design_cache: dict = {}
_design_lock = threading.Lock()


@app.get("/api/design")
def api_design(request: Request,
               lat: float = Query(..., ge=-89.9, le=89.9, allow_inf_nan=False),
               lon: float = Query(..., ge=-180.0, le=180.0, allow_inf_nan=False),
               utc_offset_h: float = Query(..., ge=-14.0, le=14.0, allow_inf_nan=False),
               year: int = Query(2026, ge=1900, le=2200),
               scale_radius: float = Query(75.0, ge=30.0, le=250.0, allow_inf_nan=False),
               min_roller_radius: float = Query(4.0, ge=2.0, le=15.0, allow_inf_nan=False),
               hour_first: Optional[int] = Query(None, ge=1, le=11), hour_last: Optional[int] = Query(None, ge=13, le=23)):
    """The dial's facts without any meshing: hour range, longest day, roller
    radii, accuracy.  Takes a few seconds, cached in memory."""
    if (hour_first is None) != (hour_last is None):
        raise HTTPException(422, "hour_first and hour_last go together: give both or neither")
    key = json.dumps([round(lat, 4), round(lon, 4), utc_offset_h, year, scale_radius, min_roller_radius, hour_first, hour_last])
    with _design_lock:
        hit = _design_cache.get(key)
    if hit:
        return hit
    if not _allow("design", _visitor(request), DESIGN_RATE):
        raise HTTPException(429, "too many requests; slow down a little")
    p = DesignParams(lat=lat, lon=lon, utc_offset_h=utc_offset_h, year=year, scale_radius=scale_radius,
                     min_roller_radius=min_roller_radius, hour_first=hour_first, hour_last=hour_last)
    try:
        d = build_design(p)
    except ValueError as exc:
        raise HTTPException(422, f"no dial for these values: {exc}")
    out = {
        "hour_first": d.hour_first, "hour_last": d.hour_last,
        "sunrise_earliest": d.sunrise_earliest, "sunset_latest": d.sunset_latest,
        "roller_r_min": d.min_roller_r, "roller_r_max": d.max_roller_r,
        "roller_z_min": float(min(r.z.min() for r in d.rollers)), "roller_z_max": float(max(r.z.max() for r in d.rollers)),
        "tilt_deg": abs(lat), "minute_ticks": d.R * math.pi / 720.0 >= 0.7,
        "accuracy": accuracy_report(d, 1.0),
        "profiles": _profiles(d),
        "warnings": _warnings(lat, scale_radius, d),
    }
    with _design_lock:
        if len(_design_cache) > 200:
            _design_cache.clear()
        _design_cache[key] = out
    return out


def _profiles(d):
    return {rp.name: {"z": np.round(np.interp(np.linspace(0, 1, 120), np.linspace(0, 1, len(rp.z)), rp.z), 3).tolist(),
                      "r": np.round(np.interp(np.linspace(0, 1, 120), np.linspace(0, 1, len(rp.r)), rp.r), 3).tolist()}
            for rp in d.rollers}


def _hm(hours: float) -> str:
    m = int(round(hours * 60))
    return f"{(m // 60) % 24:02d}:{m % 60:02d}"


def _warnings(lat, scale_radius, d):
    warnings = []
    if abs(lat) < 8:
        warnings.append("Within 8 degrees of the equator the stand keeps the dial's axis at 8 degrees (a flatter stem could not hold it), so readings drift by up to about 12 minutes around the solstices.")
    if abs(lat) < 27:
        warnings.append("Below about 27 degrees latitude the winter sun no longer stays on the open side of the crescent, so winter readings get shadowed by the dial body. The design is meant for 27 to 66 degrees.")
    elif abs(lat) < 35:
        warnings.append("Low latitude: the stand is tall and the early/late hours are shadowed for a few weeks around the equinoxes.")
    if scale_radius < 60:
        warnings.append("Small dial: the equation-of-time bulge on the roller is only a few millimetres, expect about 5 minute accuracy.")
    # compare the hours actually engraved with the longest day (manual range or the 3..21 clamp)
    manual = d.params.hour_first is not None or d.params.hour_last is not None
    narrower = d.hour_first > math.floor(d.sunrise_earliest) or d.hour_last < math.ceil(d.sunset_latest)
    if manual and narrower:
        warnings.append("Manual hour range is narrower than the summer day at this location.")
    elif narrower:
        warnings.append(f"The dial engraves 3 to 21 at most; the summer sun is up from {_hm(d.sunrise_earliest)} to {_hm(d.sunset_latest)} here.")
    return warnings


def build_design_light(p: DesignParams):
    # sun_table only needs the params, avoid the full design
    class _D:  # minimal duck type
        params = p
    return _D()


def _matrix_rows(M):
    return [[float(x) for x in row] for row in np.asarray(M)]


def _assembly(d, parts):
    lat = d.params.lat
    s = 1.0 if lat >= 0 else -1.0
    frame = solar.dial_frame(lat)          # rows = dial axes in ENU
    stand_rot = np.diag([s, s, 1.0])
    centre_stand = np.array(parts["stand_info"]["dial_centre"])
    centre_enu = stand_rot @ centre_stand
    dial_to_world = np.eye(4)
    dial_to_world[:3, :3] = frame.T
    dial_to_world[:3, 3] = centre_enu
    stand_to_world = np.eye(4)
    stand_to_world[:3, :3] = stand_rot
    rollers = {}
    g = parts["geometry"]
    hub_top = parts["dial_info"]["hub_top_z"]
    for name, mesh, inf in parts["rollers"]:
        r2d = np.eye(4)
        r2d[2, 3] = hub_top                     # the roller's bell seats on the hub top
        rollers[name] = _matrix_rows(dial_to_world @ r2d)
    return {"dial_to_world": _matrix_rows(dial_to_world),
            "stand_to_world": _matrix_rows(stand_to_world),
            "rollers_to_world": rollers,
            "dial_centre_enu": centre_enu.tolist()}


def _cache_key(req: GenerateRequest) -> str:
    geo = req.model_dump(exclude={"place_name", "tz_name"})   # names change no geometry
    return hashlib.sha1((CACHE_VERSION + json.dumps(geo, sort_keys=True)).encode()).hexdigest()[:16]


def _read_info(meta_path: Path):
    """The info.json of a finished dial, or None.  A file cut short by a
    kill mid-write counts as a miss and its folder is removed, so the place
    is built again instead of answering 500 until the cache is wiped."""
    try:
        return json.loads(meta_path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        log.warning("unreadable %s: dropping the folder so the dial is rebuilt", meta_path)
        shutil.rmtree(meta_path.parent, ignore_errors=True)
        return None


def _cached(req: GenerateRequest):
    return _read_info(CACHE_DIR / _cache_key(req) / "info.json")


def _personalise(info: dict, req: GenerateRequest) -> dict:
    """The geometry under a cache key is shared by everyone with the same
    coordinates; the names in the answer are the caller's own."""
    out = dict(info)
    out["params"] = {**info["params"], "place_name": req.place_name, "tz_name": req.tz_name}
    out["zip_name"] = _zip_name(req.place_name, req.lat, req.lon, info["design"]["scale_radius"])
    return out


def _public_info(info: dict) -> dict:
    """What every visitor may see of someone else's dial: coordinates to
    about a kilometre, the place at town/country level."""
    p = info["params"]
    out = dict(info)
    out["params"] = {**p, "lat": round(p["lat"], 2), "lon": round(p["lon"], 2), "place_name": _public_place(p.get("place_name", ""))}
    out["zip_name"] = _zip_name(out["params"]["place_name"], p["lat"], p["lon"], info["design"]["scale_radius"])
    return out


STAGES = ("design", "dial", "roller_1", "roller_2", "stand", "export")


def generate(req: GenerateRequest, progress=None):
    key = _cache_key(req)
    out = CACHE_DIR / key
    meta_path = out / "info.json"
    info = _read_info(meta_path)
    if info:
        return info
    # built in a hidden sibling folder and moved into place whole, so a
    # crash or restart never leaves a half dial under the key
    tmp = CACHE_DIR / f".{key}.{uuid.uuid4().hex[:6]}.tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        info = _build_into(tmp, key, req, progress or (lambda stage: None))
        other = _read_info(meta_path) if meta_path.exists() else None
        if other:                                    # the same dial finished elsewhere meanwhile
            shutil.rmtree(tmp, ignore_errors=True)
            return other
        if out.exists():                             # a partial folder from an older server
            shutil.rmtree(out, ignore_errors=True)
        os.replace(tmp, out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    try:
        prune_cache(keep={key})
    except Exception:
        pass
    return info


def _build_into(out: Path, key: str, req: GenerateRequest, tell):
    tell("design")
    p = DesignParams(lat=req.lat, lon=req.lon, utc_offset_h=req.utc_offset_h, year=req.year, summer_label=req.summer_label,
                     scale_radius=req.scale_radius, min_roller_radius=req.min_roller_radius,
                     hour_first=req.hour_first, hour_last=req.hour_last,
                     zone_label=req.zone_label.strip())
    d = build_design(p)
    parts = build_all(d, engrave=req.engrave, progress=tell)
    g: BodyGeometry = parts["geometry"]
    tell("export")

    files = {}
    stl_names = {}
    parts["dial"].export(out / "dial.stl")
    stl_names["dial"] = "dial.stl"
    for name, mesh, inf in parts["rollers"]:
        mesh.export(out / f"{name}.stl")
        stl_names[name] = f"{name}.stl"
    parts["stand"].export(out / "stand.stl")
    stl_names["stand"] = "stand.stl"
    for k, fn in stl_names.items():
        files[k] = f"/api/files/{key}/{fn}"

    meshes = {"dial": parts["dial"], "stand": parts["stand"], **{name: mesh for name, mesh, inf in parts["rollers"]}}
    (out / "viewer.glb").write_bytes(viewer_glb(meshes))
    files["glb"] = f"/api/files/{key}/viewer.glb"
    bounds = {k: m.bounds.tolist() for k, m in meshes.items()}
    # print facts per part: the meshes are already in print orientation
    # (dial scale side up, rollers bell down, stand plate down)
    part_facts = {}
    for k, m in meshes.items():
        ext = (m.bounds[1] - m.bounds[0]).tolist()
        vol = float(abs(m.volume)) / 1000.0
        part_facts[k] = {"size_mm": [round(x, 1) for x in ext], "volume_cm3": round(vol, 1),
                         "weight_g": round(vol * PLA_DENSITY), "footprint_mm": round(max(ext[0], ext[1]), 1)}
    largest = max(f["footprint_mm"] for f in part_facts.values())
    bed_mm = next((b for b in BEDS_MM if b >= largest + 10), BEDS_MM[-1])
    warnings = _warnings(req.lat, req.scale_radius, d)

    info = {
        "id": key,
        "version": CACHE_VERSION,
        "files": files,
        "zip": f"/api/files/{key}/sundial.zip",
        "zip_name": _zip_name(req.place_name, req.lat, req.lon, d.R),
        "parts": part_facts,
        "bed_mm": bed_mm,
        "params": req.model_dump(),
        "design": {
            "omega": d.omega,
            "psi_noon_deg": d.psi_noon,
            "hour_first": d.hour_first,
            "hour_last": d.hour_last,
            "sunrise_earliest": d.sunrise_earliest,
            "sunset_latest": d.sunset_latest,
            "roller_r_min": d.min_roller_r,
            "roller_r_max": d.max_roller_r,
            "roller_z_min": float(min(r.z.min() for r in d.rollers)),
            "roller_z_max": float(max(r.z.max() for r in d.rollers)),
            "rollers": [{"name": r.name, "label": r.label} for r in d.rollers],
            "dish_depth": dish_depth(g, d),
            "scale_radius": d.R,
            "outer_radius": g.R_out,
            "tilt_deg": parts["stand_info"]["tilt_deg"],
            "stem_length": parts["stand_info"]["stem_length"],
            "base_radius": parts["stand_info"]["base_radius"],
            "plate_bounds": parts["stand_info"]["plate_bounds"],
            "plate_thickness": parts["stand_info"]["plate_thickness"],
            "base_centre_y": parts["stand_info"]["base_centre_y"],
            "thread": parts["rollers"][0][2]["thread"],
            "minute_ticks": d.R * math.pi / 720.0 >= 0.7,
        },
        "stability": parts["stand_info"]["stability"],
        "bounds": bounds,
        "assembly": _assembly(d, parts),
        "accuracy": accuracy_report(d, 1.0),
        "profiles": _profiles(d),
        "shadowed": shadowed_days_report(d, g, parts["dial_info"]["surface"]),
        "continuity": continuity_report(parts),
        "warnings": warnings,
    }
    # README for the zip
    readme = _readme(info)
    (out / "README.txt").write_text(readme)
    with zipfile.ZipFile(out / "sundial.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        for fn in list(stl_names.values()) + ["README.txt"]:
            zf.write(out / fn, arcname=fn)
    info["zip_bytes"] = (out / "sundial.zip").stat().st_size
    (out / "info.json").write_text(json.dumps(info))   # last: its presence means the folder is complete
    return info


def site_notes(lang: str = "en", pole: str = "north") -> dict:
    """Print notes and setup steps from the site's own strings (web/i18n.js),
    so the README and the page never drift apart.  South of the equator the
    plate is aimed at true south, so step 2 takes its southern variant."""
    out = {"print": [], "steps": []}
    try:
        src = (WEB_DIR / "i18n.js").read_text()
        m = re.search(r"^S\.%s = \{\n(.*?)\n\};" % re.escape(lang), src, re.S | re.M)
        block = m.group(1) if m else ""
        def get(key):
            mm = re.search(r"(?<![A-Za-z0-9_])%s: '((?:[^'\\]|\\.)*)'" % key, block)
            return mm.group(1).replace("\\'", "'") if mm else ""
        out["print"] = [get(f"pn{i}") for i in range(1, 6) if get(f"pn{i}")]
        sfx = "S" if pole == "south" else ""
        step = lambda i: (get(f"s{i}h{sfx}") or get(f"s{i}h"), get(f"s{i}p{sfx}") or get(f"s{i}p"))
        out["steps"] = [step(i) for i in range(1, 5) if get(f"s{i}h")]
    except Exception:
        pass
    return out


@app.get("/api/notes")
def api_notes(lang: str = "en", lat: float = 0.0):
    pole = "south" if lat < 0 else "north"
    notes = site_notes(lang if re.fullmatch(r"[a-z]{2}", lang or "") else "en", pole)
    if not (notes["print"] and notes["steps"]):   # a well-formed code the site does not speak (xx): English, not empty lists
        notes = site_notes("en", pole)
    return notes


def _readme(info):
    d = info["design"]; p = info["params"]
    acc = "\n".join(f"    {a['from']} - {a['to']}: up to {abs(a['max_error_min']):.1f} min {a['sign']}"
                    for a in info["accuracy"]) or "    none"
    sh = "\n".join(f"    {x['from']} - {x['to']} ({x['hours']})" for x in info["shadowed"]) or "    none"
    zone = p["zone_label"] or "UTC%+g" % p["utc_offset_h"]
    stab = info["stability"]; thr = d["thread"]
    pb = d["plate_bounds"]; pw, pl = pb[2] - pb[0], pb[3] - pb[1]
    summer_note = (f"  The outer row of numerals is standard time ({zone}); the inner row is summer\n  time ({p['summer_label']})."
                   if p.get("summer_label") else "  The scale shows standard time; this zone keeps no summer time.")
    pole = "north" if p["lat"] >= 0 else "south"
    # facing the pole, east (where the shadow travels) is on the reader's right
    # north of the equator and on the left south of it
    direction = "right to left" if p["lat"] >= 0 else "left to right"
    notes = site_notes("en", pole)
    # the README is shared by everyone with these coordinates: the place is
    # named by the coordinates, not by whoever asked first
    return f"""Bernhardt precision sundial, generated for
  latitude {p['lat']:.4f}, longitude {p['lon']:.4f}, zone {zone}
  reading circle radius {d['scale_radius']:.1f} mm, hours {d['hour_first']} to {d['hour_last']}

Parts
  dial.stl      crescent dial with hub and the threaded pin on top. Print scale side up,
                standing on the flat hub foot, no supports: the dish and wings climb out
                of the hub at 45 degrees or steeper. It is tall and its weight
                leans out over the foot, so it needs a brim of 5 to 8 mm.
  roller_1.stl  gnomon for 21 December to 21 June (one dimple in the rim under the
                bell). Prints bell down on its flat ring, no supports.
  roller_2.stl  gnomon for 21 June to 21 December (two dimples). Same.
  stand.stl     base plate in the shape of your noon analemma (the figure the sun traces
                at twelve o'clock over a year, engraved with its months), with the stem
                rising from one loop and bending into the polar axis ({d['tilt_deg']:.1f} degrees),
                keyed pin, and the location in degrees, minutes and seconds. The plate is
                {pw:.0f} x {pl:.0f} mm and sized so the assembled dial can be tilted
                {stab['required_tip_angle_deg']:.0f} degrees before it tips (this one: {stab['tip_angle_deg']:.0f} degrees,
                {stab['margin_mm']:.0f} mm of footprint beyond the centre of mass).

Printing
{chr(10).join("  " + n for n in notes["print"])}

Setting it up
{chr(10).join(f"  {i + 1}. {h}: {t}" for i, (h, t) in enumerate(notes["steps"]))}

Assembly
  Put the dial on the stand pin (the flat on the pin keys the orientation).
  Level the plate, point its long axis exactly towards {pole} (true, not magnetic).
  Screw the roller for the current half year onto the hub's pin until its bell seats on
  the shoulder: the thread is a coarse rounded one ({thr['pitch']:.1f} mm pitch, {thr['clearance']:.1f} mm clearance)
  that prints without calibration; the bell, not the thread, sets the height.
  Stand on the {pole} side, where the dial's face tilts towards you: the numerals have their
  tops towards the hub and the hours run from {direction}. Read the time at the LEADING
  edge of the roller's shadow on the outer ring, where it crosses the tick ends.
{summer_note}
  Swap the roller at each solstice.

Accuracy
  Within a few tenths of a minute, except near the solstices where the equation of
  time changes while the sun's declination stalls; no roller can then be tangent to
  every ray (Glaeser & Hofmann 2004):
{acc}
  Around the equinoxes the low sun skims the wing tips for a few days, shadowing the
  first and last hour of the day:
{sh}
"""


def location_text_short(lat, lon):
    return f"{abs(lat):.2f}{'N' if lat >= 0 else 'S'}-{abs(lon):.2f}{'E' if lon >= 0 else 'W'}"


# ---------------------------------------------------------------- jobs
# One worker thread builds dials in order, each build in its own thread
# with a deadline so a hung boolean never stalls the queue; the browser
# follows a job by server-sent events.  Stage durations of the last builds
# give the estimate the progress bar moves on between events.

_jobs: dict = {}
_job_queue: "queue.Queue[str]" = queue.Queue()
_jobs_lock = threading.Lock()
_worker_thread: Optional[threading.Thread] = None
_followers: dict = {}   # job id -> open event streams
MAX_QUEUE = int(os.environ.get("SUNDIAL_MAX_QUEUE", "12"))             # dials waiting at once
MAX_PER_CLIENT = int(os.environ.get("SUNDIAL_MAX_PER_CLIENT", "2"))    # pending dials per visitor (session; address when the page sends none)
MAX_PER_ADDRESS = int(os.environ.get("SUNDIAL_MAX_PER_ADDRESS", "6"))  # pending dials per address, which a household or office shares
MAX_FOLLOWERS = int(os.environ.get("SUNDIAL_MAX_FOLLOWERS", "8"))      # open event streams per job (more fall back to polling)
BUILD_TIMEOUT_S = float(os.environ.get("SUNDIAL_BUILD_TIMEOUT", "600"))  # a build longer than this is given up on
STREAM_MAX_S = 30 * 60.0                                                 # an event stream never outlives this


def _log_path():
    return CACHE_DIR / "creations.jsonl"


def _log_creation(req: GenerateRequest, session: str, client: str, cached: bool):
    """Internal log of every dial asked for: one JSON line each.  The session
    and client are hashed, the place kept at town level; the log never
    leaves the server as is."""
    rec = {"t": round(time.time(), 1), "lat": round(req.lat, 4), "lon": round(req.lon, 4), "place": _public_place(req.place_name)[:80],
           "mm": int(round(2 * req.scale_radius)), "year": req.year, "cached": cached,
           "session": hashlib.sha1(("s:" + session).encode()).hexdigest()[:12] if session else "",
           "client": hashlib.sha1(("c:" + client).encode()).hexdigest()[:12] if client else ""}
    try:
        with _log_path().open("a") as f:
            f.write(json.dumps(rec) + "\n")
    except Exception:
        pass


HISTORY_MIN_GAP_S = 60.0   # on the public map a session places at most one dial per minute


@app.get("/api/history")
def api_history(limit: int = Query(500, ge=1, le=2000)):
    """Where dials have been made so far, for the map: coordinates rounded
    to a tenth of a degree, places at town level, no identities, at most
    one entry per session per minute."""
    rows = []
    try:
        for line in _log_path().read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    except Exception:
        rows = []
    last_by_session = {}
    out = []
    for r in rows:
        sid = r.get("session") or r.get("client") or ""
        if sid and r["t"] - last_by_session.get(sid, -1e12) < HISTORY_MIN_GAP_S:
            continue
        if sid:
            last_by_session[sid] = r["t"]
        out.append({"lat": round(r["lat"], 1), "lon": round(r["lon"], 1), "place": _public_place(r.get("place", "")), "mm": r.get("mm"), "t": int(r["t"])})
    places = {(p["lat"], p["lon"]) for p in out}
    return {"count": len(out), "places": len(places), "items": out[-limit:]}


def _note_latest(info):
    """Remember the dial most recently made, so newcomers see a real one."""
    try:
        _latest_path().write_text(json.dumps({"id": info["id"], "made_at": time.time(), "version": CACHE_VERSION}))
    except Exception:
        pass


def _latest_record():
    """latest.json and the info it names, if that dial is still on disk and
    was built with the current CACHE_VERSION; otherwise the newest current
    dial in the cache (latest.json is repointed); otherwise (None, None)."""
    try:
        rec = json.loads(_latest_path().read_text())
        if rec.get("version") == CACHE_VERSION:
            info = json.loads((CACHE_DIR / rec["id"] / "info.json").read_text())
            return rec, info
    except Exception:
        pass
    newest = None
    for d in CACHE_DIR.iterdir():
        meta = d / "info.json"
        if d.is_dir() and not d.name.startswith(".") and meta.exists():
            try:
                info = json.loads(meta.read_text())
            except Exception:
                continue
            if info.get("version") == CACHE_VERSION and info.get("id") == d.name:
                t = meta.stat().st_mtime
                if newest is None or t > newest[0]:
                    newest = (t, info)
    if newest is None:
        return None, None
    rec = {"id": newest[1]["id"], "made_at": newest[0], "version": CACHE_VERSION}
    try:
        _latest_path().write_text(json.dumps(rec))
    except Exception:
        pass
    return rec, newest[1]


@app.get("/api/latest")
def api_latest():
    """The last dial anyone made, with its age in seconds; coordinates and
    place reduced to what the whole world may know."""
    rec, info = _latest_record()
    if not info:
        raise HTTPException(404, "nothing made yet")
    return {"age_s": round(time.time() - rec["made_at"]), "info": _public_info(info)}


def _timings_path():
    return CACHE_DIR / "timings.json"


def _load_timings():
    try:
        return json.loads(_timings_path().read_text())
    except Exception:
        return []


def stage_estimates():
    """Median seconds per stage over the last ten builds, with defaults for
    a fresh server."""
    est = {"design": 4.0, "dial": 25.0, "roller_1": 6.0, "roller_2": 6.0, "stand": 20.0, "export": 2.0}
    runs = _load_timings()[-10:]
    for st in STAGES:
        vals = [r[st] for r in runs if st in r]
        if vals:
            est[st] = round(statistics.median(vals), 1)
    return est


def _record_timings(marks):
    """marks: list of (stage, t_start); the last stage ends at now."""
    durs = {}
    for i, (st, t0) in enumerate(marks):
        t1 = marks[i + 1][1] if i + 1 < len(marks) else time.time()
        durs[st] = round(t1 - t0, 2)
    runs = _load_timings()[-19:] + [durs]
    try:
        _timings_path().write_text(json.dumps(runs))
    except Exception:
        pass


def _run_job(jid: str, job: dict):
    marks = []

    def progress(stage):
        marks.append((stage, time.time()))
        with _jobs_lock:
            job["stage"] = stage
            job["stage_started"] = time.time()
            job["done_stages"] = [m[0] for m in marks[:-1]]

    with _jobs_lock:
        job["status"] = "running"; job["started"] = time.time()
    result = {}

    def build():
        try:
            result["info"] = generate(job["req"], progress)
        except BaseException as exc:   # noqa: BLE001 - reported to the visitor
            result["error"] = exc

    t = threading.Thread(target=build, name=f"sundial-build-{jid}", daemon=True)
    t.start()
    t.join(BUILD_TIMEOUT_S)
    if t.is_alive():
        # the build thread is left to finish or die on its own; the queue moves on
        log.error("job %s: build still running after %.0f s, giving up on it", jid, BUILD_TIMEOUT_S)
        with _jobs_lock:
            job["status"] = "failed"; job["error"] = "generation failed: the build took too long"
        return
    if "error" in result:
        exc = result["error"]
        log.error("job %s: generation failed: %s", jid, exc, exc_info=(type(exc), exc, exc.__traceback__))
        with _jobs_lock:
            job["status"] = "failed"; job["error"] = f"generation failed: {exc}"
        return
    info = result["info"]
    _record_timings(marks)
    _note_latest(info)
    if job.get("session") or job.get("client"):   # the warm-up dial is not a creation
        _log_creation(job["req"], job.get("session", ""), job.get("client", ""), cached=False)
    with _jobs_lock:
        job["status"] = "done"; job["info"] = info; job["done_stages"] = list(STAGES); job["stage"] = None


def _worker():
    global _worker_thread
    try:
        while True:
            jid = _job_queue.get()
            with _jobs_lock:
                job = _jobs.get(jid)
            if not job:
                continue
            try:
                _run_job(jid, job)
            except BaseException:   # noqa: BLE001 - the worker itself must survive
                log.exception("job %s: worker error", jid)
                with _jobs_lock:
                    job["status"] = "failed"; job["error"] = "generation failed: internal error"
            finally:
                with _jobs_lock:
                    job["finished"] = time.time()
    finally:
        with _jobs_lock:
            _worker_thread = None   # whatever killed the loop, the next job starts a new one


def _ensure_worker():
    global _worker_thread
    with _jobs_lock:
        if _worker_thread is not None and _worker_thread.is_alive():
            return
        _worker_thread = threading.Thread(target=_worker, name="sundial-builder", daemon=True)
        _worker_thread.start()


def _job_view(jid):
    with _jobs_lock:
        job = _jobs.get(jid)
        if not job:
            return None
        target = _jobs.get(job["follows"]) if job.get("follows") else job   # a joiner follows the first job for its dial
        if not target:
            return None
        ahead = 0
        if target["status"] == "queued":
            ahead = sum(1 for j in _jobs.values() if j["status"] == "queued" and j["created"] < target["created"])
            ahead += sum(1 for j in _jobs.values() if j["status"] == "running")
        view = {"job": jid, "status": target["status"], "stage": target.get("stage"), "done_stages": target.get("done_stages", []),
                "ahead": ahead, "stage_elapsed": round(time.time() - target["stage_started"], 1) if target.get("stage_started") else 0.0,
                "error": target.get("error")}
        if target["status"] == "done":
            view["info"] = _personalise(target["info"], job["req"])
        return view


def _prune_jobs():
    now = time.time()
    with _jobs_lock:
        for jid, job in list(_jobs.items()):
            target = _jobs.get(job["follows"]) if job.get("follows") else job
            if target is None or (target.get("finished") and now - target["finished"] > 1800):
                del _jobs[jid]


@app.post("/api/generate")
def api_generate(req: GenerateRequest, request: Request):
    """Start (or find) a build.  Cached results come back at once as
    {"cached": true, "info": ...}; otherwise {"cached": false, "job": id,
    "estimates": {...}} and the job is followed on /api/jobs/{id}."""
    client = _client_addr(request)
    session = request.headers.get("x-sundial-session", "")[:64] if request else ""
    hit = _cached(req)
    if hit:
        if not _allow("generate", session or client, GENERATE_RATE):
            raise HTTPException(429, "too many requests; slow down a little")
        _log_creation(req, session, client, cached=True)
        return {"cached": True, "info": _personalise(hit, req)}
    return _start_job(req, client, session)


def _start_job(req: GenerateRequest, client: str = "", session: str = ""):
    _prune_jobs()
    _ensure_worker()
    key = _cache_key(req)
    with _jobs_lock:
        for jid, job in _jobs.items():   # same dial already queued or building: join it
            if job["status"] in ("queued", "running") and job["key"] == key:
                ajid = uuid.uuid4().hex[:12]
                _jobs[ajid] = {"req": req, "key": key, "status": "follows", "follows": jid, "created": time.time(), "client": client, "session": session}
                return {"cached": False, "job": ajid, "estimates": stage_estimates(), "stages": STAGES}
        pending = [j for j in _jobs.values() if j["status"] in ("queued", "running")]
        if session and sum(1 for j in pending if j.get("session") == session) >= MAX_PER_CLIENT:
            raise HTTPException(429, "you already have dials in the queue; let them finish first")
        if client and sum(1 for j in pending if j.get("client") == client) >= (MAX_PER_ADDRESS if session else MAX_PER_CLIENT):
            raise HTTPException(429, "there are already dials in the queue from your connection; let them finish first")
        if len(pending) >= MAX_QUEUE:
            raise HTTPException(429, "the workshop is full right now; try again in a few minutes")
        jid = uuid.uuid4().hex[:12]
        _jobs[jid] = {"req": req, "key": key, "status": "queued", "created": time.time(), "done_stages": [], "client": client, "session": session}
    _job_queue.put(jid)
    return {"cached": False, "job": jid, "estimates": stage_estimates(), "stages": STAGES}


WARM_UP_REQ = GenerateRequest(lat=48.7758, lon=9.1829, utc_offset_h=1.0, zone_label="CET  UTC+1", summer_label="CEST",
                              place_name="Stuttgart, Germany", tz_name="Europe/Berlin")


def build_seed():
    """Build the opening dial into CACHE_DIR.  The Dockerfile runs this at
    image build time with SUNDIAL_CACHE pointing at the seed folder."""
    _note_latest(generate(WARM_UP_REQ))


def _restore_seed() -> bool:
    """Hosts that sleep wipe their disk, and a warm-up build on every wake
    would make the first visitor queue behind Stuttgart for a minute or
    more; so a fresh server copies the dial built into the image (see
    ``build_seed``) into the cache instead of computing it."""
    try:
        if not (SEED_DIR / "latest.json").exists() or SEED_DIR.resolve() == CACHE_DIR.resolve():
            return False
        copied = False
        for p in SEED_DIR.iterdir():
            dst = CACHE_DIR / p.name
            if p.is_dir() and (p / "info.json").exists() and not dst.exists():
                shutil.copytree(p, dst)
                copied = True
        if copied and not _latest_path().exists():
            shutil.copy(SEED_DIR / "latest.json", _latest_path())
        return copied
    except Exception as e:   # a broken seed is no worse than no seed
        log.warning("seed cache not usable: %s", e)
        return False


def _warm_up():
    """A fresh server has nothing to show; copy the seed dial into the
    cache, or make one, so the first visitor sees a real one (skipped
    under tests and when disabled)."""
    if os.environ.get("SUNDIAL_NO_WARMUP") or "PYTEST_CURRENT_TEST" in os.environ:
        return
    try:
        prune_cache()   # leftovers of builds a restart interrupted
    except Exception:
        pass
    rec, info = _latest_record()
    if not info and _restore_seed():
        rec, info = _latest_record()
    if info:
        return
    req = WARM_UP_REQ
    hit = _cached(req)
    if hit:
        _note_latest(hit)
        return
    threading.Thread(target=lambda: _start_job(req), daemon=True).start()


@app.get("/api/jobs/{jid}")
def api_job(jid: str):
    view = _job_view(jid)
    if not view:
        raise HTTPException(404, "no such job")
    return view


@app.get("/api/jobs/{jid}/events")
async def api_job_events(jid: str):
    """Server-sent events: one JSON status per line whenever it changes,
    a heartbeat every two seconds, and the final status with the info.
    Async, so a waiting stream holds no worker thread."""
    if not _job_view(jid):
        raise HTTPException(404, "no such job")
    with _jobs_lock:
        if _followers.get(jid, 0) >= MAX_FOLLOWERS:
            raise HTTPException(429, "too many open streams for this job; poll /api/jobs/{id} instead")
        _followers[jid] = _followers.get(jid, 0) + 1

    async def stream():
        last = None
        t0 = t_beat = time.time()
        try:
            while True:
                view = _job_view(jid)
                if not view:
                    yield "event: gone\ndata: {}\n\n"
                    return
                if view["status"] not in ("done", "failed") and time.time() - t0 > STREAM_MAX_S:
                    view = {**view, "status": "failed", "error": "generation failed: the build took too long"}
                sig = (view["status"], view["stage"], view["ahead"])
                if sig != last or time.time() - t_beat > 2.0:
                    last = sig; t_beat = time.time()
                    yield "data: " + json.dumps(view) + "\n\n"
                if view["status"] in ("done", "failed"):
                    return
                await asyncio.sleep(0.4)
        finally:
            with _jobs_lock:
                n = _followers.get(jid, 1) - 1
                if n <= 0:
                    _followers.pop(jid, None)
                else:
                    _followers[jid] = n
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


SERVABLE = {"stl": "model/stl", "glb": "model/gltf-binary", "zip": "application/zip"}   # the only files a dial folder hands out


@app.api_route("/api/files/{key}/{name}", methods=["GET", "HEAD"])
def api_file(key: str, name: str, download_name: str = Query("", max_length=200)):
    stem, dot, ext = name.rpartition(".")
    media = SERVABLE.get(ext.lower()) if dot else None
    if not (key.isalnum() and media and re.fullmatch(r"[A-Za-z0-9_]+", stem)):
        raise HTTPException(404)
    path = CACHE_DIR / key / name
    if not path.is_file():
        raise HTTPException(404)
    headers = {"Cache-Control": "public, max-age=31536000, immutable"}   # the key names the content
    if ext.lower() == "glb":
        return FileResponse(path, media_type=media, headers=headers)
    fname = name
    if download_name:
        wanted = re.sub(r"\.(stl|glb|zip)$", "", download_name, flags=re.I)
        fname = (_slug(wanted, 120, underscores=True) or stem) + "." + ext
    return FileResponse(path, media_type=media, filename=fname, headers=headers)


FRONTEND_SUFFIXES = {".html", ".css", ".js", ".mjs", ".json", ".svg", ".png", ".jpg", ".webp", ".ico", ".webmanifest",
                     ".woff", ".woff2", ".txt", ".glb", ".map"}


class FrontendFiles(StaticFiles):
    """web/ keeps notes and build scripts next to the page; only the page's
    own kinds of files are served."""

    async def get_response(self, path: str, scope):
        suffix = Path(path).suffix.lower()
        if suffix and suffix not in FRONTEND_SUFFIXES:
            raise HTTPException(404)
        return await super().get_response(path, scope)


if WEB_DIR.exists():
    app.mount("/", FrontendFiles(directory=str(WEB_DIR), html=True), name="web")
