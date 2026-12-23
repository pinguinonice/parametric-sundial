"""Build printable meshes (dial body, two rollers, stand) from a Design."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
import trimesh
from scipy.interpolate import CubicSpline, PchipInterpolator
from shapely.geometry import Polygon
from matplotlib.textpath import TextPath
from matplotlib.font_manager import FontProperties

from .design import Design, RollerProfile

_FONT = FontProperties(family="DejaVu Sans", weight="bold")


@dataclass
class BodyGeometry:
    """Print-related dimensions, derived from the scale radius R."""
    R: float
    rim: float = 2.5             # rim outside the reading circle
    plate_t: float = 4.0         # vertical plate thickness
    p_exp: float = 1.0           # dish profile exponent: a cone, so the underside keeps
                                 # one printable slope from the hub to the rim
    q_hub: float = 0.18          # fraction of the half-span that stays a full dish: a root that cups the hub
    q_depth: float = 0.62        # ... beyond which the wings stay at tip depth
    q_width: float = 0.95        # ... beyond which the wings stay at tip width
    d_tip: float = 0.08          # remaining dish depth at the wing tips
    t_tip: float = 0.5           # plate thickness at the tips relative to plate_t
    w_tip: float = 9.0           # radial width of the wing tips
    tip_margin_deg: float = 5.0  # crescent extends beyond the last mark
    rho_core: float = 9.0        # inner radius of the plate, inside the hub (its underside must not reach the axis)
    pin_r: float = 5.4           # core radius of the hub's threaded pin and of the stand pin
    pin_len: float = 9.5
    socket_depth: float = 10.2
    clearance: float = 0.15
    bell_h: float = 14.0         # roller foot: from the seam on the hub up to the computed profile (at least)
    root_r: float = 1.1          # root of the pin, a cone that centres the roller: radial ...
    root_h: float = 3.0          # ... and axial extent
    hub_len: float = 25.5
    plate_sink: float = 15.6     # the dish meets the hub this far below the seam
    r_foot_hub: float = 12.2     # the joint's line: hub foot = stem top,
    r_belly: float = 13.9        # the swelling's widest point,
    r_seam: float = 13.4         # and the seam between hub and roller
    r_waist: float = 11.2        # above its foot the hub draws in to this
    stem_slope: float = 0.0      # dr/ds shared by stem and hub where they meet
    edge: float = 0.3            # chamfer against elephant foot on bed edges
    hairline: float = 0.12       # ... and at the seam, where it must not show
    thread_pitch: float = 2.5    # roller screws into the hub: coarse rounded thread
    thread_depth: float = 1.0
    thread_clearance: float = 0.3
    engrave: float = 0.6
    tick_zone: float = 8.0
    text_h: float = 6.0
    stem_r: float = 8.4
    fin_t: float = 6.0
    base_t: float = 4.0

    @classmethod
    def for_radius(cls, R: float) -> "BodyGeometry":
        s = R / 75.0
        plate_t = max(3.0, 4.0 * s)
        bell_h = max(12.0, 16.5 * s)
        r_belly = max(11.3, 13.1 * s)
        # the dish leaves the hub where a cone just steeper than 45 degrees
        # from the reading circle arrives (the seam lies 0.43 R + bell_h down)
        sink = max(1.045 * (R - r_belly) - 0.4307 * R - bell_h, 7.0)
        steep = (sink + 0.4307 * R + bell_h) / (R - r_belly)
        root = (plate_t + ROOT_SWELL) * math.hypot(1.0, steep)        # the plate's height where it meets the hub
        return cls(R=R,
                   rim=max(3.0, 3.5 * s),
                   plate_t=plate_t,
                   w_tip=max(7.0, 9.0 * s),
                   tick_zone=max(6.0, 8.0 * s),
                   text_h=min(12.0, max(4.0, 6.0 * s)),
                   stem_r=max(7.2, 8.4 * s),
                   fin_t=max(5.0, 6.0 * s),
                   bell_h=bell_h,
                   pin_len=min(9.5, max(7.6, 9.5 * s)),
                   socket_depth=min(10.2, max(8.3, 10.2 * s)),
                   hub_len=sink + root + 8.0,
                   plate_sink=sink,
                   r_foot_hub=max(10.6, 12.2 * s),
                   r_belly=r_belly,
                   r_seam=r_belly - max(0.2, 0.25 * s),
                   rho_core=r_belly - max(1.3, 1.6 * s) - 0.8 * (plate_t + ROOT_SWELL) - 0.7,
                   r_waist=r_belly - max(1.3, 1.6 * s))

    @property
    def R_out(self):
        return self.R + self.rim


# --------------------------------------------------------------------------
# helpers

def dms(value: float, pos: str, neg: str) -> str:
    """48.7758 -> 48\u00b046\u203233\u2033 N"""
    a = abs(value)
    d = int(a)
    m = int((a - d) * 60)
    sec = int(round(((a - d) * 60 - m) * 60))
    if sec == 60:
        sec, m = 0, m + 1
    if m == 60:
        m, d = 0, d + 1
    return f"{d}\u00b0{m:02d}\u2032{sec:02d}\u2033 {pos if value >= 0 else neg}"


def location_text(lat: float, lon: float) -> str:
    return f"{dms(lat, 'N', 'S')}   {dms(lon, 'E', 'W')}"


def _smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _frame_matrix(X, Y, Z, origin):
    M = np.eye(4)
    M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = X, Y, Z, origin
    return M


def _text_polygons(text: str, height, scale=None):
    tp = TextPath((0, 0), text, size=1.0, prop=_FONT)
    geom = None
    for poly in tp.to_polygons():
        if len(poly) < 3:
            continue
        ring = Polygon(poly)
        if not ring.is_valid:
            ring = ring.buffer(0)
        geom = ring if geom is None else geom.symmetric_difference(ring)
    if geom is None or geom.is_empty:
        return []
    minx, miny, maxx, maxy = geom.bounds
    from shapely.affinity import translate, scale as sscale
    if scale is None:
        scale = height / max(maxy - miny, 1e-6)
        cx, cy = 0.5 * (minx + maxx), 0.5 * (miny + maxy)
    else:
        # fixed scale: centre horizontally on the glyph, vertically on the digit height
        cx, cy = 0.5 * (minx + maxx), 0.5 * _cap_height()
    geom = sscale(translate(geom, -cx, -cy), scale, scale, origin=(0, 0))
    polys = list(geom.geoms) if hasattr(geom, "geoms") else [geom]
    return [p for p in polys if p.area > 1e-6]


def arc_text_cutters(surf, d, text: str, height: float, rho: float, psi_deg: float, depth: float):
    """Engraving cutters for `text` laid along the ring at radius rho,
    centred on psi_deg, one cutter per character with its own local frame,
    so the letters follow the dished surface instead of a flat chord."""
    scale = height / _cap_height()
    bar_l = _path_bounds(TextPath((0, 0), "|", size=1.0, prop=_FONT))[0]

    def pen(prefix):   # pen position after `prefix`, spaces included
        return _path_bounds(TextPath((0, 0), prefix + "|", size=1.0, prop=_FONT))[2] - (bar_l + _bar_w())

    total = pen(text) * scale
    cutters = []
    for i, ch in enumerate(text):
        if ch.strip() == "":
            continue
        gb = _path_bounds(TextPath((0, 0), ch, size=1.0, prop=_FONT))
        mesh = text_mesh(ch, None, depth, scale=scale)
        if mesh is None:
            continue
        x_c = (pen(text[:i]) + 0.5 * (gb[0] + gb[2])) * scale - total / 2.0   # glyph centre from the string centre
        dpsi = -math.degrees(x_c / rho)     # local x runs counter-clockwise (seen from above the face)
        mesh.apply_transform(surf.local_frame(rho, psi_deg + dpsi))
        cutters.append(mesh)
    return cutters


def flat_arc_glyphs(text: str, height: float, centre, radius: float, theta_c: float = 0.0):
    """Shapely polygons of `text` laid along a circle of `radius` about
    `centre`, on its lower side (angles measured from -y towards +x), the
    string centred on theta_c, glyph tops towards the centre.  Reads left
    to right for a viewer standing on the -y side."""
    from shapely.affinity import rotate as _rot, translate as _tr
    scale = height / _cap_height()
    bar_l = _path_bounds(TextPath((0, 0), "|", size=1.0, prop=_FONT))[0]

    def pen(prefix):
        return _path_bounds(TextPath((0, 0), prefix + "|", size=1.0, prop=_FONT))[2] - (bar_l + _bar_w())

    total = pen(text) * scale
    out = []
    for i, ch in enumerate(text):
        if ch.strip() == "":
            continue
        gb = _path_bounds(TextPath((0, 0), ch, size=1.0, prop=_FONT))
        x_c = (pen(text[:i]) + 0.5 * (gb[0] + gb[2])) * scale - total / 2.0
        th = theta_c + x_c / radius
        px, py = centre[0] + radius * math.sin(th), centre[1] - radius * math.cos(th)
        for poly in _text_polygons(ch, None, scale=scale):
            out.append(_tr(_rot(poly, math.degrees(th), origin=(0, 0)), px, py))
    return out, total


def _path_bounds(tp):
    v = tp.vertices
    if len(v) == 0:
        return (0.0, 0.0, 0.0, 0.0)
    return (float(v[:, 0].min()), float(v[:, 1].min()), float(v[:, 0].max()), float(v[:, 1].max()))


def _bar_w():
    b = _path_bounds(TextPath((0, 0), "|", size=1.0, prop=_FONT))
    return b[2] - b[0]


def _cap_height():
    tp = TextPath((0, 0), "0", size=1.0, prop=_FONT)
    b = _path_bounds(tp)
    return b[3] - b[1]


def text_mesh(text: str, height, depth: float, above: float = 3.0, scale: float = None):
    """Extruded text lying in the XY plane, spanning z in [-depth, above]."""
    parts = []
    for poly in _text_polygons(text, height, scale):
        m = trimesh.creation.extrude_polygon(poly, depth + above)
        m.apply_translation([0, 0, -depth])
        parts.append(m)
    return trimesh.util.concatenate(parts) if parts else None


def _helical_thread(r_core, depth, pitch, length, fade=(1.5, 0.8), fade_to="core",
                    sections=72, per_pitch=16):
    """Screw body: a core of radius r_core carrying one rounded helical ridge
    of height `depth` (profile 0.5 (1 + cos)), z from 0 to length.  The ridge
    fades out over `fade` mm at the two ends, either into the core (a male
    thread with a soft tip) or into the crest (a female cutter whose mouth
    opens up).  Rounded flanks and the generous clearance used with it print
    without any calibration."""
    n_z = int(length / (pitch / per_pitch)) + 2
    zs = np.linspace(0.0, length, n_z)
    verts, faces = [], []
    for z in zs:
        ramp = 1.0
        if fade[0] > 0:
            ramp = min(ramp, z / fade[0])
        if fade[1] > 0:
            ramp = min(ramp, (length - z) / fade[1])
        ramp = min(max(ramp, 0.0), 1.0)
        for k in range(sections):
            th = 2 * math.pi * k / sections
            u = (z / pitch - th / (2 * math.pi)) % 1.0
            ridge = 0.5 * (1.0 + math.cos(2 * math.pi * u))
            if fade_to == "core":
                r = r_core + depth * ramp * ridge
            else:
                r = r_core + depth * (ramp * ridge + (1.0 - ramp))
            verts.append((r * math.cos(th), r * math.sin(th), z))
    for i in range(n_z - 1):
        for k in range(sections):
            a, b = i * sections + k, i * sections + (k + 1) % sections
            c, dd = a + sections, b + sections
            faces += [[a, c, dd], [a, dd, b]]
    c0 = len(verts); verts.append((0.0, 0.0, 0.0))
    c1 = len(verts); verts.append((0.0, 0.0, length))
    base = (n_z - 1) * sections
    for k in range(sections):
        faces.append([c0, k, (k + 1) % sections])
        faces.append([c1, base + (k + 1) % sections, base + k])
    m = trimesh.Trimesh(vertices=np.array(verts), faces=np.array(faces), process=True)
    if m.volume < 0:
        m.invert()
    return m


def _revolve(profile_rz, sections=128):
    """Closed surface of revolution from an (r, z) polyline that starts and
    ends on the axis."""
    m = trimesh.creation.revolve(np.asarray(profile_rz, dtype=float), sections=sections)
    if m.volume < 0:
        m.invert()
    return m


def _largest_body(mesh):
    """Booleans on engraved text can leave a detached sliver the size of a
    letter counter; keep the main body only."""
    parts = mesh.split(only_watertight=False)
    if len(parts) <= 1:
        return mesh
    return max(parts, key=lambda m: abs(m.volume))


def _cyl(radius, height, sections=96):
    return trimesh.creation.cylinder(radius=radius, height=height, sections=sections)


# --------------------------------------------------------------------------
# plate surface

def _elastic_above(low, stiff, n_iter=60):
    """Smooth curve on an even grid that lies on or above `low`: a bent
    spline of stiffness length `stiff` (in cells) resting on it."""
    from scipy.linalg import solveh_banded
    n = len(low)
    # bending energy of the second differences, a weak pull towards `low`, and
    # a strong push wherever the curve would pass below it
    k = stiff ** 4
    band = np.zeros((3, n))
    for i in range(n - 2):
        for a, ca in enumerate((1.0, -2.0, 1.0)):
            for b in range(a, 3):
                band[2 - (b - a), i + b] += k * ca * (1.0, -2.0, 1.0)[b]
    t = 2.0 * k / stiff ** 2                     # a little tension keeps it from swinging over
    for i in range(n - 1):
        band[2, i] += t; band[2, i + 1] += t; band[1, i + 1] -= t
    y = low.copy()
    for _ in range(n_iter):
        wt = np.where(y < low - 1e-3, 1e3, 1.0)
        m = band.copy(); m[2] += wt
        new = solveh_banded(m, wt * low)
        if np.abs(new - y).max() < 1e-4:
            break
        y = new
    return y + max(float((low - y).max()), 0.0)


class PlateSurface:
    """Height field of the crescent plate in the dial frame.

    The silhouette (a crescent) and the dish under the winter marks are
    styled parametrically.  Which parts of that plate may exist, and how
    deep they must be, is derived from the sun rays themselves: for every
    sunlit quarter hour of the winter half-years a ray from the reading mark
    towards the sun is traced across the dial.  The plate must lie below
    every ray (the dish) or above it (a thin blade near the scale plane), or
    it is cut away.  This reproduces the twisted wings of the original
    Bernhardt dial: dished under the winter hours, flat blades at the tips.
    """

    def __init__(self, d: Design, g: BodyGeometry, D0: float, delta_tol_deg: float = 2.5):
        self.d, self.g = d, g
        self.z_seam = -D0
        # the dish runs on past the seam and leaves the hub low on its bulb, like a
        # petal: a cone of about 45 degrees from there to the rim, which prints bare
        self.D0 = D0 + g.plate_sink
        self.psi_mid = d.psi_mid
        self.psi_half = d.psi_half + g.tip_margin_deg
        R_out = g.R_out
        self.u_R = (R_out - g.R) / R_out
        self.u_h = (R_out - self.r_hub) / R_out
        self.t_blade = g.plate_t * g.t_tip
        self.delta_tol = delta_tol_deg
        self._build_field()

    @property
    def r_hub(self):
        return hub_radius(self.g, self.d)

    # ---- styling -------------------------------------------------------
    def _rel(self, psi):
        return np.abs((np.asarray(psi, dtype=float) - self.psi_mid)) / self.psi_half

    def rho_in_design(self, psi):
        """Styled inner edge of the crescent (before the ray constraints)."""
        g = self.g
        # (EDGE_LEAD ahead, which the last smoothing in _build_field takes back,
        # with a little more so the outer numerals keep their footing)
        rel = np.maximum(self._rel(psi) - EDGE_LEAD_DEG / self.psi_half, 0.0)
        b = _smoothstep((rel - g.q_hub) / (g.q_width - g.q_hub)) ** 0.8
        rho = g.rho_core + (g.R_out - g.w_tip - g.rho_core) * b
        # near the hub it is drawn in, so both edges run into the hub's flanks
        # head-on instead of brushing past its front
        off = np.abs(np.asarray(psi, dtype=float) - self.psi_mid)
        return np.maximum(rho - ROOT_DRAW * g.R * (1.0 - _smoothstep((off - 42.0) / 48.0)), g.rho_core)

    def tip_share(self, psi):
        """0 along the crescent, rising to 1 at its horns: leaf-shaped tips,
        whose inner edge sweeps out to the rim over the last ~2.6 tip widths
        of arc, tangent to the crescent's own edge."""
        g = self.g
        q = (g.w_tip * 2.6) / (math.radians(self.psi_half) * g.R_out)
        q = min(max(q, 0.03), 0.3)
        t = np.clip((self._rel(psi) - (1.0 - q)) / q, 0.0, 1.0)
        return 1.0 - (1.0 - t ** 2.2) ** 0.75

    def _S(self, u):
        return 1.0 - (1.0 - np.clip(u, 0.0, 1.0)) ** self.g.p_exp

    def dish_z(self, rho):
        """Styled full-depth dish, rotationally symmetric, 0 at the reading circle."""
        u = (self.g.R_out - np.asarray(rho, dtype=float)) / self.g.R_out
        num = self._S(u) - self._S(self.u_R)
        den = self._S(self.u_h) - self._S(self.u_R)
        return -self.D0 * num / den

    # ---- ray constraints ------------------------------------------------
    def _winter_rays(self):
        from . import solar as _solar
        from .design import _sun_at
        d, p, R = self.d, self.d.params, self.d.R
        t0 = _solar.dt_to_unix(_solar.datetime(p.year, 1, 1, tzinfo=_solar.timezone.utc))
        days = np.arange(0, 366, 1.0)
        hours = np.arange(d.hour_first, d.hour_last + 1e-9, 0.25)
        tt = (t0 + days[:, None] * 86400.0 + (hours[None, :] - p.utc_offset_h) * 3600.0).ravel()
        s_enu = _solar.sun_vector_enu(tt, p.lat, p.lon)
        s_all = _sun_at(tt, p)
        # rays from below the equatorial plane (winter half, in the dial frame)
        # sun at least 2 degrees above the horizon (lower readings are not usable)
        use = (s_enu[:, 2] > math.sin(math.radians(2.0))) & (s_all[:, 2] < 0.0)
        tt, s = tt[use], s_all[use]
        depth_deg = np.rad2deg(np.arcsin(-np.clip(s[:, 2], -1, 1)))  # angle below the plane
        T = np.mod(tt + p.utc_offset_h * 3600.0, 86400.0) / 3600.0
        psi = np.deg2rad(d.psi_of_time(T))
        mark = np.stack([R * np.sin(psi), R * np.cos(psi), np.zeros_like(psi)], -1)
        # parameter of the closest approach to the polar axis
        sxy = s[:, :2]
        lam_star = -(mark[:, :2] * sxy).sum(1) / np.maximum((sxy * sxy).sum(1), 1e-12)
        return mark, s, depth_deg, lam_star

    def _build_field(self):
        """Rasterise the winter rays and decide the plate height per cell.

        For every ray two segments matter: before it passes the polar axis
        it runs from its own reading mark across the plate, so the plate
        must stay below it ("own" floor).  After the axis it crosses the far
        wing; there the plate must be either below it (dish) or above it
        (blade).  Rays within `delta_tol` of the equatorial plane are ignored
        for the blade ceiling: a thin blade in the scale plane inevitably
        shadows those few equinox days, as on the original dials.
        """
        g, R = self.g, self.d.R
        d_rho, d_az = 0.5, 0.5
        self.rho_grid = np.arange(2.0, g.R_out + d_rho, d_rho)
        self.az_grid = np.arange(self.psi_mid - self.psi_half - 1.0,
                                 self.psi_mid + self.psi_half + 1.0 + d_az, d_az)
        n_r, n_a = len(self.rho_grid), len(self.az_grid)
        floor_own = np.full((n_r, n_a), np.inf)
        floor_cross = np.full((n_r, n_a), np.inf)
        ceil_cross = np.full((n_r, n_a), -np.inf)
        mark, s, depth, lam_star = self._winter_rays()
        if len(depth):
            lam = np.arange(3.0, 2.3 * R, 0.4)      # skip the first 3 mm at the mark
            chunk = 400
            for i0 in range(0, len(depth), chunk):
                m, sv = mark[i0:i0 + chunk], s[i0:i0 + chunk]
                dp, ls = depth[i0:i0 + chunk], lam_star[i0:i0 + chunk]
                pts = m[:, None, :] + lam[None, :, None] * sv[:, None, :]
                rho = np.hypot(pts[..., 0], pts[..., 1])
                az = np.rad2deg(np.arctan2(pts[..., 0], pts[..., 1]))
                az = self.psi_mid + ((az - self.psi_mid + 180.0) % 360.0 - 180.0)
                z = pts[..., 2]
                ir = np.rint((rho - self.rho_grid[0]) / d_rho).astype(int)
                ia = np.rint((az - self.az_grid[0]) / d_az).astype(int)
                ok = (ir >= 0) & (ir < n_r) & (ia >= 0) & (ia < n_a) & (z <= 0.0)
                own = ok & (lam[None, :] < ls[:, None])
                cross = ok & ~own
                np.minimum.at(floor_own, (ir[own], ia[own]), z[own])
                np.minimum.at(floor_cross, (ir[cross], ia[cross]), z[cross])
                strong = cross & (dp[:, None] > self.delta_tol)
                np.maximum.at(ceil_cross, (ir[strong], ia[strong]), z[strong])

        def erode(f, op):
            out = f.copy()
            for di in (-2, -1, 0, 1, 2):
                for dj in (-2, -1, 0, 1, 2):
                    out = op(out, np.roll(np.roll(f, di, axis=0), dj, axis=1))
            return out
        floor_own = erode(floor_own, np.minimum)
        floor_cross = erode(floor_cross, np.minimum)
        ceil_cross = erode(ceil_cross, np.maximum)
        has_cross = np.isfinite(floor_cross)
        RHO = self.rho_grid[:, None] * np.ones((1, n_a))
        dish = self.dish_z(RHO)
        t_b = self.t_blade

        # Both base surfaces are built smooth by construction and fitted
        # under the rays column by column, instead of cell by cell, so no
        # rasterisation texture reaches the printed part.
        need_own = floor_own - 0.3
        need = np.minimum(need_own, floor_cross - 1.0)
        n_cells_per_deg = 1.0 / d_az

        def upper_envelope_1d(v, step):
            # smallest curve >= v whose change per cell is bounded (safe: deeper)
            v = v.copy()
            for _ in range(len(v)):
                prev = v
                v = np.maximum(v, np.maximum(np.roll(v, 1) - step, np.roll(v, -1) - step))
                v[0], v[-1] = max(v[0], v[1] - step), max(v[-1], v[-2] - step)
                if np.abs(v - prev).max() < 1e-9:
                    break
            return v

        def blur_1d(v, n):
            for _ in range(n):
                v = 0.25 * np.roll(v, 1) + 0.5 * v + 0.25 * np.roll(v, -1)
            return v

        def over_1d(v, deg):
            # smooth upper envelope: running maximum over +-deg, then a mean
            # over the same window, which never drops below v
            kk = int(round(deg / d_az))
            vp = np.pad(v, 2 * kk, mode="edge")
            hi = np.array([vp[i:i + 2 * kk + 1].max() for i in range(len(vp) - 2 * kk)])
            hw = np.hanning(2 * kk + 3)[1:-1]
            return np.convolve(hi, hw / hw.sum(), mode="valid")

        # blade: a cone per column, z = -k(az) * (R - rho), k as steep as the
        # column's own rays require, k(az) smooth along the ring
        radial = np.clip(R - RHO, 0.0, None)
        with np.errstate(divide="ignore", invalid="ignore"):
            k_cells = np.where(np.isfinite(need_own) & (radial > 1.0), -need_own / np.maximum(radial, 1.0), 0.0)
        k = np.clip(k_cells, 0.0, 2.5).max(axis=0)
        k = upper_envelope_1d(k, 0.03)
        # never flatter than BLADE_SLOPE: a level blade would be one layer laid on air
        k = np.maximum(over_1d(blur_1d(k, 6) + 0.01, 8.0), BLADE_SLOPE)
        z_blade = -k[None, :] * (R - RHO)
        ceil_f = np.where(np.isfinite(ceil_cross), ceil_cross, -np.inf)
        blade_ok = ~has_cross | (z_blade - t_b >= ceil_f + 0.3)

        # dish: the styled dish scaled by a per-column factor m(az) >= 1 so
        # that it ducks under the rays; m smooth along the ring, at most 1.15
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(np.isfinite(need) & (dish < -0.5), need / dish, 1.0)
        m = np.clip(np.clip(ratio, 1.0, 1.15).max(axis=0), 1.0, 1.15)
        m = np.minimum(upper_envelope_1d(m, 0.004), 1.15)
        m = over_1d(m, 16.0)          # no ripples reach the face
        # (at the hub every column starts from the same cone, so the root is round)
        fade = _smoothstep((RHO - self.r_hub - 2.0) / (0.65 * g.R))
        z_dish = np.maximum((1.0 + (m[None, :] - 1.0) * fade) * dish, -self.D0 - 8.0)
        dish_ok = (z_dish <= need + 1e-6) | ~np.isfinite(need)
        dish_ok &= z_dish >= -self.D0 - 8.0

        # per-cell bounds on the twist weight w (0 dish .. 1 blade)
        span = np.maximum(z_blade - z_dish, 1e-6)
        with np.errstate(divide="ignore", invalid="ignore"):
            w_max = np.where(has_cross, (floor_cross - 1.0 - z_dish) / span, 1.0)
            fb = z_blade - t_b
            fd = z_dish - g.plate_t
            w_min = np.where(has_cross, (ceil_f + 0.3 - fd) / np.maximum(fb - fd, 1e-6), 0.0)
        w_max = np.where(dish_ok, np.clip(w_max, -1.0, 1.0), -1.0)
        w_min = np.where(blade_ok, np.clip(w_min, 0.0, 2.0), 2.0)
        w_max = np.where(has_cross, w_max, np.where(dish_ok, 1.0, -1.0))
        w_min = np.where(has_cross, w_min, np.where(blade_ok, 0.0, 2.0))

        band_w = g.tick_zone + g.text_h + 6.0
        band = RHO >= g.R_out - band_w
        # an isolated column whose rays demand a different twist than both
        # its neighbours would notch the fold by millimetres for the sake of
        # a few days; within the band (never cut) such a constraint is
        # relaxed to what its neighbours within +-RELAX_BAND_DEG allow, and
        # the days it shadows appear in the report instead
        if RELAX_BAND_DEG > 0:
            kk = int(round(RELAX_BAND_DEG / d_az))
            hi = w_max.copy(); lo = w_min.copy()
            for sh in range(-kk, kk + 1):
                hi = np.maximum(hi, np.roll(w_max, sh, axis=1))
                lo = np.minimum(lo, np.roll(w_min, sh, axis=1))
            w_max = np.where(band, hi, w_max)
            w_min = np.where(band, lo, w_min)
        # Two-dimensional twist field w(rho, az).  Each cell allows w in
        # [0, w_max] (dish, plate under its crossing rays) or [w_min, 1]
        # (blade, plate above them).  The field is found by alternating a
        # blur, a projection onto the cell's allowed set, and a bound on the
        # rate of change (full twist over at least 24 degrees / 12 mm), so the
        # surface stays continuous.  Continuity wins over the ray rules; cells
        # that end up inside a ray are cut away unless they lie in the band.
        dish_part = w_max >= 0.0
        blade_part = w_min <= 1.0
        # seed: blade beyond the outermost cell that cannot be a dish
        w = np.zeros((n_r, n_a))
        mid = int(np.argmin(np.abs(self.az_grid - self.psi_mid)))
        col_no_dish = (~dish_part & band).any(axis=0)
        nd = np.where(col_no_dish)[0]
        if len(nd):
            left = nd[nd < mid]; right = nd[nd > mid]
            if len(left):
                w[:, :left.max() + 1] = 1.0
            if len(right):
                w[:, right.min():] = 1.0

        def project(v):
            lo_d = np.clip(v, 0.0, np.maximum(w_max, 0.0))          # nearest point of [0, w_max]
            lo_b = np.clip(v, np.minimum(w_min, 1.0), 1.0)          # nearest point of [w_min, 1]
            d_d = np.where(dish_part, np.abs(v - lo_d), np.inf)
            d_b = np.where(blade_part, np.abs(v - lo_b), np.inf)
            out = np.where(d_d <= d_b, lo_d, lo_b)
            out = np.where(dish_part | blade_part, out, v)          # unconstrained cells keep the blur
            return out

        step_az = d_az / TWIST_DEG   # max change of w per column
        step_r = d_rho / 6.0       # max change of w per row (full twist over 6 mm)

        def lower_envelope(v, sa, sr, n_iter=800):
            # largest field <= v whose change per cell is bounded (only ever
            # lowers values, so a dish can only get deeper, a blade lower);
            # iterated to convergence so no step survives anywhere
            v = v.copy()
            v[:, 0] = v[:, 1]; v[:, -1] = v[:, -2]          # no wrap-around coupling
            for _ in range(n_iter):
                prev = v
                v = np.minimum(v, np.roll(v, 1, axis=1) + sa)
                v = np.minimum(v, np.roll(v, -1, axis=1) + sa)
                v = np.minimum(v, np.roll(v, 1, axis=0) + sr)
                v = np.minimum(v, np.roll(v, -1, axis=0) + sr)
                v[0, :] = v[1, :]; v[-1, :] = v[-2, :]; v[:, 0] = v[:, 1]; v[:, -1] = v[:, -2]
                if np.abs(v - prev).max() < 1e-6:
                    break
            return v

        def blur(v):
            out = v.copy()
            out[:, 1:-1] = 0.25 * v[:, :-2] + 0.5 * v[:, 1:-1] + 0.25 * v[:, 2:]
            out[1:-1, :] = 0.25 * out[:-2, :] + 0.5 * out[1:-1, :] + 0.25 * out[2:, :]
            return out

        def monotone(v):
            # dish in the middle, blade at the tips, one fold between: the
            # twist may only grow from the noon centre towards either tip
            out = v.copy()
            out[:, :mid + 1] = np.maximum.accumulate(v[:, :mid + 1][:, ::-1], axis=1)[:, ::-1]
            out[:, mid:] = np.maximum.accumulate(v[:, mid:], axis=1)
            return out

        w = project(w)
        for _ in range(60):
            w = project(blur(w))
            if MONOTONE_TWIST:
                w = project(monotone(w))
            w = lower_envelope(w, step_az, step_r, 3)
        # continuity last: bounded rate of change everywhere, then a soft
        # blur so the fold has no creases (cells this pushes into a ray are
        # cut below, or accepted in the band)
        w = lower_envelope(w, step_az, step_r)
        if CLOSE_BAND_DEG > 0:
            # within the band a narrow dip of the fold (narrower than the
            # window) is filled: morphological closing along the azimuth,
            # then the usual rate bound; the band is never cut, the days
            # this shadows are reported
            kk = int(round(CLOSE_BAND_DEG / d_az))
            hi = w.copy()
            for sh in range(-kk, kk + 1):
                hi = np.maximum(hi, np.roll(w, sh, axis=1))
            closed = hi.copy()
            for sh in range(-kk, kk + 1):
                closed = np.minimum(closed, np.roll(hi, sh, axis=1))
            blend = _smoothstep((RHO - (g.R_out - band_w - 4.0)) / 8.0)
            w = np.maximum(w, blend * closed + (1.0 - blend) * w)
            w = lower_envelope(w, step_az, step_r)
        for _ in range(16):
            w = blur(w)
        # one fold per wing and no way back: whatever the sun rules left of
        # a second turn would stand in the rim as a knuckle or a drooping lump
        w = np.clip(monotone(w), 0.0, 1.0)
        kk = int(round(FOLD_DEG / d_az))
        hw = np.hanning(2 * kk + 3)[1:-1]
        w = np.apply_along_axis(lambda v: np.convolve(np.pad(v, kk, mode="edge"), hw / hw.sum(), mode="valid"), 1, w)
        z_top = (1.0 - w) * z_dish + w * z_blade
        thick = (1.0 - w) * g.plate_t + w * t_b
        fits = (~has_cross | (z_top <= floor_cross - 0.9) | (z_top - thick >= ceil_f + 0.2)) \
            & (z_top <= floor_own - 0.2)
        valid = fits | band
        # around the hub the plate settles into the full dish and thickens
        # underneath; the soft fillet of _melt() then makes one form of the two
        r_h = self.r_hub
        reach = 0.5 * g.R
        beta = _smoothstep((r_h + reach - RHO) / reach)
        z_top = (1.0 - beta) * z_top + beta * z_dish
        beta = _smoothstep((r_h + 20.0 - RHO) / 20.0)
        thick = (1.0 - beta) * thick + beta * (g.plate_t + ROOT_SWELL)
        # inner edge per column: contiguous from the rim, then styled edge
        rho_in = np.full(n_a, g.R_out)
        for j in range(n_a):
            col = valid[:, j]
            k0 = n_r - 1
            while k0 > 0 and col[k0 - 1]:
                k0 -= 1
            rho_in[j] = self.rho_grid[k0]
        raw = np.maximum(rho_in - EDGE_GIVE * min(max((g.R - 40.0) / 35.0, 0.0), 1.0), self.rho_in_design(self.az_grid))
        # the inner edge is the elastic line that stays outside the cut: the
        # least bent curve that never drops below it, so a notch the sun asks
        # for becomes one long sweep of the rim
        rho_in = _elastic_above(raw, EDGE_STIFF_DEG / d_az)
        rho_in = rho_in + np.clip(g.R_out - 2.0 - rho_in, 0.0, None) * self.tip_share(self.az_grid)
        self._rho_in = np.minimum(rho_in, g.R_out - 2.0)
        self._rho_in_spline = PchipInterpolator(self.az_grid, self._rho_in)     # no kinks between the columns
        self._z_top = z_top
        # the horns thin out towards their points, so their underside keeps rising
        self._thick = np.maximum(thick * (1.0 - 0.4 * self.tip_share(self.az_grid)), np.minimum(thick, 1.8))
        self._w = w

    # ---- evaluation -----------------------------------------------------
    def _interp(self, field, rho, psi):
        rho = np.asarray(rho, dtype=float)
        psi = np.asarray(psi, dtype=float)
        az = self.psi_mid + ((psi - self.psi_mid + 180.0) % 360.0 - 180.0)
        fr = np.clip((rho - self.rho_grid[0]) / (self.rho_grid[1] - self.rho_grid[0]), 0, len(self.rho_grid) - 1.001)
        fa = np.clip((az - self.az_grid[0]) / (self.az_grid[1] - self.az_grid[0]), 0, len(self.az_grid) - 1.001)
        i0, j0 = np.floor(fr).astype(int), np.floor(fa).astype(int)
        tr, ta = fr - i0, fa - j0
        f = field
        return ((1 - tr) * (1 - ta) * f[i0, j0] + tr * (1 - ta) * f[i0 + 1, j0]
                + (1 - tr) * ta * f[i0, j0 + 1] + tr * ta * f[i0 + 1, j0 + 1])

    def rho_in(self, psi):
        psi = np.asarray(psi, dtype=float)
        az = self.psi_mid + ((psi - self.psi_mid + 180.0) % 360.0 - 180.0)
        return self._rho_in_spline(np.clip(az, self.az_grid[0], self.az_grid[-1]))

    def z_top(self, rho, psi):
        return self._interp(self._z_top, rho, psi)

    def thickness(self, rho, psi):
        return self._interp(self._thick, rho, psi)

    def twist(self, rho, psi):
        return self._interp(self._w, rho, psi)

    def normal(self, rho, psi):
        """Upward unit normal of the top surface at (rho, psi[deg])."""
        eps_r, eps_p = 0.25, 0.25
        dzdr = (self.z_top(rho + eps_r, psi) - self.z_top(rho - eps_r, psi)) / (2 * eps_r)
        dzdp = (self.z_top(rho, psi + eps_p) - self.z_top(rho, psi - eps_p)) / (2 * math.radians(eps_p))
        pr = np.deg2rad(psi)
        e_rho = np.array([np.sin(pr), np.cos(pr)])
        e_psi = np.array([np.cos(pr), -np.sin(pr)])
        grad = dzdr * e_rho + (dzdp / max(rho, 1e-6)) * e_psi
        n = np.array([-grad[0], -grad[1], 1.0])
        return n / np.linalg.norm(n)

    def local_frame(self, rho, psi):
        """4x4 matrix at the surface point: z = surface normal, y = radially
        INWARD (projected onto the surface), x = y cross z.  Lettering laid
        in this frame has its top towards the hub and reads left to right for
        someone standing on the pole side of the dial, where its face tilts
        towards the reader; the hours then run right to left, as on the
        Stuttgart planetarium dial."""
        pr = math.radians(psi)
        Z = self.normal(rho, psi)
        e_in = -np.array([math.sin(pr), math.cos(pr), 0.0])
        Y = e_in - np.dot(e_in, Z) * Z
        Y /= np.linalg.norm(Y)
        X = np.cross(Y, Z)
        origin = np.array([rho * math.sin(pr), rho * math.cos(pr), float(self.z_top(rho, psi))])
        return _frame_matrix(X, Y, Z, origin)

    def normals(self, rho, psi):
        """Upward unit normals for arrays of rho at one azimuth (deg)."""
        rho = np.asarray(rho, dtype=float)
        eps_r, eps_p = 0.25, 0.25
        dzdr = (self.z_top(rho + eps_r, psi) - self.z_top(rho - eps_r, psi)) / (2 * eps_r)
        dzdp = (self.z_top(rho, psi + eps_p) - self.z_top(rho, psi - eps_p)) / (2 * math.radians(eps_p))
        pr = math.radians(psi)
        gx = dzdr * math.sin(pr) + (dzdp / np.maximum(rho, 1e-6)) * math.cos(pr)
        gy = dzdr * math.cos(pr) - (dzdp / np.maximum(rho, 1e-6)) * math.sin(pr)
        n = np.stack([-gx, -gy, np.ones_like(rho)], -1)
        return n / np.linalg.norm(n, axis=-1, keepdims=True)

    def section(self, psi, n_v=41, n_round=9):
        """Closed cross-section loop of the plate at azimuth psi: top surface
        from the rim inward, a half-round around the inner edge, the
        underside back out, a half-round around the rim.  Thickness is
        measured along the surface normal, so the edges are true rounds."""
        g = self.g
        pr = math.radians(psi)
        e_rho = np.array([math.sin(pr), math.cos(pr), 0.0])
        rho_in = float(self.rho_in(psi))
        t_out = float(self.thickness(g.R_out - 1.0, psi))
        t_in = float(self.thickness(rho_in + 1.0, psi))
        t_in = float(self.thickness(rho_in + t_in / 2.0, psi))
        a, b = g.R_out - t_out / 2.0, rho_in + t_in / 2.0
        if b > a - 0.3:
            b = a - 0.3
        # denser towards the inner edge, where the underside swells into the hub
        u = np.linspace(0.0, 1.0, n_v)
        rho = a + (b - a) * (u * (2.0 - u) * 0.6 + u * 0.4)
        z = self.z_top(rho, psi)
        top = np.stack([rho * math.sin(pr), rho * math.cos(pr), z], -1)
        n = self.normals(rho, psi)
        t = np.clip(self.thickness(rho, psi), 1.2, None)
        bot = top - t[:, None] * n
        # in-surface outward radial direction at both edges
        def e_r(k):
            v = e_rho - np.dot(e_rho, n[k]) * n[k]
            return v / np.linalg.norm(v)
        theta = np.linspace(math.pi / 2, -math.pi / 2, n_round + 2)[1:-1]
        # the inner edge runs obliquely across the azimuth planes near the
        # hub, so its round is built perpendicular to the edge curve itself
        # (not in the azimuth plane), otherwise the rounds terrace
        def edge_pt(p):
            r = float(self.rho_in(p)); q = math.radians(p)
            return np.array([r * math.sin(q), r * math.cos(q), float(self.z_top(r, p))])
        T = edge_pt(psi + 0.25) - edge_pt(psi - 0.25)
        T -= np.dot(T, n[-1]) * n[-1]
        if np.linalg.norm(T) < 1e-9:
            m_in = e_r(-1)
        else:
            T /= np.linalg.norm(T)
            # away from the edge into the plate; T runs with growing azimuth, so
            # this keeps its side even where the edge runs straight at the hub
            m_in = np.cross(n[-1], T)
            m_in /= np.linalg.norm(m_in)
        c_in = top[-1] - (t[-1] / 2.0) * n[-1]
        rnd_in = np.array([c_in + (t[-1] / 2.0) * (math.cos(th) * (-m_in) + math.sin(th) * n[-1]) for th in theta])
        c_out = top[0] - (t[0] / 2.0) * n[0]
        rnd_out = np.array([c_out + (t[0] / 2.0) * (math.cos(th) * e_r(0) + math.sin(th) * n[0]) for th in theta[::-1]])
        return np.vstack([top, rnd_in, bot[::-1], rnd_out])

    def mesh(self, n_psi=541, n_v=61, n_round=21, psi=None):
        if psi is None:
            psi = np.linspace(self.psi_mid - self.psi_half, self.psi_mid + self.psi_half, n_psi)
        loops = [self.section(p, n_v=n_v, n_round=n_round) for p in psi]
        n_psi = len(loops)
        N = loops[0].shape[0]
        # the horns end in a small dome instead of a cut
        def dome(loop, prev):
            c = loop.mean(axis=0)
            out = c - prev.mean(axis=0); out /= np.linalg.norm(out)
            reach = 1.3 * float(np.linalg.norm(loop - c, axis=1).min())
            return [c + (loop - c) * math.cos(t) + out * reach * math.sin(t) for t in np.linspace(0.0, 1.45, 9)[1:]]
        head, tail = dome(loops[0], loops[1])[::-1], dome(loops[-1], loops[-2])
        loops = head + loops + tail
        n_psi = len(loops)
        verts = np.vstack(loops)
        faces = []
        for i in range(n_psi - 1):
            o0, o1 = i * N, (i + 1) * N
            for j in range(N):
                k = (j + 1) % N
                faces += [[o0 + j, o1 + j, o1 + k], [o0 + j, o1 + k, o0 + k]]
        # end caps: fan around the loop centroid
        for i, rev in ((0, True), (n_psi - 1, False)):
            c = len(verts); verts = np.vstack([verts, loops[i].mean(axis=0, keepdims=True)])
            o = i * N
            for j in range(N):
                k = (j + 1) % N
                faces.append([c, o + j, o + k] if rev else [c, o + k, o + j])
        m = trimesh.Trimesh(vertices=verts, faces=np.asarray(faces), process=True)
        m.merge_vertices()
        if m.volume < 0:
            m.invert()
        return m


