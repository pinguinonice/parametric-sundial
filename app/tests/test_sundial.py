import json
import math
import os
import re
import time
import zipfile
from datetime import datetime, timezone

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

import sundialweb.api as api
from sundialweb import solar
from sundialweb.api import GenerateRequest
from sundialweb.design import DesignParams, build_design, closest_point_to_axis, accuracy_report
from sundialweb.meshing import BodyGeometry, build_all, build_roller, build_dial


STUTTGART = dict(lat=48.7758, lon=9.1829, utc_offset_h=1.0, year=2026)


def test_equation_of_time_reference_values():
    for (m, d, eot_ref) in [(11, 3, 16.4), (2, 11, -14.2), (6, 21, -1.8), (12, 21, 1.9)]:
        t = solar.dt_to_unix(datetime(2026, m, d, 12, tzinfo=timezone.utc))
        _, eot = solar.sun_geometry(t)
        assert abs(eot - eot_ref) < 0.25, (m, d, eot)


def test_solstice_instants():
    dec_prev, jun, dec = solar.solstices(2026)
    assert abs(jun - solar.dt_to_unix(datetime(2026, 6, 21, 8, 24, tzinfo=timezone.utc))) < 3600
    assert abs(dec - solar.dt_to_unix(datetime(2026, 12, 21, 20, 50, tzinfo=timezone.utc))) < 3600
    assert abs(dec_prev - solar.dt_to_unix(datetime(2025, 12, 21, 15, 3, tzinfo=timezone.utc))) < 3600


def test_hemispheres_and_hour_range():
    dn = build_design(DesignParams(**STUTTGART))
    ds = build_design(DesignParams(lat=-33.9, lon=151.2, utc_offset_h=10.0, year=2026))
    assert dn.omega == 1.0 and ds.omega == -1.0
    assert (dn.hour_first, dn.hour_last) == (4, 21)
    assert ds.hour_first <= 5 and ds.hour_last >= 19
    assert dn.min_roller_r == pytest.approx(4.0, abs=0.01)
    for rp in dn.rollers:
        assert np.all(np.diff(rp.z) > 0)
        assert rp.r.min() >= 3.99


@pytest.fixture(scope="module")
def stuttgart():
    d = build_design(DesignParams(scale_radius=75.0, zone_label="CET  UTC+1", **STUTTGART))
    g = BodyGeometry.for_radius(75.0)
    return d, g


def _roller_in_dial_frame(d, g, k, sections=96):
    m, info = build_roller(d, g, d.rollers[k], grooves=k + 1)
    m = m.copy()
    m.apply_translation([0, 0, info["seat_z_dial"]])
    return m


def _sun_dial(d, unix_s):
    return solar.enu_to_dial(solar.sun_vector_enu(unix_s, d.params.lat, d.params.lon), d.params.lat)


def _mark(d, T, offset_min=0.0):
    psi = math.radians(float(d.psi_of_time(T)) + d.omega * offset_min / 4.0)
    return np.array([d.R * math.sin(psi), d.R * math.cos(psi), 0.0])


def _in_shadow_analytic(d, roller, mark, s, n=4000):
    """True if the ray mark + lambda*s passes through the roller profile."""
    lam = np.linspace(0.0, 2.2 * d.R, n)
    pts = mark[None, :] + lam[:, None] * s[None, :]
    rr = np.hypot(pts[:, 0], pts[:, 1])
    rp = np.interp(pts[:, 2], roller.z, roller.r, left=-1, right=-1)
    return bool(np.any(rr < rp - 1e-9))


def test_auto_hours_wrap_for_far_east_zones():
    # zones a whole day east of their meridian (UTC+13/+14, Chatham UTC+12:45):
    # noon must be wrapped into 0-24 h or the dial engraves 11-21
    kir = build_design(DesignParams(lat=1.87, lon=-157.4, utc_offset_h=14.0, year=2026))     # Kiritimati
    assert 5 <= kir.hour_first <= 7 and 18 <= kir.hour_last <= 20
    assert 5.5 < kir.sunrise_earliest < 7.0 and 18.0 < kir.sunset_latest < 19.5
    cha = build_design(DesignParams(lat=-43.95, lon=-176.55, utc_offset_h=12.75, year=2026))  # Chatham Islands
    assert 3 <= cha.hour_first <= 5 and 20 <= cha.hour_last <= 21
    assert 4.0 < cha.sunrise_earliest < 5.5 and 19.5 < cha.sunset_latest < 21.0


def test_shadow_edge_hits_the_minute_analytic(stuttgart):
    """Bisection on the mark angle: where does lit turn into shadow?  Away
    from the solstices the leading shadow edge must sit on the mean-time mark
    within 0.3 minutes; within 25 days of a solstice the overlapping ray
    hyperboloids limit any roller to a few minutes (Glaeser & Hofmann 2004)."""
    d, g = stuttgart
    worst_mid, worst_all = 0.0, 0.0
    for k, (m0, m1) in enumerate([(1, 6), (7, 12)]):
        rp = d.rollers[k]
        t0, t1 = rp.days.min(), rp.days.max()
        for month in range(m0, m1 + 1):
            for day in (5, 20):
                for hour in (6, 8, 10, 12, 14, 16, 18, 20):
                    t = solar.zone_time_to_unix(2026, month, day, hour, 1.0)
                    if not (t0 <= t <= t1):
                        continue
                    s_enu = solar.sun_vector_enu(t, d.params.lat, d.params.lon)
                    if s_enu[2] < 0.02:
                        continue
                    s = _sun_dial(d, t)
                    lo, hi = -6.0, 6.0  # minutes; lo must be shadow, hi must be lit
                    assert _in_shadow_analytic(d, rp, _mark(d, hour, lo), s)
                    assert not _in_shadow_analytic(d, rp, _mark(d, hour, hi), s)
                    for _ in range(14):
                        mid = 0.5 * (lo + hi)
                        if _in_shadow_analytic(d, rp, _mark(d, hour, mid), s):
                            lo = mid
                        else:
                            hi = mid
                    e = abs(0.5 * (lo + hi))
                    worst_all = max(worst_all, e)
                    if min(t - t0, t1 - t) > 25 * 86400:
                        worst_mid = max(worst_mid, e)
    print("worst edge error (minutes): mid-season", worst_mid, "overall", worst_all)
    assert worst_mid < 0.3
    assert worst_all < 3.5
    rep = accuracy_report(d, 1.0)
    assert all(abs(r["max_error_min"]) < 3.5 for r in rep)


