# Validation of the printed design across the globe

Built with `app/sundialweb/meshing.py` at commit 4eb6ea7 (the tournament winner) for 25 cities from
64° N to 53° S plus three Ø 80 mm dials, with the print harness in the session scratchpad
(`build_parts.py`, `analyze.py`, slice and voxel island checks, Playwright renders).

## Result

* Every part of every build is one watertight body. No build failed; no numerals are missing.
* No part needs supports anywhere: the dial's surface beyond 45° overhang is 2.8–5.3 % at every
  latitude (the pre-tournament design: 22 %), rollers 1.8–4.8 %, stands 0–2 %.
* Bed contact: dial 314 mm² on its hub foot (Ø 80: 202 mm²), rollers 445 mm² (Ø 80: 305 mm²).
* Roller I socket wall, measured in horizontal slices: 4.5–5.7 mm at Ø 150, 2.25–3.4 mm at Ø 80 (limit 2.0).
* Stability: the assembled dial tips at 46–69° (required 22°); the worst case is Punta Arenas at 29°,
  still above the requirement.
* Islands: a voxel check (slicer-like: a layer piece with nothing under it, 0.5–0.8 mm pitch) on the
  dials and stems of Reykjavik, Berlin, Tokyo, Cairo, Rio, Sydney and the three Ø 80 builds finds two
  floating pieces: the Ø 80 Sydney stand starts a 5 × 3 mm patch of the leaning stem's underside 6.5 mm
  above the plate (the root sweep does not reach it at that scale), and the Ø 80 Singapore dial's
  horn tip begins as a 1.5 mm dot in the air (the Rio dial has a 1 mm² one, found by the tournament
  judge). Slice-based checks also flag slivers at the flat rim top; rays through those spots hit 5 mm
  of solid, so they are slicing artefacts.

## What the sweep found that is not perfect

* **The dial is tall on a small foot.** Its centre of mass sits 24–30 mm from the axis of a 12 mm
  foot (Ø 80: 12–14 mm on a 10.6 mm foot). It stands, but a 5 mm brim is the honest advice and is in
  the README and the print notes.
* **A lump at the inner edge of the wing tip** at high latitude (Reykjavik, Anchorage; faint on the
  Ø 80 dials). Cosmetic, about 4 mm; it is on the refinement round's list.
* **Within 8° of the equator** (Lagos, Singapore, Nairobi, Jakarta) the stand keeps the polar axis
  at 8° because a flatter stem cannot hold the dial. The dial itself is computed for the true latitude,
  so readings drift by up to about 12 minutes around the solstices (under 1 minute at the equinoxes).
  The API now says so in its warnings; the design is documented for 27–66° anyway.
* **Low latitudes need a tall stem**: 78 mm at Mexico City, 97 mm at the equator, against 42–49 mm in
  Europe. It prints without supports (overhang 0.6–1.3 %) but is the visually heaviest part there.
* **Numerals on the Ø 80 dial** sit close together (about a stroke apart) but do not touch.
* **Ø 80 stand at mid latitude**: the leaning stem's underside starts in the air for a few layers
  (above); a slicer bridges it, but it is on the refinement round's list together with the horn-tip dots.

## Per-place numbers