def sun_blocking_report(d: Design, g: BodyGeometry, surf: "PlateSurface", day_step=2, hour_step=1.0):
    """Rays from every mark towards the sun, for every sunlit hour of the
    year, checked analytically against the plate and hub solids.  Returns the
    list of (unix_time, zone_hour) samples whose ray is blocked."""
    from . import solar as _solar
    from .design import _sun_at
    p = d.params
    R = d.R
    t0 = _solar.dt_to_unix(_solar.datetime(p.year, 1, 1, tzinfo=_solar.timezone.utc))
    r_hub = max(hub_radius(g, d), bell_radius(g, d))
    z_hub_top = surf.z_seam
    z_hub_bot = z_hub_top - g.hub_len
    blocked = []
    days = np.arange(0, 365, day_step)
    hours = np.arange(d.hour_first, d.hour_last + 1e-9, hour_step)
    for day in days:
        t = t0 + day * 86400.0 + (hours - p.utc_offset_h) * 3600.0
        s_enu = _solar.sun_vector_enu(t, p.lat, p.lon)
        up = s_enu[:, 2] > math.sin(math.radians(2.0))
        if not up.any():
            continue
        s = _sun_at(t[up], p)
        hh = hours[up]
        psi = np.deg2rad(d.psi_of_time(hh))
        mark = np.stack([R * np.sin(psi), R * np.cos(psi), np.zeros_like(psi)], -1)
        lam = np.linspace(0.6, 2.3 * R, 500)
        pts = mark[:, None, :] + lam[None, :, None] * s[:, None, :]
        rho = np.hypot(pts[..., 0], pts[..., 1])
        az = np.rad2deg(np.arctan2(pts[..., 0], pts[..., 1]))
        z = pts[..., 2]
        rel = np.abs(((az - surf.psi_mid) + 180.0) % 360.0 - 180.0) / surf.psi_half
        in_dom = (rel <= 1.0) & (rho <= g.R_out) & (rho >= surf.rho_in(az))
        zt = surf.z_top(rho, az)
        zb = zt - surf.thickness(rho, az)
        in_plate = in_dom & (z <= zt) & (z >= zb)
        in_hub = (rho <= r_hub) & (z <= z_hub_top) & (z >= z_hub_bot)
        hit = np.any(in_plate | in_hub, axis=1)
        for k in np.where(hit)[0]:
            blocked.append((float(t[up][k]), float(hh[k])))
    return blocked