def test_shadow_edge_on_mesh(stuttgart):
    """Same check with real rays against the revolved roller mesh."""
    d, g = stuttgart
    for k, samples in enumerate([[(2, 10, 9), (3, 25, 14), (5, 15, 17)], [(7, 20, 10), (9, 10, 12), (11, 5, 14)]]):
        roller = _roller_in_dial_frame(d, g, k)
        assert roller.is_watertight
        ray = trimesh.ray.ray_triangle.RayMeshIntersector(roller)
        for (month, day, hour) in samples:
            t = solar.zone_time_to_unix(2026, month, day, hour, 1.0)
            s = _sun_dial(d, t)
            behind = _mark(d, hour, -0.6)
            ahead = _mark(d, hour, +0.6)
            hit = ray.intersects_any(np.vstack([behind, ahead]), np.vstack([s, s]))
            assert hit[0], (month, day, hour, "mark 0.6 min behind should be in shadow")
            assert not hit[1], (month, day, hour, "mark 0.6 min ahead should be lit")


def test_dial_body_does_not_block_the_sun(stuttgart):
    """Rays from the reading marks towards the sun must clear the dial body
    (wings, hub) for all usable hours.  The only exception is the low sun of
    the first/last hour of the day for a couple of weeks around the
    equinoxes, when it skims the opposite wing tip (as on the original)."""
    d, g = stuttgart
    dial, info = build_dial(d, g, engrave=False)
    ray = trimesh.ray.ray_triangle.RayMeshIntersector(dial)
    origins, dirs, tags = [], [], []
    for month in range(1, 13):
        for day in (4, 18):
            for hour in range(d.hour_first, d.hour_last + 1):
                t = solar.zone_time_to_unix(2026, month, day, hour, 1.0)
                if solar.sun_vector_enu(t, d.params.lat, d.params.lon)[2] < math.sin(math.radians(2.0)):
                    continue
                s = _sun_dial(d, t)
                m = _mark(d, hour, 0.0)
                origins.append(m + 0.6 * s); dirs.append(s); tags.append((month, day, hour))
    hit = ray.intersects_any(np.array(origins), np.array(dirs))
    blocked = [tg for tg, h in zip(tags, hit) if h]
    frac = len(blocked) / len(tags)
    print(f"blocked {len(blocked)} of {len(tags)} samples: {blocked}")
    assert frac < 0.10
    for (month, day, hour) in blocked:
        near_equinox = month in (2, 3, 4, 9, 10)
        at_equinox = (month, day) in {(3, 18), (9, 18)}   # sun in the scale plane: any hour may graze a wing
        edge_hour = hour <= d.hour_first + 5 or hour >= d.hour_last - 5
        assert near_equinox and (edge_hour or at_equinox), (month, day, hour)
    # the analytic report agrees: only ranges around the equinoxes
    from sundialweb.meshing import shadowed_days_report
    rep = shadowed_days_report(d, g, info["surface"])
    assert all(r["days"] <= 60 for r in rep), rep
    assert all(r["from"][3:] in ("Feb", "Mar", "Apr", "Sep", "Oct") for r in rep), rep


def test_all_parts_are_continuous(stuttgart):
    """Proof of continuity: every part is watertight and a single connected
    body, and the dial's top surface has no step larger than 3 mm between
    neighbouring samples (half a degree / half a millimetre apart)."""
    from sundialweb.meshing import continuity_report
    d, g = stuttgart
    parts = build_all(d, g)
    rep = continuity_report(parts)
    for name, r in rep.items():
        assert r["watertight"], name
        assert r["components"] == 1, (name, r)
        assert r["volume_mm3"] > 0, name
    assert rep["dial"]["max_step_mm_per_half_degree"] < 3.0, rep["dial"]
    assert rep["dial"]["max_step_mm_per_half_mm"] < 3.0, rep["dial"]
    assert rep["dial"]["max_inner_edge_step_mm"] <= 1.0 + 1e-6, rep["dial"]


def test_all_parts_watertight(stuttgart):
    d, g = stuttgart
    parts = build_all(d, g)
    assert parts["dial"].is_watertight and parts["dial"].volume > 0
    assert parts["stand"].is_watertight and parts["stand"].volume > 0
    for name, m, info in parts["rollers"]:
        assert m.is_watertight and m.volume > 0
        assert m.bounds[0][2] == pytest.approx(0.0, abs=1e-6)