| Place | Lat | Ø mm | Stand tilt | Tip angle | Dial overhang | Dial CM off / foot r | Roller I wall | Roller overhang I / II | Stand h, overhang | Build s |
|---|---|---|---|---|---|---|---|---|---|---|
| reykjavik | +64.2 | 150 | 64.2° | 46° | 4.6% | 24.7 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 49.2 mm, 0.0% | 346 |
| anchorage | +61.2 | 150 | 61.2° | 48° | 4.7% | 24.8 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 48.1 mm, 0.1% | 333 |
| oslo | +59.9 | 150 | 59.9° | 50° | 5.0% | 25.2 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 47.6 mm, 0.2% | 320 |
| moscow | +55.8 | 150 | 55.8° | 53° | 5.0% | 25.2 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 45.9 mm, 0.5% | 160 |
| berlin | +52.5 | 150 | 52.5° | 55° | 5.3% | 25.5 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 44.3 mm, 0.7% | 170 |
| london | +51.5 | 150 | 51.5° | 56° | 5.2% | 25.5 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 43.8 mm, 0.7% | 175 |
| paris | +48.9 | 150 | 48.9° | 58° | 4.5% | 26.3 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 42.4 mm, 0.8% | 177 |
| newyork | +40.7 | 150 | 40.7° | 65° | 4.5% | 27.6 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 37.7 mm, 1.1% | 191 |
| beijing | +39.9 | 150 | 39.9° | 64° | 4.3% | 27.4 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 39.3 mm, 1.1% | 175 |
| tokyo | +35.7 | 150 | 35.7° | 63° | 3.8% | 28.4 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 47.8 mm, 1.1% | 228 |
| losangeles | +34.0 | 150 | 34.0° | 62° | 4.6% | 27.7 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 51.0 mm, 1.2% | 224 |
| cairo | +30.0 | 150 | 30.0° | 61° | 3.7% | 28.4 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 58.8 mm, 1.3% | 244 |
| delhi | +28.6 | 150 | 28.6° | 61° | 4.1% | 28.7 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 61.6 mm, 1.3% | 154 |
| mexicocity | +19.4 | 150 | 19.4° | 58° | 3.7% | 29.8 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 78.5 mm, 1.2% | 134 |
| lagos | +6.5 | 150 | 8.0° | 54° | 3.7% | 29.8 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 97.3 mm, 1.2% | 130 |
| singapore | +1.4 | 150 | 8.0° | 53° | 3.4% | 29.6 / 12.1 mm | 4.46 mm | 4.5% / 2.2% | 97.3 mm, 1.2% | 201 |
| nairobi | -1.3 | 150 | 8.0° | 65° | 2.8% | 30.4 / 12.1 mm | 5.71 mm | 1.8% / 3.0% | 97.3 mm, 0.6% | 221 |
| jakarta | -6.2 | 150 | 8.0° | 67° | 3.3% | 29.6 / 12.1 mm | 5.71 mm | 1.8% / 3.0% | 97.3 mm, 0.6% | 251 |
| lima | -12.1 | 150 | 12.1° | 68° | 3.1% | 29.4 / 12.1 mm | 5.71 mm | 1.8% / 3.0% | 91.0 mm, 0.5% | 198 |
| rio | -22.9 | 150 | 22.9° | 69° | 3.4% | 29.5 / 12.1 mm | 5.71 mm | 1.8% / 3.0% | 72.3 mm, 0.6% | 179 |
| johannesburg | -26.2 | 150 | 26.2° | 69° | 4.1% | 28.6 / 12.1 mm | 5.71 mm | 1.8% / 3.0% | 66.2 mm, 0.6% | 138 |
| sydney | -33.9 | 150 | 33.9° | 65° | 4.3% | 27.5 / 12.1 mm | 5.71 mm | 1.8% / 3.0% | 51.4 mm, 0.7% | 81 |
| buenosaires | -34.6 | 150 | 34.6° | 64° | 4.3% | 27.5 / 12.1 mm | 5.71 mm | 1.8% / 3.0% | 49.9 mm, 0.7% | 87 |
| wellington | -41.3 | 150 | 41.3° | 60° | 3.9% | 27.1 / 12.1 mm | 5.71 mm | 1.8% / 3.0% | 37.8 mm, 0.8% | 85 |
| puntaarenas | -53.2 | 150 | 53.2° | 29° | 3.7% | 27.0 / 12.1 mm | 5.71 mm | 1.8% / 3.0% | 44.6 mm, 1.0% | 113 |
| small singapore | +1.4 | 80 | 8.0° | 66° | 3.3% | 13.5 / 10.6 mm | 2.25 mm | 4.8% / 3.2% | 63.8 mm, 0.8% | 155 |
| small reykjavik | +64.2 | 80 | 64.2° | 67° | 3.9% | 11.6 / 10.6 mm | 2.25 mm | 4.8% / 3.2% | 29.9 mm, 0.1% | 128 |
| small sydney | -33.9 | 80 | 33.9° | 48° | 4.0% | 12.6 / 10.6 mm | 3.39 mm | 2.9% / 3.7% | 33.2 mm, 2.0% | 74 |

Columns: stand tilt is the polar axis angle the stand holds (floored at 8°); tip angle is how far the
assembly can be tilted before it falls; dial CM off / foot r is the horizontal offset of the dial's
centre of mass from its print foot against that foot's radius; the build time was measured on a loaded
4-core machine (about 60 s unloaded).