# --------------------------------------------------------------------------
# dimensions shared by the parts

def roller_bottom(d: Design):
    return float(min(rp.z.min() for rp in d.rollers))


def hub_radius(g: BodyGeometry, d: Design):
    """Widest radius of the hub's bulb."""
    return g.r_belly


def bell_radius(g: BodyGeometry, d: Design):
    """Radius of the seam between the hub's shoulder and the roller's bell."""
    return g.r_seam


def hub_top_z(g: BodyGeometry, d: Design):
    return roller_bottom(d) - bell_height(g, d)


def bell_height(g: BodyGeometry, d: Design):
    """Height of the rollers' feet: g.bell_h, or as much more as it takes to
    keep WALL around the socket under both computed profiles."""
    ends = tuple(_profile_start(rp) for rp in d.rollers)
    key = (ends, g.bell_h, g.r_seam, g.r_belly, g.hub_len, g.socket_depth, g.pin_r, g.thread_clearance, g.thread_depth)
    if key not in _BELL_H:
        L = g.bell_h
        while L < g.bell_h + 12.0 and any(bell_line(g, r, m, L) is None for r, m in ends):
            L += 0.5
        _BELL_H[key] = L
    return _BELL_H[key]


_BELL_H = {}


def _profile_start(rp: RollerProfile):
    """Radius and slope dr/dz with which a computed profile begins."""
    i = int(np.searchsorted(rp.z, rp.z[0] + 0.4))
    return float(rp.r[0]), min(max(float((rp.r[i] - rp.r[0]) / (rp.z[i] - rp.z[0])), -1.0), 1.0)