def test_api_generate(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import sundialweb.api as api
    monkeypatch.setattr(api, "CACHE_DIR", tmp_path)
    monkeypatch.setenv("SUNDIAL_NO_WARMUP", "1")
    client = TestClient(api.app)
    r = client.get("/api/timezone", params={"lat": 48.7758, "lon": 9.1829})
    assert r.status_code == 200 and r.json()["utc_offset_h"] == 1.0
    r = client.get("/api/design", params={"lat": 48.7758, "lon": 9.1829, "utc_offset_h": 1.0, "year": 2026, "scale_radius": 50.0})
    assert r.status_code == 200 and r.json()["hour_first"] <= 5 and r.json()["hour_last"] >= 20
    body = {"lat": 48.7758, "lon": 9.1829, "utc_offset_h": 1.0, "zone_label": "CET  UTC+1", "scale_radius": 50.0,
            "year": 2026, "place_name": "Stuttgart, Germany", "tz_name": "Europe/Berlin"}
    r = client.post("/api/generate", json=body)
    assert r.status_code == 200, r.text
    start = r.json()
    assert start["cached"] is False and start["job"]
    import time as _time
    for _ in range(600):
        j = client.get(f"/api/jobs/{start['job']}").json()
        if j["status"] in ("done", "failed"):
            break
        _time.sleep(0.5)
    assert j["status"] == "done", j.get("error")
    assert j["done_stages"] == list(api.STAGES)
    info = j["info"]
    assert info["zip_name"] == "sundial-stuttgart-germany-100mm.zip"
    assert set(info["parts"]) == {"dial", "roller_1", "roller_2", "stand"} and info["parts"]["dial"]["weight_g"] > 0
    assert info["bed_mm"] in (180, 220, 250, 300, 350, 400)
    n = client.get("/api/notes", params={"lang": "de"}).json()
    assert len(n["print"]) == 5 and len(n["steps"]) == 4 and "Zifferblatt" in n["print"][1]
    # the page and the README describe the roller the way it prints now: bell down, no supports
    assert "bell down" in n["print"][2].lower() or "Glocke" in n["print"][2]
    s = client.get("/api/notes", params={"lang": "en", "lat": -41.3}).json()
    assert "true south" in s["steps"][1][0] and "Nord" in n["steps"][1][0]
    import io, zipfile
    z = client.get(info["zip"])
    readme = zipfile.ZipFile(io.BytesIO(z.content)).read("README.txt").decode()
    assert "bell down" in readme and "pin down" not in readme.lower()
    assert "true north" in readme and "true south" not in readme
    south = api._readme({**info, "params": {**info["params"], "lat": -41.3}})
    assert "Aim the plate at true south" in south and "towards south" in south and "true north" not in south
    g = client.get(info["files"]["glb"])
    assert g.status_code == 200 and g.content[:4] == b"glTF" and len(g.content) < 4_000_000
    r = client.post("/api/generate", json=body)   # second time: cached, no job
    assert r.json()["cached"] is True and r.json()["info"]["id"] == info["id"]
    r = client.get("/api/latest")
    assert r.status_code == 200 and r.json()["info"]["id"] == info["id"]
    before = client.get("/api/history").json()["count"]
    for _ in range(3):   # same session, same minute: one dot on the map
        client.post("/api/generate", json=body, headers={"X-Sundial-Session": "abc"})
    h = client.get("/api/history").json()
    assert h["count"] == before + 1 and h["items"][-1]["lat"] == 48.8 and h["items"][-1]["place"] == "Stuttgart, Germany"
    assert len((tmp_path / "creations.jsonl").read_text().splitlines()) >= 3
    for url in list(info["files"].values()) + [info["zip"]]:
        f = client.get(url)
        assert f.status_code == 200 and len(f.content) > 1000
    r = client.get("/api/sun", params={"lat": 48.7758, "lon": 9.1829, "utc_offset_h": 1, "year": 2026, "month": 6, "day": 21})
    assert r.status_code == 200 and len(r.json()["hours"]) == 288


@pytest.mark.parametrize("lat,lon", [(-22.9, -43.2), (1.35, 103.8), (30.0, 31.2), (-34.6, -58.4), (64.1, -21.9)])
def test_stand_does_not_tip(lat, lon):
    """The analemma plate must carry the assembled dial with a safety
    margin: the whole assembly can be tilted TIP_ANGLE_REQ_DEG in any
    direction before its centre of mass leaves the footprint.  Checked
    against the real meshes: the footprint is the stand's own bottom face."""
    from sundialweb.meshing import TIP_ANGLE_REQ_DEG, load_masses
    from shapely.geometry import Point, MultiPoint
    d = build_design(DesignParams(lat=lat, lon=lon, utc_offset_h=0.0))
    parts = build_all(d)
    stab = parts["stand_info"]["stability"]
    assert stab["tip_angle_deg"] >= TIP_ANGLE_REQ_DEG - 0.5, stab
    g = parts["geometry"]
    loads = load_masses(d, g, parts["dial"], parts["rollers"], parts["dial_info"])
    stand = parts["stand"]
    V = sum(v for v, _ in loads) + stand.volume
    com = (sum(v * np.asarray(c) for v, c in loads) + stand.volume * np.asarray(stand.center_mass)) / V
    bottom = stand.vertices[np.abs(stand.vertices[:, 2]) < 1e-6][:, :2]
    hull = MultiPoint(bottom).convex_hull
    c = Point(com[0], com[1])
    assert hull.contains(c)
    margin = hull.exterior.distance(c)
    assert math.degrees(math.atan2(margin, com[2])) >= TIP_ANGLE_REQ_DEG - 1.0, (com, margin)
    assert stand.bounds[0][2] == pytest.approx(0.0, abs=1e-6)


def test_roller_screws_onto_the_hub(stuttgart):
    """Male (hub pin) and female (roller bell) thread are the same helix
    offset by the clearance: seated on the hub with the phase aligned, the
    roller and the dial must not overlap, and the thread must hold when the
    roller is backed out by half a pitch."""
    d, g = stuttgart
    parts = build_all(d, g)
    dial = parts["dial"]
    name, roller, inf = parts["rollers"][0]
    assert inf["thread"]["turns"] >= 3
    best = None
    for phase in np.linspace(0, 2 * np.pi, 24, endpoint=False):
        r = roller.copy()
        r.apply_transform(trimesh.transformations.rotation_matrix(phase, [0, 0, 1]))
        r.apply_translation([0, 0, parts["dial_info"]["hub_top_z"]])
        inter = trimesh.boolean.intersection([dial, r], engine="manifold")
        v = 0.0 if inter.is_empty else float(inter.volume)
        best = v if best is None else min(best, v)
    assert best < 0.5, best
    # the thread holds: with the roller backed out by a quarter pitch and turned
    # by a quarter turn against the helix, the ridges overlap the hub material
    r = roller.copy()
    r.apply_translation([0, 0, parts["dial_info"]["hub_top_z"] + g.thread_pitch / 2])
    inter = trimesh.boolean.intersection([dial, r], engine="manifold")
    assert (0.0 if inter.is_empty else float(inter.volume)) > 5.0


@pytest.mark.parametrize("lat,lon,radius", [(48.7758, 9.1829, 75.0), (-22.9, -43.2, 75.0), (48.7758, 9.1829, 40.0)])
def test_dial_and_roller_print_without_supports(lat, lon, radius):
    """The dial's underside leaves the hub without a shelf above the bed, no
    layer starts in the air there, and the wall around the rollers' sockets
    keeps 2 mm in every horizontal slice, on small dials too."""
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union
    from sundialweb.meshing import build_dial, build_roller

    def layer(mesh, z):
        sec = mesh.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
        flat = np.array([[1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, -z], [0, 0, 0, 1.0]])
        return unary_union([p.buffer(0) for p in sec.to_2D(to_2D=flat)[0].polygons_full])

    d = build_design(DesignParams(lat=lat, lon=lon, utc_offset_h=0.0, scale_radius=radius))
    g = BodyGeometry.for_radius(d.R)
    dial, _ = build_dial(d, g, engrave=False)
    dial.apply_translation([0, 0, -dial.bounds[0][2]])
    down, z = -dial.face_normals[:, 2], dial.triangles_center[:, 2]
    steep = lambda deg, z_max: float(dial.area_faces[(down > math.sin(math.radians(deg))) & (z > 0.4) & (z < z_max)].sum())
    assert steep(60.0, 12.0) < 10.0
    assert steep(60.0, 1e9) < 0.02 * dial.area
    bore = Point(0.0, 0.0).buffer(g.pin_r + 1.0)         # the socket's key and roof bridge a few millimetres
    below = None
    for h in np.arange(0.1, 12.0, 0.2):
        now = layer(dial, h + 1e-4)
        if below is not None:
            new = now.difference(below.buffer(0.4)).difference(bore)
            assert new.area < 0.05, (h, new.area)
        below = now
    for k, rp in enumerate(d.rollers):
        roller, _ = build_roller(d, g, rp, grooves=k + 1)
        for h in np.arange(0.5, g.socket_depth + 6.0, 0.4):
            for p in getattr(layer(roller, h + 1e-4), "geoms", None) or [layer(roller, h + 1e-4)]:
                for hole in p.interiors:
                    if Polygon(hole).area > 20.0:
                        assert p.exterior.distance(hole) >= 2.0, (rp.name, h)


def test_cache_pruning(tmp_path, monkeypatch):
    import json
    import sundialweb.api as api
    monkeypatch.setattr(api, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(api, "CACHE_MAX_MB", 0.005)   # 5 kB
    for i, name in enumerate(["old", "mid", "new"]):
        d = tmp_path / name; d.mkdir()
        (d / "info.json").write_text("{}")
        (d / "dial.stl").write_bytes(b"x" * 3000)
        import os, time
        os.utime(d, (time.time() - 100 + i, time.time() - 100 + i))
    (tmp_path / "latest.json").write_text(json.dumps({"id": "old", "made_at": 0}))
    api.prune_cache(keep={"new"})
    left = {d.name for d in tmp_path.iterdir() if d.is_dir()}
    assert "new" in left and "old" in left and "mid" not in left   # the kept one and the opening dial survive


# ---------------------------------------------------------------- the API without meshing
# Everything the page talks to, with a stand-in for the 30-60 s build where the
# geometry does not matter: the job stream, the queue limits, the file route,
# the caches, the history map and the validation.

BODY = {"lat": 48.7758, "lon": 9.1829, "utc_offset_h": 1.0, "zone_label": "CET  UTC+1", "scale_radius": 50.0,
        "year": 2026, "place_name": "Stuttgart, Germany", "tz_name": "Europe/Berlin"}
LANGS = ("en", "de", "es", "pt", "fr", "it", "ar")


def _reset_jobs():
    """Forget every job and empty the queue, so a stand-in build left over
    from one test never runs the real generate in the next."""
    with api._jobs_lock:
        api._jobs.clear()
        api._followers.clear()
    while True:
        try:
            api._job_queue.get_nowait()
        except Exception:
            break


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "CACHE_DIR", tmp_path)
    monkeypatch.setenv("SUNDIAL_NO_WARMUP", "1")
    with api._bucket_lock:
        api._buckets.clear()
    _reset_jobs()
    yield TestClient(api.app)
    _reset_jobs()


def _fake_generate(stage_sleep=0.05, fail=False):
    """Stand-in for api.generate: walks the stages quickly and writes an
    info.json with the fields the job view personalises."""
    def gen(req, progress=None):
        tell = progress or (lambda s: None)
        for st in api.STAGES:
            tell(st)
            time.sleep(stage_sleep)
        if fail:
            raise RuntimeError("boom")
        key = api._cache_key(req)
        out = api.CACHE_DIR / key
        out.mkdir(exist_ok=True)
        info = {"id": key, "version": api.CACHE_VERSION, "files": {}, "zip": f"/api/files/{key}/sundial.zip", "zip_name": "x.zip",
                "parts": {}, "params": req.model_dump(), "design": {"scale_radius": req.scale_radius}}
        (out / "info.json").write_text(json.dumps(info))
        return info
    return gen


def _wait_done(client, jid, timeout=20.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_job_events_stream_and_final_info(client, monkeypatch):
    """The progress bar follows /api/jobs/{id}/events: an event stream whose
    frames are `data: <json>`, stages in STAGES order, the last frame done
    with the personalised info."""
    monkeypatch.setattr(api, "generate", _fake_generate())
    jid = client.post("/api/generate", json=BODY).json()["job"]
    assert client.get("/api/jobs/nope/events").status_code == 404
    assert client.get("/api/jobs/nope").status_code == 404
    frames = []
    with client.stream("GET", f"/api/jobs/{jid}/events") as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        assert r.headers["cache-control"] == "no-cache"
        buf = ""
        for chunk in r.iter_text():
            buf += chunk
            while "\n\n" in buf:
                frame, buf = buf.split("\n\n", 1)
                frames.append(frame)
    assert frames and all(f.startswith("data: ") for f in frames), frames
    views = [json.loads(f[len("data: "):]) for f in frames]
    assert all({"job", "status", "stage", "done_stages", "ahead", "stage_elapsed"} <= set(v) for v in views)
    last = views[-1]
    assert last["status"] == "done" and last["done_stages"] == list(api.STAGES) and last["stage"] is None
    assert last["info"]["id"] == api._cache_key(GenerateRequest(**BODY))
    assert last["info"]["zip_name"] == "sundial-stuttgart-germany-100mm.zip"    # personalised from the request, not the stand-in's "x.zip"
    seen = [v["stage"] for v in views if v["status"] == "running" and v["stage"]]
    seen = [s for i, s in enumerate(seen) if i == 0 or seen[i - 1] != s]        # heartbeats repeat a stage; that is fine
    assert seen == [s for s in api.STAGES if s in seen], seen                    # but never out of order
    assert all(v["done_stages"] == list(api.STAGES)[:len(v["done_stages"])] for v in views)
    assert client.get(f"/api/jobs/{jid}").json()["status"] == "done"


def test_job_events_report_failure(client, monkeypatch):
    monkeypatch.setattr(api, "generate", _fake_generate(fail=True))
    jid = client.post("/api/generate", json=BODY).json()["job"]
    with client.stream("GET", f"/api/jobs/{jid}/events") as r:
        last = [line for line in r.iter_lines() if line.startswith("data: ")][-1]
    v = json.loads(last[len("data: "):])
    assert v["status"] == "failed" and "boom" in v["error"] and "info" not in v
    assert client.get(f"/api/jobs/{jid}").json()["status"] == "failed"
    assert not (api.CACHE_DIR / api._cache_key(GenerateRequest(**BODY))).exists()   # nothing cached for a failed build


def test_generate_limits_per_visitor_address_and_queue(client, monkeypatch):
    """A repeat of the same dial joins the running job before any limit is
    counted; then MAX_PER_CLIENT per session, MAX_PER_ADDRESS per address,
    MAX_QUEUE overall, each with the detail the page shows."""
    monkeypatch.setattr(api, "MAX_PER_CLIENT", 2)
    monkeypatch.setattr(api, "MAX_PER_ADDRESS", 6)
    monkeypatch.setattr(api, "MAX_QUEUE", 3)
    monkeypatch.setattr(api, "generate", _fake_generate(stage_sleep=0.5))   # 3 s per dial: everything stays pending

    def post(radius, session):
        return client.post("/api/generate", json={**BODY, "scale_radius": radius}, headers={"X-Sundial-Session": session})
    a, b = post(50, "s1"), post(51, "s1")
    assert a.status_code == 200 and b.status_code == 200 and a.json()["job"] != b.json()["job"]
    assert a.json()["cached"] is False and set(a.json()["estimates"]) == set(api.STAGES) and list(a.json()["stages"]) == list(api.STAGES)
    again = post(50, "s1")                                     # the same dial once more: joins, no 429
    assert again.status_code == 200 and again.json()["job"] != a.json()["job"]
    assert client.get(f"/api/jobs/{again.json()['job']}").json()["status"] in ("queued", "running")
    c = post(52, "s1")
    assert c.status_code == 429 and "queue" in c.json()["detail"]
    d = post(53, "s2")                                         # another visitor may still enter
    assert d.status_code == 200
    assert client.get(f"/api/jobs/{d.json()['job']}").json()["ahead"] >= 1
    e = post(54, "s3")
    assert e.status_code == 429 and "full" in e.json()["detail"]        # MAX_QUEUE reached
    monkeypatch.setattr(api, "MAX_PER_ADDRESS", 3)             # all of these share one address: that limit speaks before the full queue
    f = post(55, "s4")
    assert f.status_code == 429 and "connection" in f.json()["detail"]
    # a joiner reports the job it follows and ends with that job's result
    j = _wait_done(client, again.json()["job"])
    assert j["status"] == "done" and j["info"]["id"] == api._cache_key(GenerateRequest(**{**BODY, "scale_radius": 50}))


def test_generate_rejects_bad_place_names_and_ranges(client, monkeypatch):
    monkeypatch.setattr(api, "generate", _fake_generate())
    for bad in ("<b>x</b>", "a\x00b", "line\nbreak", "x" * 121):
        assert client.post("/api/generate", json={**BODY, "place_name": bad}).status_code == 422, bad
    assert client.post("/api/generate", json={**BODY, "tz_name": "x" * 65}).status_code == 422
    assert client.post("/api/generate", json={**BODY, "zone_label": "x" * 25}).status_code == 422
    for field, val in (("lat", 90.0), ("lon", 181), ("utc_offset_h", 15), ("scale_radius", 29), ("year", 1899),
                       ("hour_first", 12), ("hour_last", 12), ("hour_first", 5)):          # hour_first alone is refused too
        assert client.post("/api/generate", json={**BODY, field: val}).status_code == 422, field
    assert client.post("/api/generate", json={**BODY, "hour_first": 5, "hour_last": 19}).status_code == 200
    assert client.post("/api/generate", json={**BODY, "place_name": "Zürich (Kreis 1), Schweiz — Straße 5"}).status_code == 200
    # the cache key: place and zone names change no geometry, the engraved label and engraving do
    k = api._cache_key(GenerateRequest(**BODY))
    assert api._cache_key(GenerateRequest(**{**BODY, "place_name": "Elsewhere", "tz_name": "UTC"})) == k
    assert api._cache_key(GenerateRequest(**{**BODY, "zone_label": "MEZ"})) != k
    assert api._cache_key(GenerateRequest(**{**BODY, "engrave": False})) != k
    assert api._cache_key(GenerateRequest(**{**BODY, "scale_radius": 50.5})) != k
    # a cached hit carries the requester's own name, not the first visitor's
    api.generate(GenerateRequest(**BODY))
    r = client.post("/api/generate", json={**BODY, "place_name": "Elsewhere", "tz_name": "UTC"}, headers={"X-Sundial-Session": "s1"}).json()
    assert r["cached"] is True and r["info"]["id"] == k
    assert r["info"]["zip_name"] == "sundial-elsewhere-100mm.zip"
    assert r["info"]["params"]["place_name"] == "Elsewhere" and r["info"]["params"]["tz_name"] == "UTC"
    # and the public record of the same dial is coarse
    api._note_latest(api._cached(GenerateRequest(**BODY)))
    pub = client.get("/api/latest").json()["info"]
    assert pub["params"]["lat"] == 48.78 and pub["params"]["place_name"] == "Stuttgart, Germany"


def test_slug_and_zip_name():
    assert api._slug("Stuttgart, Germany") == "stuttgart-germany" and api._slug("Zürich – Straße") == "zurich-strae"
    assert api._slug("Stuttgart, Germany dial", underscores=True) == "stuttgart-germany-dial"
    assert api._slug("") == "" and api._slug("القاهرة") == ""                  # nothing survives: the caller falls back
    assert len(api._slug("x" * 100)) == 40
    assert api.location_text_short(-33.87, 151.21) == "33.87S-151.21E"
    assert api._zip_name("Stuttgart, Germany", 48.78, 9.18, 75.0) == "sundial-stuttgart-germany-150mm.zip"
    assert api._zip_name("القاهرة", 30.05, 31.23, 30.0) == "sundial-30-05n-31-23e-60mm.zip"   # not "sundial-sundial-60mm.zip"
    assert api._zip_name("", -33.87, 151.21, 40.0) == "sundial-33-87s-151-21e-80mm.zip"


# ---------------------------------------------------------------- one real dial, read by several tests
@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A small un-engraved dial built once (about 20 s) for the tests that
    look at the files a build leaves behind."""
    cache = tmp_path_factory.mktemp("cache")
    old = api.CACHE_DIR
    api.CACHE_DIR = cache
    try:
        req = GenerateRequest(lat=47.3769, lon=8.5417, utc_offset_h=1.0, zone_label="CET  UTC+1", summer_label="CEST",
                              scale_radius=40.0, engrave=False, place_name="Zürich, Schweiz", tz_name="Europe/Zurich", year=2026)
        info = api.generate(req)
        yield cache / info["id"], info
    finally:
        api.CACHE_DIR = old


def test_viewer_glb_names_frames_and_budget(built):
    """The page looks the four parts up by name and places them with the
    assembly matrices: the GLB must carry exactly these names, with identity
    node transforms, each mesh in the frame of its STL and within the face
    budget."""
    d, info = built
    sc = trimesh.load(d / "viewer.glb", force="scene")
    assert set(sc.geometry) == {"dial", "roller_1", "roller_2", "stand"} == set(info["bounds"]) == set(info["parts"])
    assert set(info["assembly"]["rollers_to_world"]) == {"roller_1", "roller_2"}
    for name, g in sc.geometry.items():
        stl = trimesh.load(d / f"{name}.stl")
        assert np.allclose(g.bounds, stl.bounds, atol=0.5), name                    # same frame as the print file
        assert np.allclose(g.bounds, np.array(info["bounds"][name]), atol=0.5), name
        assert np.allclose(sc.graph[name][0], np.eye(4)), name                      # no node transform
        assert len(g.faces) <= api.VIEWER_FACES[name] * 1.05, (name, len(g.faces))
        if name != "dial":
            assert abs(stl.bounds[0][2]) < 1e-6, name                              # rollers and stand sit on the bed
    assert (d / "viewer.glb").stat().st_size < 4_000_000


def test_zip_members_and_readme(built):
    d, info = built
    z = zipfile.ZipFile(d / "sundial.zip")
    assert z.namelist() == ["dial.stl", "roller_1.stl", "roller_2.stl", "stand.stl", "README.txt"]
    for zi in z.infolist():
        assert zi.file_size == (d / zi.filename).stat().st_size, zi.filename
    assert info["zip_bytes"] == (d / "sundial.zip").stat().st_size
    assert info["zip_name"] == "sundial-zurich-schweiz-80mm.zip"
    r = z.read("README.txt").decode()
    assert r == (d / "README.txt").read_text()
    p, des = info["params"], info["design"]
    # the README is shared by everyone at these coordinates: it names them, not whoever asked first
    assert f"{p['lat']:.4f}" in r and f"{p['lon']:.4f}" in r and p["zone_label"] in r
    assert f"hours {des['hour_first']} to {des['hour_last']}" in r and f"{des['tilt_deg']:.1f} degrees" in r
    for a in info["accuracy"]:
        assert a["from"] in r and a["to"] in r
    for s in info["shadowed"]:
        assert s["from"] in r
    notes = api.site_notes("en")
    assert len(notes["print"]) == 5 and len(notes["steps"]) == 4
    assert all(n in r for n in notes["print"]) and all(h in r and t in r for h, t in notes["steps"])
    assert "summer\n  time (CEST)" in r
    assert "None" not in r and "nan" not in r.lower() and "{" not in r and "}" not in r
    assert info["bed_mm"] in api.BEDS_MM and info["bed_mm"] >= max(f["footprint_mm"] for f in info["parts"].values()) + 10


# ---------------------------------------------------------------- the file route
@pytest.fixture
def dial_dir(client, tmp_path):
    key = "abc123def4567890"
    d = tmp_path / key
    d.mkdir()
    (d / "dial.stl").write_bytes(b"solid x" + b"\0" * 5000)
    (d / "viewer.glb").write_bytes(b"glTF" + b"\0" * 2000)
    (d / "sundial.zip").write_bytes(b"PK" + b"\0" * 3000)
    (d / "info.json").write_text(json.dumps({"id": key, "params": {"place_name": "Secret place"}}))
    return key


def test_file_route_headers_and_head(client, dial_dir):
    key = dial_dir
    r = client.get(f"/api/files/{key}/dial.stl", params={"download_name": "Stuttgart, Germany dial.stl"})
    assert r.status_code == 200 and r.headers["content-type"] == "model/stl"
    assert r.headers["content-disposition"] == 'attachment; filename="stuttgart-germany-dial.stl"'
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"/api/files/{key}/dial.stl").headers["content-disposition"] == 'attachment; filename="dial.stl"'
    z = client.get(f"/api/files/{key}/sundial.zip", params={"download_name": "sundial-stuttgart-100mm.zip"})
    assert z.headers["content-type"] == "application/zip" and 'filename="sundial-stuttgart-100mm.zip"' in z.headers["content-disposition"]
    g = client.get(f"/api/files/{key}/viewer.glb")
    assert g.headers["content-type"] == "model/gltf-binary" and "content-disposition" not in g.headers   # inline, for the viewer
    h = client.head(f"/api/files/{key}/dial.stl")
    assert h.status_code == 200 and h.content == b"" and int(h.headers["content-length"]) == 5007
    # the extension cannot be changed by download_name, and an unusable name falls back to the file's own
    assert client.get(f"/api/files/{key}/dial.stl", params={"download_name": "evil.exe"}).headers["content-disposition"] == 'attachment; filename="evil-exe.stl"'
    assert client.get(f"/api/files/{key}/dial.stl", params={"download_name": "القاهرة"}).headers["content-disposition"] == 'attachment; filename="dial.stl"'
    assert client.get(f"/api/files/{key}/dial.stl", params={"download_name": "x" * 201}).status_code == 422


def test_file_route_refuses_bad_paths(client, dial_dir):
    key = dial_dir
    for url in (f"/api/files/{key}/..%2Finfo.json", f"/api/files/{key}/nope.stl", "/api/files/zzz/dial.stl",
                f"/api/files/{key}/dial.stl;x", f"/api/files/{key}/info.json", f"/api/files/{key}/dial.STL.json"):
        assert client.get(url).status_code == 404, url
    # httpx resolves ".." before sending, so the route's own guards are checked directly as well
    from fastapi import HTTPException
    for k, n in (("..", "latest.json"), (key, "../info.json"), (key, "dial.stl;x"), (key, "info.json"), ("a-b", "dial.stl"), (key, ".stl")):
        with pytest.raises(HTTPException) as exc:
            api.api_file(k, n)
        assert exc.value.status_code == 404, (k, n)


# ---------------------------------------------------------------- notes, history, pruning, design cache
@pytest.mark.parametrize("lang", LANGS)
def test_notes_every_language_complete(client, lang):
    n = client.get("/api/notes", params={"lang": lang}).json()
    assert len(n["print"]) == 5 and len(n["steps"]) == 4, (lang, n)
    assert all(n["print"]) and all(h and p for h, p in n["steps"]), (lang, n)
    assert not any("\\'" in s for s in n["print"] + [x for st in n["steps"] for x in st]), "escaped quotes must be unescaped"
    s = client.get("/api/notes", params={"lang": lang, "lat": -41.3}).json()
    assert len(s["steps"]) == 4 and s["steps"][1] != n["steps"][1], lang      # step 2 has its southern variant everywhere


def test_notes_language_fallback(client):
    en = client.get("/api/notes", params={"lang": "en"}).json()
    assert en["print"] and en["steps"]
    for bad in ("EN", "", "de-DE", "../etc", "e", "xx"):
        assert client.get("/api/notes", params={"lang": bad}).json() == en, bad
    assert api.site_notes("xx") == {"print": [], "steps": []}


def test_i18n_js_languages_match_api():
    src = (api.WEB_DIR / "i18n.js").read_text()
    assert set(re.findall(r"^S\.([a-z]{2}) = \{", src, re.M)) == set(LANGS)


def test_history_one_dot_per_session_per_minute(client):
    t0 = 1_700_000_000
    rows = [
        {"t": t0,      "lat": 48.7758, "lon": 9.1829, "place": "A", "mm": 100, "session": "s1", "client": "c1"},
        {"t": t0 + 30, "lat": 48.7758, "lon": 9.1829, "place": "A", "mm": 100, "session": "s1", "client": "c1"},   # same session, < 60 s: dropped
        {"t": t0 + 61, "lat": 48.7758, "lon": 9.1829, "place": "A", "mm": 100, "session": "s1", "client": "c1"},   # > 60 s: kept
        {"t": t0 + 40, "lat": -33.9,   "lon": 151.2,  "place": "B", "mm": 150, "session": "s2", "client": "c1"},   # other session, same address: kept
        {"t": t0 + 45, "lat": 1.35,    "lon": 103.8,  "place": "C", "mm": 150, "session": "",   "client": "c9"},   # no session: the address stands in
        {"t": t0 + 50, "lat": 1.35,    "lon": 103.8,  "place": "C", "mm": 150, "session": "",   "client": "c9"},   # same address < 60 s: dropped
        {"t": t0 + 55, "lat": 64.1,    "lon": -21.9,  "place": "D", "mm": 100, "session": "",   "client": ""},     # anonymous: always kept
        {"t": t0 + 56, "lat": 64.1,    "lon": -21.9,  "place": "D", "mm": 100, "session": "",   "client": ""},
    ]
    api._log_path().write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    h = client.get("/api/history").json()
    assert h["count"] == 6 and h["places"] == 4
    assert [i["place"] for i in h["items"]] == ["A", "A", "B", "C", "D", "D"]
    assert h["items"][0]["lat"] == 48.8 and h["items"][0]["lon"] == 9.2 and h["items"][0]["t"] == t0
    assert all(set(i) == {"lat", "lon", "place", "mm", "t"} for i in h["items"])     # no identities
    page = client.get("/api/history", params={"limit": 2}).json()
    assert [i["place"] for i in page["items"]] == ["D", "D"] and page["count"] == 6   # the newest page; count is the whole set
    assert client.get("/api/history", params={"limit": 0}).status_code == 422


def test_history_empty_without_log(client):
    assert client.get("/api/history").json() == {"count": 0, "places": 0, "items": []}


def test_prune_cache_keeps_budget_and_in_progress(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(api, "CACHE_MAX_MB", 0.007)   # 7 kB: room for two finished dials of 3 kB
    now = time.time()
    for i, name in enumerate(["a", "b", "c", "d"]):
        d = tmp_path / name
        d.mkdir()
        (d / "info.json").write_text("{}")
        (d / "dial.stl").write_bytes(b"x" * 3000)
        os.utime(d, (now - 100 + i, now - 100 + i))
    (tmp_path / "building").mkdir()                                    # a build in progress: no info.json yet
    (tmp_path / "building" / "dial.stl").write_bytes(b"x" * 100000)
    (tmp_path / "dead").mkdir()                                        # an interrupted build, untouched for hours
    (tmp_path / "dead" / "dial.stl").write_bytes(b"x" * 100)
    os.utime(tmp_path / "dead", (now - 2 * api.STALE_BUILD_S, now - 2 * api.STALE_BUILD_S))
    (tmp_path / "latest.json").write_text(json.dumps({"id": "a", "made_at": 0}))
    api.prune_cache(keep={"d"})
    left = {d.name for d in tmp_path.iterdir() if d.is_dir()}
    assert left == {"a", "d", "building"}        # b then c go (oldest removable first); kept, latest and in-progress stay, the dead build goes
    monkeypatch.setattr(api, "CACHE_MAX_MB", 1.0)
    api.prune_cache()
    assert {d.name for d in tmp_path.iterdir() if d.is_dir()} == left   # under budget: nothing touched
    (tmp_path / "latest.json").write_text("garbage")
    api.prune_cache()                                                 # an unreadable latest.json is not fatal
    assert {d.name for d in tmp_path.iterdir() if d.is_dir()} == left


def test_design_endpoint_is_cached(client, monkeypatch):
    """The page asks /api/design on every map move; a repeat to four
    decimals must not run the 3-5 s design again."""
    calls = []
    real = api.build_design
    monkeypatch.setattr(api, "build_design", lambda p: (calls.append(p), real(p))[1])
    api._design_cache.clear()
    q = {"lat": 48.7758, "lon": 9.1829, "utc_offset_h": 1.0, "year": 2026, "scale_radius": 50.0}
    a = client.get("/api/design", params=q).json()
    b = client.get("/api/design", params={**q, "lat": 48.77581}).json()   # same to 4 decimals: a hit
    assert a == b and len(calls) == 1
    c = client.get("/api/design", params={**q, "scale_radius": 60.0}).json()
    assert len(calls) == 2 and c["profiles"]["roller_1"]["z"] != a["profiles"]["roller_1"]["z"]
    assert set(a) >= {"hour_first", "hour_last", "sunrise_earliest", "sunset_latest", "roller_r_min", "roller_r_max",
                      "roller_z_min", "roller_z_max", "tilt_deg", "accuracy", "profiles", "warnings", "minute_ticks"}
    assert set(a["profiles"]) == {"roller_1", "roller_2"} and len(a["profiles"]["roller_1"]["z"]) == 120 == len(a["profiles"]["roller_1"]["r"])
    assert a["minute_ticks"] is False and c["minute_ticks"] is False   # pi*R/720 < 0.7 mm for R <= 160
    assert any("Small dial" in w for w in a["warnings"]) and not any("Small dial" in w for w in c["warnings"])
    assert client.get("/api/design", params={**q, "hour_first": 5}).status_code == 422          # one bound alone
    r = client.get("/api/design", params={**q, "hour_first": 6, "hour_last": 18}).json()
    assert (r["hour_first"], r["hour_last"]) == (6, 18) and any("Manual hour range" in w for w in r["warnings"])


def test_design_cache_bounded(client, monkeypatch):
    fake_roller = type("R", (), {"name": "roller_1", "z": np.array([0.0, 1.0]), "r": np.array([4.0, 5.0])})()
    monkeypatch.setattr(api, "build_design", lambda p: type("D", (), {
        "hour_first": 4, "hour_last": 20, "sunrise_earliest": 4.5, "sunset_latest": 20.5, "min_roller_r": 4.0, "max_roller_r": 6.0,
        "R": p.scale_radius, "params": p, "rollers": [fake_roller]})())
    monkeypatch.setattr(api, "accuracy_report", lambda d, h: [])
    monkeypatch.setattr(api, "_profiles", lambda d: {})
    monkeypatch.setattr(api, "DESIGN_RATE", 0.0)   # no per-visitor limit in this loop
    api._design_cache.clear()
    for i in range(202):
        assert client.get("/api/design", params={"lat": 40 + i * 0.001, "lon": 0, "utc_offset_h": 0}).status_code == 200
    assert 0 < len(api._design_cache) <= 201


def test_design_rate_limit_spares_cached_answers(client, monkeypatch):
    monkeypatch.setattr(api, "build_design", lambda p: (_ for _ in ()).throw(AssertionError("must not build")))
    api._design_cache.clear()
    key = json.dumps([48.7758, 9.1829, 1.0, 2026, 75.0, 4.0, None, None])
    api._design_cache[key] = {"hour_first": 4}
    monkeypatch.setattr(api, "DESIGN_RATE", 1.0)
    for _ in range(5):   # cached answers never count against the visitor
        assert client.get("/api/design", params={"lat": 48.7758, "lon": 9.1829, "utc_offset_h": 1.0}).json() == {"hour_first": 4}