def dish_depth(g: BodyGeometry, d: Design):
    return -hub_top_z(g, d)


# --------------------------------------------------------------------------
# parts

def _bezier(P, n):
    t = np.linspace(0.0, 1.0, n)[:, None]
    P = np.asarray(P, dtype=float)
    return (1 - t) ** 3 * P[0] + 3 * (1 - t) ** 2 * t * P[1] + 3 * (1 - t) * t * t * P[2] + t ** 3 * P[3]


def _root_fillet(r0, a, b, n=14):
    """Quarter-ellipse (r, z) from the flat seat at (r0 + a, 0) up to the
    pin at (r0, b), tangent to both."""
    th = np.linspace(0.0, math.pi / 2, n)
    return np.stack([r0 + a * (1.0 - np.sin(th)), b * (1.0 - np.cos(th))], -1)


def _root_cone(g: BodyGeometry, n=14):
    """Root of the hub's pin, (r, z) from the seat up: it leaves the seat as a
    45 degree cone and runs out tangentially into the pin.  The cone finds
    the mouth of the roller and centres it, better than a loose thread can."""
    t = np.linspace(0.0, 1.0, n)[:, None]
    P = np.array([[g.pin_r + g.root_r, 0.0], [g.pin_r, g.root_r], [g.pin_r, g.root_h]])
    return (1 - t) ** 2 * P[0] + 2 * (1 - t) * t * P[1] + t * t * P[2]


# The joint is one line drawn through three parts.  The stem widens out of
# its waist, the hub takes radius and slope over at its foot and carries the
# swelling just past its widest point, and the roller's foot closes it into
# the neck of the computed profile: one stalk in three materials, swelling
# all the way up to its widest point just under the seam.  At the seam
# both sides share radius and slope, so it shows as a hairline only, and
# since the line is almost upright there each part has a full, square edge
# to stand on and no overhang.

def belly_z(g: BodyGeometry):
    """Depth of the hub's widest point below the seam: well above its middle."""
    return 0.36 * g.hub_len


def seam_slope(g: BodyGeometry):
    """dr/dz of the line where it crosses the seam (a parabola from the belly)."""
    return -2.0 * (g.r_belly - g.r_seam) / belly_z(g)


def hub_line(g: BodyGeometry):
    """Outer line of the hub, (r, z) with z = 0 at the seam, foot first: a
    short foot, a waist, and the bud that swells out of it."""
    L = g.hub_len
    c = CubicSpline([-L, -0.72 * L, -belly_z(g), 0.0], [g.r_foot_hub, g.r_waist, g.r_belly, g.r_seam],
                    bc_type=((1, g.stem_slope), (1, seam_slope(g))))
    z = np.linspace(-L, 0.0, 90)
    return np.stack([c(z), z], -1)


def bell_line(g: BodyGeometry, r_lo, slope, L):
    """Outer line of the roller's foot, (r, z) with z = 0 at the seam, up to
    the start (r_lo, L) of the computed profile, whose slope it meets."""
    # at least WALL around the socket, measured square to its surface: on
    # small dials the line keeps its width longer to make room, in one sweep
    zs = np.linspace(0.0, g.socket_depth + g.pin_r + g.thread_clearance, 300)
    rs = socket_radius(g, zs)
    for t in np.linspace(0.0, 0.4, 6):          # any further and it would bulge: then take a taller bell
        h0, h1 = (0.38 + 0.34 * t) * L, (0.38 - 0.2 * t) * L
        c = _bezier([(g.r_seam, 0.0), (g.r_seam + seam_slope(g) * h0, h0), (r_lo - slope * h1, L - h1), (r_lo, L)], 160)
        dz = c[:, 1][:, None] - zs[None, :]
        need = np.where(np.abs(dz) < WALL, rs[None, :] + np.sqrt(np.clip(WALL ** 2 - dz ** 2, 0.0, None)), 0.0).max(axis=1)
        if (c[:, 0] >= need).all():
            return c
    return None                  # no room: bell_height() asks again with a taller bell


def socket_radius(g: BodyGeometry, z):
    """Largest radius of the roller's socket at height z above the seam: the
    threaded bore, then a 45 degree cone that needs no bridging."""
    r_c = g.pin_r + g.thread_clearance + g.thread_depth
    return np.where(z <= g.socket_depth - g.thread_depth, r_c,
                    np.clip(r_c - (z - g.socket_depth + g.thread_depth), 0.0, None))


def build_roller(d: Design, g: BodyGeometry, rp: RollerProfile, grooves: int):
    """Roller in its own print frame: axis = z, the seat of the bell at z = 0.
    `grooves` is its number, marked by as many small dimples in the seat,
    where they show when the roller is taken off and nowhere else."""
    z_lo, z_hi, r_hi = float(rp.z.min()), float(rp.z.max()), float(rp.r[-1])
    z_seat = hub_top_z(g, d)
    L = z_lo - z_seat
    # dr/dz where the profile starts and ends: foot and crown take it over
    r_lo, slope = _profile_start(rp)
    i = int(np.searchsorted(rp.z, z_hi - 0.4))
    slope_hi = min(max(float((rp.r[-1] - rp.r[i]) / (rp.z[-1] - rp.z[i])), -1.0), 0.35)
    bell = bell_line(g, r_lo, slope, L)
    c = g.hairline
    prof = [(0.0, 0.0), (g.r_seam - c, 0.0)] + [(float(r), float(z)) for r, z in bell if z > 1.2 * c]
    prof += [(float(r), float(z - z_seat)) for r, z in zip(rp.r, rp.z)][1:]
    # the crown: a low dome that takes over the last (solstice) slope and lets it die away
    cap_h = CROWN * r_hi
    z_c = z_hi - z_seat
    crown = _bezier([(r_hi, 0.0), (r_hi + slope_hi * 0.42 * cap_h, 0.42 * cap_h), (0.68 * r_hi, cap_h), (0.0, cap_h)], 48)
    prof += [(max(float(r), 0.0), z_c + float(z)) for r, z in crown[1:]]
    m = _revolve(prof, sections=160)
    # the socket: the female of the hub's thread with a radial clearance all
    # round, a conical mouth that settles on the root of the pin and a conical roof
    r_f, dc = g.pin_r + g.thread_clearance, g.thread_depth
    zc = g.socket_depth - dc             # the thread ends where the cone of the roof begins, without a ledge
    bore = _helical_thread(r_f, dc, g.thread_pitch, zc, fade=(0.0, 0.0), fade_to="crest")
    r_tip = 0.8
    roof = _revolve([(0.0, zc - 1.0), (r_f, zc - 1.0), (r_f + dc, zc), (r_tip, zc + r_f + dc - r_tip),
                     (0.0, zc + r_f + dc - r_tip)], sections=96)
    # the cone has 0.15 mm of play; the first layers, which spread on the bed, stand back further
    mouth = _root_cone(g) + [0.0, 0.21]
    mouth = [(float(mouth[0, 0]) + 0.35, -1.0), (float(mouth[0, 0]) + 0.35, 0.0)] + [(float(r), float(z)) for r, z in mouth if z > 0.35]
    mouth = _revolve([(0.0, -1.0)] + mouth + [(0.0, mouth[-1][1])], sections=96)
    cut = [bore, roof, mouth]
    # the roller's number
    r_m = 0.5 * (g.r_seam + g.pin_r + g.root_r)
    for k in range(grooves):
        a = 0.36 * (2 * k - grooves + 1)
        dot = _revolve([(0.0, -1.0), (0.9, -1.0), (0.9, 0.0), (0.4, 0.5), (0.0, 0.5)], sections=32)
        dot.apply_translation([r_m * math.cos(a), r_m * math.sin(a), 0.0])
        cut.append(dot)
    bore = trimesh.boolean.union(cut, engine="manifold")
    m = trimesh.boolean.difference([m, bore], engine="manifold")
    return m, {"seat_z_dial": z_seat, "length": z_c + cap_h,
               "thread": {"pitch": g.thread_pitch, "depth": g.thread_depth, "clearance": g.thread_clearance,
                          "turns": round((g.pin_len - 0.8) / g.thread_pitch, 1)}}


def _signed_distance(tree, nrm, pts, reach=np.inf):
    """Signed distance (negative inside) from points to a densely sampled
    oriented surface: along the nearest sample's normal when close, and
    infinite beyond `reach`."""
    dist, i = tree.query(pts, workers=-1, distance_upper_bound=reach)
    far = ~np.isfinite(dist)
    if far.any():
        out = np.full(len(pts), np.inf)
        out[~far] = _signed_distance(tree, nrm, pts[~far])
        return out
    v = pts - tree.data[i]
    dot = np.einsum("ij,ij->i", v, nrm[i])
    lat = np.sqrt(np.clip(dist ** 2 - dot ** 2, 0.0, None))
    return np.where(dot < 0, -1.0, 1.0) * np.hypot(dot, np.clip(lat - 0.6, 0.0, None))


def _simplify(mesh, tol):
    """Collapse the slivers that near-tangent unions leave behind."""
    import manifold3d as _m
    M = _m.Manifold(_m.Mesh(vert_properties=np.asarray(mesh.vertices, dtype=np.float32), tri_verts=np.asarray(mesh.faces, dtype=np.uint32)))
    me = M.simplify(tol).to_mesh()
    out = trimesh.Trimesh(vertices=np.asarray(me.vert_properties)[:, :3], faces=np.asarray(me.tri_verts), process=True)
    return out if out.is_volume else mesh


def _level_mesh(F, lo, step):
    """Zero surface of a scalar grid F (negative inside), by marching
    tetrahedra: always closed and manifold."""
    nx, ny, nz = F.shape
    idx = np.arange(F.size).reshape(F.shape)
    ins = F < 0.0
    b = [ins[i:nx - 1 + i, j:ny - 1 + j, k:nz - 1 + k] for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    n_in = sum(q.astype(np.int8) for q in b)
    base = idx[:-1, :-1, :-1][(n_in > 0) & (n_in < 8)]
    off = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]) @ np.array([ny * nz, nz, 1])
    X, Y, Z = off[1], off[2], off[3]
    tets = [base[:, None] + np.array([0, p, p + q, X + Y + Z]) for p, q in
            ((X, Y), (X, Z), (Y, X), (Y, Z), (Z, X), (Z, Y))]
    T = np.vstack(tets)
    f = F.ravel()
    T = np.take_along_axis(T, np.argsort(f[T] >= 0.0, axis=1, kind="stable"), axis=1)      # inside corners first
    n = (f[T] < 0.0).sum(axis=1)
    A, B, C = T[n == 1], T[n == 3], T[n == 2]
    tri = [np.stack([A[:, [0, 1]], A[:, [0, 2]], A[:, [0, 3]]], 1), np.stack([B[:, [0, 3]], B[:, [1, 3]], B[:, [2, 3]]], 1),
           np.stack([C[:, [0, 2]], C[:, [0, 3]], C[:, [1, 3]]], 1), np.stack([C[:, [0, 2]], C[:, [1, 3]], C[:, [1, 2]]], 1)]
    ref = np.concatenate([A[:, 0], B[:, 0], C[:, 0], C[:, 0]])       # a corner known to be inside
    E = np.vstack(tri).reshape(-1, 2)
    E.sort(axis=1)
    key, inv = np.unique(E[:, 0].astype(np.int64) * F.size + E[:, 1], return_inverse=True)
    a, c = key // F.size, key % F.size
    P = lambda q: lo + step * np.stack(np.unravel_index(q, F.shape), -1)
    t = np.clip(f[a] / (f[a] - f[c]), 0.02, 0.98)[:, None]
    V = P(a) * (1 - t) + P(c) * t
    tr = inv.reshape(-1, 3)
    nn = np.cross(V[tr[:, 1]] - V[tr[:, 0]], V[tr[:, 2]] - V[tr[:, 0]])
    flip = np.einsum("ij,ij->i", nn, V[tr[:, 0]] - P(ref)) < 0
    tr[flip] = tr[flip][:, ::-1]
    return trimesh.Trimesh(vertices=V, faces=tr, process=False)


def _melt(surf, line, z_seam, k_top, k_bot, step=0.5, sink=0.04):
    """The soft fillet between the plate and the hub: a cubic smooth minimum
    of their two distance fields, meshed as a body of its own.  Its surface
    dips a hair under both of them where the blend ends, so the union of all
    three runs smoothly from one into the other.  The blend is k_top wide on
    the face and k_bot underneath, where it also carries the plate."""
    from scipy.spatial import cKDTree
    k_max = max(k_top, k_bot)
    sink = max(sink, 0.08 * step)
    h_flare = 6.0
    z_flare = line[0, 1] + 3.2
    r_box = float(line[:, 0].max()) + max(0.8 * k_max + 4.0, k_max + 3.0 * step)
    # the plate near the hub, sampled finely
    psi = np.linspace(surf.psi_mid - surf.psi_half, surf.psi_mid + surf.psi_half, 901)
    psi = psi[surf.rho_in(psi) < r_box + 8.0]
    fine = surf.mesh(n_v=221, n_round=41, psi=psi)
    v, n = np.asarray(fine.vertices), np.asarray(fine.vertex_normals)
    near = np.hypot(v[:, 0], v[:, 1]) < r_box + 8.0
    t_plate, n_plate = cKDTree(v[near]), n[near]
    # the hub's outer line with its top and bottom, sampled in the (r, z) half plane
    ring = np.vstack([[(0.0, line[0, 1])], line, [(0.0, line[-1, 1])]])
    P, N = [], []
    for a, b in zip(ring[:-1], ring[1:]):
        m = max(int(np.hypot(*(b - a)) / 0.05), 1)
        tt = (np.arange(m)[:, None] + 0.5) / m
        tg = (b - a) / np.hypot(*(b - a))
        P.append(a + tt * (b - a)); N.append(np.tile([tg[1], -tg[0]], (m, 1)))
    P, N = np.vstack(P), np.vstack(N)
    t_hub = cKDTree(P)

    def field(q):
        # (the hub is nearly a cylinder: its radius tells which points are worth measuring)
        rq = np.hypot(q[:, 0], q[:, 1])
        dh = np.minimum(rq - np.interp(q[:, 2], line[:, 1], line[:, 0]), 1e3)
        near = (dh < k_max + 2.0) & (dh > -4.0)
        dh[near] = _signed_distance(t_hub, N, np.stack([rq[near], q[near, 2]], -1))
        f = np.full(len(q), 5.0)
        f[dh < -3.0] = -1.0                  # deep inside the hub: solid, no need to look at the plate
        act = np.where((dh < k_max + 1.0) & (dh >= -3.0))[0]
        dp = _signed_distance(t_plate, n_plate, q[act], 2.0 * k_max + 2.0)
        act, dp = act[np.isfinite(dp)], dp[np.isfinite(dp)]
        z, dh = q[act, 2], dh[act]
        k = k_top + (k_bot - k_top) * _smoothstep((z_seam - surf.g.plate_sink - z) / 7.0)
        # it dies away towards the seam, which stays round
        amp = _smoothstep((z_seam - 1.0 - z) / (0.7 * surf.g.plate_sink))
        h = np.clip(k - np.abs(dh - dp), 0.0, None)
        fa = np.minimum(dh, dp) + sink - amp * h ** 3 / (6.0 * k * k)
        # underneath it stays within a trumpet that leaves the hub's wall well
        # above the foot and opens to 45 degrees at most: no shelf over the bed
        t = np.clip((z - z_flare) / h_flare, 0.0, None)
        lim = np.where(t < 0.9, 0.5 * t * t, 0.9 * (t - 0.45)) * h_flare
        c = (dh - lim) / np.sqrt(1.0 + np.minimum(t, 0.9) ** 2) + sink
        e = np.clip(1.0 - np.abs(fa - c), 0.0, None)
        fa = np.maximum(fa, c) + e ** 3 / 6.0
        # only where both fields meet
        f[act] = np.maximum(fa, np.abs(dh - dp) - k)
        return np.maximum(f, np.maximum(q[:, 2] - z_seam, line[0, 1] - q[:, 2]) + 1.0)

    lo = np.array([-r_box, -r_box, line[0, 1] - 1.3])
    shape = np.ceil((np.array([r_box, r_box, line[-1, 1] + 1.5]) - lo) / step).astype(int) + 1
    # a coarse pass finds the neighbourhood of the surface, only that is measured finely
    from scipy.ndimage import map_coordinates
    grid = lambda shp, st: lo + st * np.stack(np.meshgrid(*[np.arange(q) for q in shp], indexing="ij"), -1).reshape(-1, 3)
    wide = shape // 3 + 2
    G = grid(shape, step)
    F = map_coordinates(field(grid(wide, 3 * step)).reshape(wide), (G - lo).T / (3 * step), order=1)
    close = np.abs(F) < 6.0 * step
    F[close] = field(G[close])
    m = _level_mesh(F.reshape(shape), lo, step)
    # settle the vertices on the exact surface, so no grid texture remains
    V = np.asarray(m.vertices).copy()
    for _ in range(2):
        f0 = field(V)
        grad = np.stack([(field(V + e) - f0) / 0.02 for e in 0.02 * np.eye(3)], -1)
        g2 = np.einsum("ij,ij->i", grad, grad)
        ok = (g2 > 0.3) & (g2 < 3.0) & (V[:, 2] > line[0, 1] + 1.8) & (V[:, 2] < z_seam - 1.8)     # not the cut ends
        mv = np.zeros_like(V)
        mv[ok] = -(f0[ok] / g2[ok])[:, None] * grad[ok]
        ln = np.linalg.norm(mv, axis=1, keepdims=True)
        V += mv * np.minimum(1.0, 0.25 * step / np.maximum(ln, 1e-9))
    m = trimesh.Trimesh(vertices=V, faces=m.faces, process=False)
    return max(m.split(only_watertight=False), key=lambda q: abs(q.volume))


def build_dial(d: Design, g: BodyGeometry, engrave: bool = True):
    """Dial body in the dial frame (z = polar axis, reading circle at z=0)."""
    D0 = dish_depth(g, d)
    surf = PlateSurface(d, g, D0)
    # the edges sweep in to the hub steeply there: finer columns keep their rounds smooth
    psi = np.linspace(surf.psi_mid - surf.psi_half, surf.psi_mid + surf.psi_half, 541)
    near = surf.rho_in(psi) < 0.4 * g.R
    psi = np.unique(np.concatenate([psi] + [psi[near] + k * (psi[1] - psi[0]) / 4 for k in (1, 2, 3)]))
    plate = surf.mesh(psi=psi, n_round=31)
    r_hub = hub_radius(g, d)
    z_top = -D0
    z_bot = z_top - g.hub_len
    # hub: the bulb of hub_line() on a flat, chamfered foot, and on top the
    # pin rising out of a generous root fillet
    line = hub_line(g) + [0.0, z_top]
    c = g.edge
    outer = [(g.r_foot_hub - c, z_bot)] + [tuple(q) for q in line if q[1] > z_bot + c]
    outer = [(0.0, z_bot)] + outer
    pin = _root_cone(g) + [0.0, z_top]
    outer += [tuple(q) for q in pin]
    outer += [(g.pin_r, z_top + g.pin_len - 1.2), (g.pin_r - 1.2, z_top + g.pin_len), (0.0, z_top + g.pin_len)]
    hub = _revolve(outer, sections=160)
    thread = _helical_thread(g.pin_r - 0.1, g.thread_depth + 0.1, g.thread_pitch, g.pin_len - 0.8,
                             fade=(2.0, 1.5), fade_to="core")
    thread.apply_translation([0, 0, z_top])
    fillet = _melt(surf, line, z_top, 1.35 * g.r_belly, 0.45 * g.hub_len,
                   step=max(0.5 * g.R / 75.0, 0.35))      # blend widths on the face and underneath
    body = _simplify(trimesh.boolean.union([plate, hub, fillet, thread], engine="manifold"), 0.012)

    cutters = []
    # stand socket (D-shaped) from the bottom
    dsock = _cyl(g.pin_r + g.clearance, g.socket_depth + 0.01)
    dsock.apply_translation([0, 0, z_bot + g.socket_depth / 2 - 0.005])
    flat = pin_flat_offset(g)
    # a 45 degree roof instead of a flat ceiling, and a small lead-in at the mouth
    r_s = g.pin_r + g.clearance
    zr = z_bot + g.socket_depth
    roof = _revolve([(0.0, zr - 0.5), (r_s, zr - 0.5), (r_s, zr), (0.8, zr + r_s - 0.8), (0.0, zr + r_s - 0.8)], sections=96)
    dsock = trimesh.boolean.difference([trimesh.boolean.union([dsock, roof], engine="manifold"),
                                        trimesh.creation.box((4 * g.pin_r, 4 * g.pin_r, 4 * g.socket_depth),
                                                             trimesh.transformations.translation_matrix(
                                                                 [0, -(flat + g.clearance) - 2 * g.pin_r, zr]))],
                                       engine="manifold")
    q = PIN_ROOT + 0.1
    mouth = _revolve([(0.0, z_bot - 1.0), (r_s + q, z_bot - 1.0), (r_s + q, z_bot), (r_s, z_bot + q), (0.0, z_bot + q)], sections=96)
    cutters += [dsock, mouth]

    if engrave:
        cutters += engraving_cutters(d, g, surf)

    cutter = trimesh.boolean.union(cutters, engine="manifold")
    dial = _largest_body(trimesh.boolean.difference([body, cutter], engine="manifold"))
    info = {"dish_depth": D0, "hub_radius": r_hub, "hub_top_z": z_top, "hub_bottom_z": z_bot,
            "psi_mid": surf.psi_mid, "psi_half": surf.psi_half, "surface": surf}
    return dial, info


def pin_flat_offset(g: BodyGeometry):
    return g.pin_r - 1.3


def engraving_cutters(d: Design, g: BodyGeometry, surf: PlateSurface):
    R = g.R
    cutters = []
    minute_spacing = R * math.pi / 720.0
    with_minutes = minute_spacing >= 0.7
    h0, h1 = d.hour_first, d.hour_last
    total_min = (h1 - h0) * 60
    depth = g.engrave
    for k in range(total_min + 1):
        t = h0 + k / 60.0
        if k % 60 == 0:
            L, w = g.tick_zone * 0.9, 0.9
        elif k % 15 == 0:
            L, w = g.tick_zone * 0.62, 0.6
        elif k % 5 == 0:
            L, w = g.tick_zone * 0.4, 0.5
        elif with_minutes:
            L, w = g.tick_zone * 0.22, 0.4
        else:
            continue
        psi = float(d.psi_of_time(t))
        rho_c = R - L / 2.0
        box = trimesh.creation.box((w, L, depth + 3.0))
        box.apply_translation([0, 0, (3.0 - depth) / 2.0])
        box.apply_transform(surf.local_frame(rho_c, psi))
        cutters.append(box)
    # hour numerals, "up" pointing outward, centred under the tick zone
    rho_txt = R - g.tick_zone - 1.5 - g.text_h / 2.0

    def fits(h, rho, size):    # a numeral that would run over the crescent's edge is left out, not cut in half
        return float(surf.rho_in(d.psi_of_time(h))) < rho - size / 2.0 + 0.3

    for h in range(h0, h1 + 1):
        if not fits(h, rho_txt, g.text_h):
            continue
        cutters += arc_text_cutters(surf, d, str(h), g.text_h, rho_txt, float(d.psi_of_time(h)), depth)
    small = max(3.0, g.text_h * 0.55)
    summer = d.params.summer_label.strip()
    if summer:
        # where the place keeps summer time: a second, smaller row of numerals
        # one hour ahead inside the standard row, as on the Stuttgart dial,
        # with the two zone names between 12 and 13 on their rows
        h_s = g.text_h * 0.72
        rho_s = rho_txt - g.text_h / 2.0 - 1.2 - h_s / 2.0
        for h in range(h0, h1 + 1):
            if not fits(h, rho_s, h_s):
                continue
            cutters += arc_text_cutters(surf, d, str(h + 1), h_s, rho_s, float(d.psi_of_time(h)), depth)
        std = (d.params.zone_label.split() or [""])[0]
        psi_lab = float(d.psi_of_time(12.5))
        if std:
            cutters += arc_text_cutters(surf, d, std, small * 0.7, rho_txt, psi_lab, depth)
        cutters += arc_text_cutters(surf, d, summer, small * 0.7, rho_s, psi_lab, depth)
        rho_l = rho_s - h_s / 2.0 - 2.5 - small / 2.0
        lines = [ln for ln in [d.params.zone_label, location_text(d.params.lat, d.params.lon)] if ln]
    else:
        rho_l = rho_txt - g.text_h / 2.0 - 2.5 - small / 2.0
        lines = [ln for ln in [d.params.zone_label, location_text(d.params.lat, d.params.lon)] if ln]
    # zone label and coordinates below the 12 mark
    psi12 = float(d.psi_of_time(12))
    for ln in lines:
        reach = math.degrees(0.37 * len(ln) * small / rho_l) if rho_l > small else 180.0
        room = max(float(surf.rho_in(psi12 + s * reach)) for s in (-1.0, 0.0, 1.0)) < rho_l - small / 2.0 - 1.0
        if room and rho_l - small / 2.0 > hub_radius(g, d) + 6.0:      # (the stand carries both as well)
            cutters += arc_text_cutters(surf, d, ln, small, rho_l, psi12, depth)
        rho_l -= small + 2.0
    return cutters


def _tube(path, radii, sections=48, dirs=None):
    """Watertight tube along a 3D polyline with a radius per point, capped.
    `dirs` are the ring normals where they differ from the path's tangents."""
    path = np.asarray(path, dtype=float)
    n = len(path)
    tang = np.gradient(path, axis=0)
    if dirs is not None:
        tang = np.array(dirs, dtype=float)
    tang /= np.linalg.norm(tang, axis=1, keepdims=True)
    # planar path (x = 0): a constant binormal keeps the frames stable
    B = np.array([1.0, 0.0, 0.0])
    verts, faces = [], []
    for i in range(n):
        N = np.cross(B, tang[i]); N /= np.linalg.norm(N)
        for k in range(sections):
            a = 2 * math.pi * k / sections
            verts.append(path[i] + radii[i] * (math.cos(a) * B + math.sin(a) * N))
    for i in range(n - 1):
        for k in range(sections):
            a, b = i * sections + k, i * sections + (k + 1) % sections
            c, dd = a + sections, b + sections
            faces += [[a, c, dd], [a, dd, b]]
    c0 = len(verts); verts.append(path[0]); c1 = len(verts); verts.append(path[-1])
    for k in range(sections):
        faces.append([c0, k, (k + 1) % sections])
        base = (n - 1) * sections
        faces.append([c1, base + (k + 1) % sections, base + k])
    m = trimesh.Trimesh(vertices=np.array(verts), faces=np.array(faces), process=True)
    if m.volume < 0:
        m.invert()
    return m


MONOTONE_TWIST = True
ROOT_DRAW = 0.09             # how far the inner edge is drawn in next to the hub, relative to R
ROOT_SWELL = 0.6             # the plate thickens by this much towards the hub
CROWN = 0.66                 # height of the roller's crown relative to its radius
WALL = 2.1                   # least wall around the roller's socket
PIN_ROOT = 0.8               # fillet at the root of the stand pin
BLADE_SLOPE = 1.0           # least radial slope of the wing blades
EDGE_LEAD_DEG = 8.0                # the styled inner edge runs this far ahead of its curve (see rho_in_design)
TWIST_DEG = 12.0             # a full twist from dish to blade takes at least this much arc
RELAX_BAND_DEG = 2.0
FOLD_DEG = 14.0              # ... and is then eased over this much to either side
EDGE_GIVE = 1.0              # the inner edge of a full-size dial may keep this much (mm) of what a ray would cut, for the numerals
EDGE_STIFF_DEG = 7.0         # stiffness of the inner edge: features shorter than this are swept over
CLOSE_BAND_DEG = 3.0
TIP_ANGLE_REQ_DEG = 22.0     # the whole assembly may be tilted this far before it tips


def _dial_to_stand(d: Design):
    """Rotation taking dial-frame vectors into the stand frame."""
    from . import solar as _solar
    lat = d.params.lat
    sgn = 1.0 if lat >= 0 else -1.0
    frame = _solar.dial_frame(lat)          # rows = dial axes in ENU
    stand_rot = np.diag([sgn, sgn, 1.0])    # stand -> ENU (its own inverse)
    return stand_rot @ frame.T


def _stand_layout(d: Design, g: BodyGeometry):
    """Where the dial sits over the foot of the stem (stand frame: foot at
    the origin, +y towards the elevated pole).  The stem rises vertically
    by h_v, then bends into the polar axis and runs L_a along it to the pin
    base; hub and dish continue along the axis to the dial centre.  The
    run along the axis is capped, so at low latitudes the dial is lifted
    instead of pushed out on a long cantilever."""
    phi = math.radians(abs(d.params.lat))
    phi = max(phi, math.radians(8.0))
    a = np.array([0.0, math.cos(phi), math.sin(phi)])
    D0 = dish_depth(g, d)
    R_out = g.R_out
    z_rim = R_out * math.cos(phi) + 18.0          # dial centre height for 18 mm of rim clearance
    L_hub = g.hub_len + D0
    L_a = float(min(max((z_rim - 30.0 * math.sin(phi)) / math.sin(phi) - L_hub, 0.55 * R_out), 0.6 * R_out))
    h_v = max(0.0, z_rim - (L_a + L_hub) * math.sin(phi))
    top = np.array([0.0, 0.0, h_v]) + L_a * a      # pin base
    centre = top + L_hub * a
    return phi, a, top, centre, h_v


def load_masses(d: Design, g: BodyGeometry, dial, rollers, dial_info):
    """Volumes and centres of mass (stand frame) of what the stand carries:
    the dial and the heavier of the two rollers, screwed in."""
    phi, a, top, centre, h_v = _stand_layout(d, g)
    Rd = _dial_to_stand(d)
    loads = []
    c = dial.center_mass
    loads.append((float(dial.volume), centre + Rd @ c))
    best = None
    for name, m, inf in rollers:
        z_off = dial_info["hub_top_z"]
        cm = m.center_mass + np.array([0.0, 0.0, z_off])
        if best is None or m.volume > best[0]:
            best = (float(m.volume), centre + Rd @ cm)
    if best:
        loads.append(best)
    return loads


def noon_analemma(d: Design, n_days=366):
    """The place's noon analemma in the sun's own angles: x = the sun's
    hour angle at 12:00 zone time (the equation of time plus the longitude
    offset within the zone), y = its distance from the zenith towards the
    elevated pole, both in degrees, in the stand frame (+y towards the
    pole, +x to the reader's right).  Returns (points[n, 2], month-start
    indices)."""
    from . import solar as _solar
    from datetime import date
    p = d.params
    sgn = 1.0 if p.lat >= 0 else -1.0
    t0 = _solar.zone_time_to_unix(p.year, 1, 1, 12.0, p.utc_offset_h)
    t = t0 + np.arange(n_days, dtype=float) * 86400.0
    decl, _ = _solar.sun_geometry(t)
    H = _solar.hour_angle(t, p.lon)
    H = (H + 180.0) % 360.0 - 180.0
    pts = np.stack([sgn * H, sgn * (p.lat - decl)], -1)
    month_idx = [(date(p.year, m, 1) - date(p.year, 1, 1)).days for m in range(1, 13)]
    return pts, month_idx


def _resample_ring(poly, n, start_at_max_y=True):
    """n points along the exterior of a shapely polygon by arc length,
    counter-clockwise, starting nearest the topmost (+y) point."""
    from shapely.geometry import LinearRing
    ring = LinearRing(poly.exterior.coords)
    if not ring.is_ccw:
        ring = LinearRing(list(ring.coords)[::-1])
    L = ring.length
    coords = np.asarray(ring.coords)
    k = int(np.argmax(coords[:, 1]))
    s0 = ring.project(__import__("shapely.geometry", fromlist=["Point"]).Point(coords[k]))
    out = np.array([ring.interpolate((s0 + L * i / n) % L).coords[0] for i in range(n)])
    return out


def retriangulate_plane(mesh, z_plane: float, max_area: float = 30.0, tol: float = 1e-5):
    """Booleans leave a flat face as a fan of long slivers; along a
    tangent fillet their tilted vertex normals then streak across the
    whole face when shaded.  Re-mesh every upward face lying on z_plane
    with quality triangles (Steiner points inside, the boundary kept), so
    the shading of the flat top is even."""
    import triangle as _tri
    import shapely
    from shapely.geometry import LineString
    v, f = mesh.vertices, mesh.faces
    on = np.all(np.abs(v[f][:, :, 2] - z_plane) < tol, axis=1) & (mesh.face_normals[:, 2] > 0.5)
    if on.sum() < 10:
        return mesh
    sel = f[on]
    edges = np.sort(np.vstack([sel[:, [0, 1]], sel[:, [1, 2]], sel[:, [2, 0]]]), axis=1)
    uniq, counts = np.unique(edges, axis=0, return_counts=True)
    bnd = uniq[counts == 1]
    # planar straight-line graph for Triangle
    idx = np.unique(bnd)
    remap = {int(k): i for i, k in enumerate(idx)}
    pts2 = v[idx][:, :2]
    segs = np.array([[remap[int(a)], remap[int(b)]] for a, b in bnd])
    # the region the flat faces actually cover (with its holes: foot, grooves, letters);
    # Triangle fills the convex hull, 'YY' keeps every boundary segment intact,
    # and the triangles outside the region are dropped afterwards
    from shapely.geometry import Polygon as _P
    region = shapely.unary_union([_P(v[t][:, :2]) for t in sel])
    B = _tri.triangulate({"vertices": pts2, "segments": segs}, f"pq28a{max_area:.1f}YYQ")
    new_pts = B["vertices"]; new_tri = B["triangles"]
    n_old = len(idx)
    extra = np.column_stack([new_pts[n_old:], np.full(len(new_pts) - n_old, z_plane)])
    verts = np.vstack([v, extra])
    lut = np.concatenate([idx, np.arange(len(extra)) + len(v)])
    faces_new = lut[new_tri]
    cen = new_pts[new_tri].mean(axis=1)
    inside = shapely.contains_xy(region, cen[:, 0], cen[:, 1])
    faces_new = faces_new[inside]
    # winding: upward
    a = verts[faces_new[:, 1], :2] - verts[faces_new[:, 0], :2]; b = verts[faces_new[:, 2], :2] - verts[faces_new[:, 0], :2]
    cw = (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) < 0
    faces_new[cw] = faces_new[cw][:, [0, 2, 1]]
    out = trimesh.Trimesh(vertices=verts, faces=np.vstack([f[~on], faces_new]), process=False)
    out.merge_vertices()
    return out if out.is_watertight else mesh


def flat_path_glyphs(text: str, height: float, path, s_centre: float):
    """Shapely polygons of `text` laid along a shapely LineString `path`
    (glyph tops to the left of the direction of travel), centred at arc
    length s_centre."""
    from shapely.affinity import rotate as _rot, translate as _tr
    scale = height / _cap_height()
    bar_l = _path_bounds(TextPath((0, 0), "|", size=1.0, prop=_FONT))[0]

    def pen(prefix):
        return _path_bounds(TextPath((0, 0), prefix + "|", size=1.0, prop=_FONT))[2] - (bar_l + _bar_w())

    total = pen(text) * scale
    out = []
    for i, ch in enumerate(text):
        if ch.strip() == "":
            continue
        gb = _path_bounds(TextPath((0, 0), ch, size=1.0, prop=_FONT))
        x_c = (pen(text[:i]) + 0.5 * (gb[0] + gb[2])) * scale - total / 2.0
        sp = s_centre + x_c
        if sp < 0 or sp > path.length:
            return [], total
        p0 = np.asarray(path.interpolate(sp).coords[0]); p1 = np.asarray(path.interpolate(min(sp + 0.5, path.length)).coords[0])
        pm = np.asarray(path.interpolate(max(sp - 0.5, 0.0)).coords[0])
        tg = p1 - pm; ang = math.degrees(math.atan2(tg[1], tg[0]))
        for poly in _text_polygons(ch, None, scale=scale):
            out.append(_tr(_rot(poly, ang, origin=(0, 0)), p0[0], p0[1]))
    return out, total


def build_stand(d: Design, g: BodyGeometry, loads=None):
    """Stand in its own frame: plate on z=0, foot of the stem at the origin,
    +y towards the elevated pole.  The base is the place's own noon
    analemma, fattened into a flat plate: the stem stands inside the loop
    on the reader's side, the other loop lies under the dial.  The analemma with its months, the
    location and the zone are engraved on top.  The edge is flat on the
    ground and rounds over from the top.

    The analemma is scaled so the foot fits inside its loop and, if that
    is not enough, until the whole assembly can be tilted by
    TIP_ANGLE_REQ_DEG in any direction before it tips over."""
    import shapely
    from shapely.geometry import LineString, Polygon as _Poly, Point as _Pt
    from shapely.affinity import translate as _stranslate, rotate as _srotate
    phi, a, top, centre, h_v = _stand_layout(d, g)
    up_side = np.array([0.0, -math.sin(phi), math.cos(phi)])  # = -y_dial
    loads = list(loads or [])
    r0 = g.stem_r
    t_p = 5.0                              # plate thickness
    f, f_h = 0.62 * r0, 1.35 * r0          # root sweep of the stem on the plate: radial, axial
    r_meet = r0 + f                        # radius of the foot on the plate
    z_meet = t_p - 0.15
    tan_req = math.tan(math.radians(TIP_ANGLE_REQ_DEG))
    S = 96

    # --- stem: one sweep from the plate into the polar axis, no straight
    # piece and no elbow.  Where the dial hangs low it leans from the start
    up = np.array([0.0, 0.0, 1.0])
    Pv = np.array([0.0, 0.0, z_meet])
    H = float(np.linalg.norm(top - Pv))
    lam = 0.35 + 0.65 * float(_smoothstep(h_v / (0.5 * H)))

    def sweep(ts, share, h0, h1, h2):
        """Quartic from the plate into the axis, and its sharpest bend."""
        lean = (1.0 - share * lam) * (top - Pv) / H + share * lam * up
        lean /= np.linalg.norm(lean)
        ctrl = [(1, Pv), (4, Pv + h0 * H * lean), (6, top - a * (h1 * H)), (4, top - a * (h2 * H)), (1, top)]
        p = sum(c * ((1 - ts) ** (4 - i) * ts ** i)[:, None] * q for i, (c, q) in enumerate(ctrl))
        v = np.diff(p, axis=0); ds = np.linalg.norm(v, axis=1)
        turn = np.linalg.norm(np.diff(v / ds[:, None], axis=0), axis=1) / (0.5 * (ds[1:] + ds[:-1]))
        return p, float(turn.max())

    def tube_of(bend):
        """The stem around a centre line: path, radii and ring normals."""
        path = np.vstack([[[0.0, 0.0, 0.5]], bend])
        seg = np.linalg.norm(np.diff(path, axis=0), axis=1)
        arc = np.concatenate([[0.0], np.cumsum(seg)]); tt = arc / arc[-1]
        # out of a wide root into a waist, then a flare that hands radius and
        # slope over to the hub (see hub_line)
        m0, m1 = -0.3 * r0, min(g.stem_slope * float(seg.sum()), 1.1 * r0)
        radii = ((2 * tt ** 3 - 3 * tt ** 2 + 1) * r0 + (tt ** 3 - 2 * tt ** 2 + tt) * m0
                 + (3 * tt ** 2 - 2 * tt ** 3) * g.r_foot_hub + (tt ** 3 - tt ** 2) * m1)
        u = np.clip(1.0 - (arc - (z_meet - 0.5)) / f_h, 0.0, 1.0)
        flare = f * (1.0 - np.sqrt(1.0 - u * u))
        # the rings lie flat in the root sweep and turn square to the axis higher up
        tng = np.gradient(path, axis=0); tng /= np.linalg.norm(tng, axis=1, keepdims=True)
        tng[-1] = a
        wt = _smoothstep((tt - 0.12) / 0.68)[:, None]
        return path, radii + flare, (1.0 - wt) * up + wt * tng

    def sag(bend):
        """How far the underside of the stem dips again once it is clear of the plate."""
        path, r, n = tube_of(bend)
        z = np.maximum(path[:, 2] - r * np.abs(n[:, 1]) / np.linalg.norm(n, axis=1), t_p)
        return float((np.maximum.accumulate(z) - z).max())

    # of all such sweeps the one that bends most evenly, like a grown stalk,
    # among those whose underside rises all the way (it prints without support)
    t_c = np.linspace(0.0, 1.0, 60)
    shapes = sorted(((q, h0, h1, h2) for q in (0.0, 0.4, 0.8, 1.0) for h0 in np.arange(0.15, 0.56, 0.05)
                     for h1 in np.arange(0.3, 0.81, 0.05) for h2 in np.arange(0.14, 0.33, 0.06)),
                    key=lambda h: sweep(t_c, *h)[1])
    shape = next((h for h in shapes if sag(sweep(t_c, *h)[0]) < 0.02), shapes[0])
    bend, _ = sweep(np.linspace(0.0, 1.0, 160) ** 1.3, *shape)          # denser in the root sweep
    path, radii, dirs = tube_of(bend)
    stem = _tube(path, radii, sections=S, dirs=dirs)
    stem_vol, stem_com = float(stem.volume), np.asarray(stem.center_mass)

    # --- the analemma and its two loops
    pts_u, month_idx = noon_analemma(d)

    def noded(pts):
        loop = np.vstack([pts, pts[:1]])
        return shapely.unary_union([LineString(loop[i:i + 2]) for i in range(len(loop) - 1)])

    lobes = list(shapely.polygonize([noded(pts_u[::2])]).geoms)
    # the figure is the shadow trace of a vertical gnomon and always lies on
    # the pole side of its foot, under the dial: the stem takes the loop on
    # the reader's side (the small June loop north of the tropics; south of
    # the equator the December sun stands nearly overhead, so there the big
    # loop wraps around the foot) and the other loop lies under the dial
    near = min(lobes, key=lambda q: q.centroid.y)
    bx = near.bounds
    kx = float(min(max((bx[3] - bx[1]) / max(bx[2] - bx[0], 1e-6), 1.0), 8.0))  # make that loop roughly round
    x_ref = float(near.centroid.x)

    def stretched(pts, sc):
        return np.stack([(x_ref + (pts[:, 0] - x_ref) * kx) * sc, pts[:, 1] * sc], -1)

    near_k = _Poly(stretched(np.asarray(near.exterior.coords), 1.0))
    c_ins, r_ins = shapely.maximum_inscribed_circle(near_k, tolerance=0.01).coords[0], None
    c_ins = np.asarray(c_ins)
    r_ins = float(near_k.exterior.distance(_Pt(c_ins)))
    sc = (r_meet + 3.0) / max(r_ins, 1e-6)                # the foot fits inside the loop with 3 mm to spare

    def make_plate(sc, w):
        """Plate: the stretched analemma, foot at the origin, buffered by
        w; flat bottom, quarter-round edge of radius t_p from the top."""
        pts = stretched(pts_u, sc) - c_ins * sc
        curve = noded(pts[::3])
        base = curve.buffer(w - t_p, join_style=1, cap_style=1)         # the flat top
        if base.geom_type != "Polygon":
            base = max(base.geoms, key=lambda q: q.area)
        base = _Poly(base.exterior.coords)
        rings, zs = [], []
        specs = [(w - 2.5, 0.0)]                                        # inset bottom ring (cap)
        specs += [(w - t_p + t_p * math.cos(th), t_p * math.sin(th)) for th in np.linspace(0.0, math.pi / 2, 13)]
        specs += [(w - t_p - 2.5, t_p)]                                 # inset top ring (cap)
        for off_k, z_k in specs:
            rel = off_k - (w - t_p)
            poly = base if abs(rel) < 1e-9 else base.buffer(rel, join_style=1)
            if poly.geom_type != "Polygon":
                poly = max(poly.geoms, key=lambda q: q.area)
            poly = _Poly(poly.exterior.coords)
            rings.append(_resample_ring(poly, 4 * S)); zs.append(z_k)
        n_r = len(rings); N = 4 * S
        verts = np.vstack([np.column_stack([r, np.full(N, z)]) for r, z in zip(rings, zs)])
        faces = []
        for i in range(n_r - 1):
            o0, o1 = i * N, (i + 1) * N
            for k in range(N):
                k1 = (k + 1) % N
                faces += [[o0 + k, o1 + k, o1 + k1], [o0 + k, o1 + k1, o0 + k1]]
        _, tri = trimesh.creation.triangulate_polygon(_Poly(rings[0]), engine="earcut")
        for t in tri:
            faces.append([t[0], t[1], t[2]])
        _, tri2 = trimesh.creation.triangulate_polygon(_Poly(rings[-1]), engine="earcut")
        top_o = (n_r - 1) * N
        for t in tri2:
            faces.append([top_o + t[0], top_o + t[2], top_o + t[1]])
        m = trimesh.Trimesh(vertices=verts, faces=np.asarray(faces), process=True)
        if m.volume < 0:
            m.invert()
        return m, base, curve, pts

    # --- size for stability
    w = 20.0
    for _ in range(4):
        plate, flat_top, curve, pts = make_plate(sc, w)
        parts = loads + [(stem_vol, stem_com), (float(plate.volume), np.asarray(plate.center_mass))]
        V = sum(v for v, _ in parts)
        com = sum(v * np.asarray(c) for v, c in parts) / V
        need = float(com[2]) * tan_req + 6.0
        c2 = _Pt(float(com[0]), float(com[1]))
        outline = flat_top.buffer(t_p, join_style=1)
        margin = float(outline.exterior.distance(c2)) if outline.contains(c2) else -float(outline.exterior.distance(c2))
        if margin >= need:
            break
        sc *= 1.0 + 0.6 * (need - margin) / max(margin, 5.0)
    outline = flat_top.buffer(t_p, join_style=1)
    report = {"com": [float(x) for x in com], "margin_mm": margin,
              "tip_angle_deg": float(math.degrees(math.atan2(margin, max(float(com[2]), 1e-6)))),
              "plate_bounds": [float(v) for v in outline.bounds], "plate_thickness": t_p,
              "required_tip_angle_deg": TIP_ANGLE_REQ_DEG}

    rot = _frame_matrix(np.array([-1.0, 0.0, 0.0]), up_side, a, np.zeros(3))     # keeps the key flat square to up_side
    pl = [(0.0, -0.5), (g.pin_r + PIN_ROOT, -0.5)] + [tuple(q) for q in _root_fillet(g.pin_r, PIN_ROOT, PIN_ROOT)]
    pl += [(g.pin_r, g.pin_len - 0.8), (g.pin_r - 0.8, g.pin_len), (0.0, g.pin_len)]
    pin = _revolve(pl, sections=96)
    pin.apply_transform(rot)
    pin.apply_translation(top)
    flat = pin_flat_offset(g)
    cutbox = trimesh.creation.box((4 * g.pin_r, 4 * g.pin_r, g.pin_len + 2))
    cutbox.apply_transform(rot)
    cutbox.apply_translation(top + (g.pin_len / 2.0) * a + up_side * (flat + 2 * g.pin_r))
    pin = trimesh.boolean.difference([pin, cutbox], engine="manifold")
    body = trimesh.boolean.union([plate, stem, pin], engine="manifold")

    # --- engraving: the analemma with month ticks and initials, location and zone
    cutters = []
    foot = _Pt(0.0, 0.0).buffer(r_meet + 1.5)
    inner = flat_top.buffer(-2.0)

    def engrave(poly):
        if poly is None or poly.is_empty:
            return
        for q in (poly.geoms if hasattr(poly, "geoms") else [poly]):
            q = q.buffer(0)
            if q.is_empty or q.area < 0.05:
                continue
            for qq in (q.geoms if hasattr(q, "geoms") else [q]):
                m = trimesh.creation.extrude_polygon(qq, g.engrave + 1.0)
                if not m.is_volume:
                    continue
                m.apply_translation([0, 0, t_p - g.engrave])
                cutters.append(m)

    full = noded(pts)
    groove = full.buffer(0.75, join_style=1).difference(foot)
    loop = np.vstack([pts, pts[:1]])
    tang = np.gradient(loop, axis=0)[:-1]
    tang /= np.linalg.norm(tang, axis=1, keepdims=True)
    lobes_k = list(shapely.polygonize([full]).geoms)
    letters = "JFMAMJJASOND"
    for m_i, k in enumerate(month_idx):
        pnt = pts[k]; tg = tang[k]; nrm = np.array([-tg[1], tg[0]])
        probe = _Pt(pnt[0] + nrm[0] * 1.5, pnt[1] + nrm[1] * 1.5)
        if any(lb.contains(probe) for lb in lobes_k):      # point outwards, away from the loops
            nrm = -nrm
        tick = LineString([pnt + nrm * 1.1, pnt + nrm * 3.6]).buffer(0.4)
        engrave(tick.difference(foot))
        cx, cy = pnt + nrm * 6.2
        for poly in _text_polygons(letters[m_i], 3.8):
            gl = _stranslate(_srotate(poly, 180.0, origin=(0, 0)), cx, cy)   # upright for the reader on the pole side
            if inner.contains(gl) and not foot.intersects(gl):
                engrave(gl)
    engrave(groove)
    # location on the right flank of the far loop, zone on the left, along the plate
    far = max(lobes_k, key=lambda q: q.centroid.y)
    band = full.buffer(w - t_p - 4.4, join_style=1)
    ring = band.exterior if band.geom_type == "Polygon" else max(band.geoms, key=lambda q: q.area).exterior
    rc = np.asarray(ring.coords)
    fy0, fy1 = far.bounds[1], far.bounds[3]
    for text, h, side in [(location_text(d.params.lat, d.params.lon), 4.0, +1), (d.params.zone_label, 3.2, -1)]:
        if not text:
            continue
        sel = (np.sign(rc[:, 0]) == side) & (rc[:, 1] > fy0 + 0.15 * (fy1 - fy0)) & (rc[:, 1] < fy1 - 0.1 * (fy1 - fy0))
        seg_pts = rc[sel]
        if len(seg_pts) < 4:
            continue
        seg_pts = seg_pts[np.argsort(-seg_pts[:, 1] * side)]    # read from the pole side: the reader's right flank runs away from them
        pth = LineString(seg_pts)
        for h_try in (h, 0.85 * h, 0.7 * h):
            glyphs, total = flat_path_glyphs(text, h_try, pth, pth.length / 2.0)
            if glyphs and all(inner.contains(gp) and not foot.intersects(gp) for gp in glyphs):
                for gp in glyphs:
                    engrave(gp)
                break
    stand = body if not cutters else _largest_body(trimesh.boolean.difference([body, trimesh.boolean.union(cutters, engine="manifold")], engine="manifold"))
    stand = retriangulate_plane(stand, t_p)
    minx, miny, maxx, maxy = outline.bounds
    info = {"stem_length": float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum()), "dial_centre": centre.tolist(), "axis": a.tolist(),
            "base_radius": float(0.5 * max(maxx - minx, maxy - miny)),
            "plate_bounds": [float(minx), float(miny), float(maxx), float(maxy)], "plate_thickness": t_p,
            "base_centre_y": float(0.5 * (miny + maxy)), "base_height": t_p,
            "tilt_deg": math.degrees(phi), "stability": report}
    return stand, info


def build_all(d: Design, g: BodyGeometry | None = None, engrave: bool = True, progress=None):
    """All four parts.  ``progress(stage)`` is called before each stage
    ("dial", "roller_1", "roller_2", "stand") so a UI can show what is
    being made."""
    g = g or BodyGeometry.for_radius(d.R)
    tell = progress or (lambda stage: None)
    tell("dial")
    dial, dial_info = build_dial(d, g, engrave=engrave)
    rollers = []
    for k, rp in enumerate(d.rollers):
        tell(rp.name)
        m, inf = build_roller(d, g, rp, grooves=k + 1)
        rollers.append((rp.name, m, inf))
    tell("stand")
    stand, stand_info = build_stand(d, g, loads=load_masses(d, g, dial, rollers, dial_info))
    return {"dial": dial, "rollers": rollers, "stand": stand,
            "geometry": g, "dial_info": dial_info, "stand_info": stand_info}


def shadowed_days_report(d: Design, g: BodyGeometry, surf: "PlateSurface"):
    """Days on which some reading hour is shadowed by the dial body itself,
    grouped into ranges with the affected hours."""
    from datetime import datetime, timezone
    blocked = sun_blocking_report(d, g, surf, day_step=1, hour_step=0.5)
    if not blocked:
        return []
    by_day = {}
    for t, h in blocked:
        day = datetime.fromtimestamp(t, timezone.utc).date()
        by_day.setdefault(day, set()).add(h)
    days = sorted(by_day)
    groups = [[days[0]]]
    for a, b in zip(days, days[1:]):
        if (b - a).days <= 3:
            groups[-1].append(b)
        else:
            groups.append([b])
    def fmt(h):
        return f"{int(h):02d}:{int(round((h % 1) * 60)):02d}"

    out = []
    for grp in groups:
        hours = sorted(set().union(*[by_day[x] for x in grp]))
        runs = [[hours[0]]]
        for a, b in zip(hours, hours[1:]):
            if b - a <= 0.5 + 1e-9:
                runs[-1].append(b)
            else:
                runs.append([b])
        label = ", ".join(f"{fmt(r[0])}-{fmt(r[-1])}" if len(r) > 1 else fmt(r[0]) for r in runs)
        out.append({"from": grp[0].strftime("%d %b"), "to": grp[-1].strftime("%d %b"),
                    "days": len(grp), "hours": label})
    return out


def continuity_report(parts: dict):
    """Proof that every part is one continuous solid: watertight, a single
    connected component, and (for the dial) a bounded height step between
    neighbouring surface samples of the plate field."""
    out = {}
    for name, mesh in [("dial", parts["dial"]), ("stand", parts["stand"])] + [(n, m) for n, m, _ in parts["rollers"]]:
        comps = mesh.split(only_watertight=False)
        out[name] = {"watertight": bool(mesh.is_watertight), "components": int(len(comps)),
                     "volume_mm3": float(mesh.volume), "faces": int(len(mesh.faces))}
    surf = parts["dial_info"]["surface"]
    z = surf._z_top
    keep = surf.rho_grid[:, None] >= surf._rho_in[None, :]
    dz_az = np.abs(np.diff(z, axis=1)); dz_r = np.abs(np.diff(z, axis=0))
    m_az = keep[:, 1:] & keep[:, :-1]; m_r = keep[1:, :] & keep[:-1, :]
    out["dial"]["max_step_mm_per_half_degree"] = float(dz_az[m_az].max()) if m_az.any() else 0.0
    out["dial"]["max_step_mm_per_half_mm"] = float(dz_r[m_r].max()) if m_r.any() else 0.0
    out["dial"]["max_inner_edge_step_mm"] = float(np.abs(np.diff(surf._rho_in)).max())
    # roughness: second difference of the height field (a crease or dimple
    # shows up here even when every single step is small)
    d2a = np.abs(z[:, 2:] - 2 * z[:, 1:-1] + z[:, :-2]); ma = keep[:, 2:] & keep[:, 1:-1] & keep[:, :-2]
    d2r = np.abs(z[2:, :] - 2 * z[1:-1, :] + z[:-2, :]); mr2 = keep[2:, :] & keep[1:-1, :] & keep[:-2, :]
    out["dial"]["max_curvature_mm"] = float(max(d2a[ma].max() if ma.any() else 0.0, d2r[mr2].max() if mr2.any() else 0.0))
    return out
