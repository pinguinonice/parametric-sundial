# Validation of the printed design across the globe

Built with `app/sundialweb/meshing.py` at commit d44f40d (the second design round's winner) for 25 cities
from 64° N to 53° S plus three Ø 80 mm dials, with the print harness in the session scratchpad
(`build_parts.py`, `analyze.py`, slice and voxel island checks, Playwright renders). The first round's
winner (4eb6ea7) was validated the same way; its numbers are given in brackets where they changed.

## Result

* Every part of every build is one watertight body. No build failed; no numerals are missing.
  Builds take 30–45 s (first round: 60 s unloaded, 160–350 s on the loaded machine).
* No part needs supports anywhere: the dial's surface beyond 45° overhang is 2.3–3.6 % at every
  latitude (first round 2.8–5.3 %, pre-tournament 22 %), rollers 1.4–4.2 %, stands 0–1.8 %. The
  dial's underside now prints as a plain cone: the area steeper than 60° fell from 822 to 79 mm² at
  Stuttgart.
* Bed contact: dial 314 mm² on its hub foot (Ø 80: 202 mm²), rollers 406 mm² (first round 445; the
  roller is lighter, so its tipping ratio h²·V/A still improved from 7.1 to 6.9), Ø 80 rollers
  271–276 mm² (305).
* Roller I socket wall, measured in horizontal slices: 4.1–5.6 mm at Ø 150, 2.46–2.83 mm at Ø 80
  (limit 2.0; first round 2.25).
* Stability: the assembled dial tips at 44–72° (required 22°); the worst case is Punta Arenas at 33°.
* Islands: a voxel check (slicer-like: a layer piece with nothing under it, 0.6 mm pitch) on the
  dials and stems of Stuttgart, Reykjavik, New York, Lagos, Punta Arenas and all three Ø 80 builds
  finds no floating piece of 0.5 mm² or more. The two small floating pieces of the first round (the
  Ø 80 Sydney stem start, the Ø 80 Singapore horn tip) are gone. Slice-based checks still flag
  slivers at the flat rim top; rays through those spots hit 5 mm of solid, so they are slicing
  artefacts.

## What the sweep found that is not perfect

* **The dial is tall on a small foot.** Its centre of mass sits 23–29 mm from the axis of a 12 mm
  foot (Ø 80: 11–13 mm on a 10.6 mm foot), and the dial is 4.5 mm taller than in the first round.
  It stands, but a brim of 5 to 8 mm is the honest advice and is in the README and the print notes.
* **A notch at the inner edge of the wing tip** at high latitude (Reykjavik, Anchorage). Cosmetic,
  about 4 mm; the first round's lump became a notch, it is not solved.
* **Within 8° of the equator** (Lagos, Singapore, Nairobi, Jakarta) the stand keeps the polar axis
  at 8° because a flatter stem cannot hold the dial. The dial itself is computed for the true latitude,
  so readings drift by up to about 12 minutes around the solstices (under 1 minute at the equinoxes).
  The API says so in its warnings; the design is documented for 27–66° anyway.
* **Low latitudes need a tall stem**: 77 mm at Mexico City, 97 mm at the equator, against 42–49 mm in
  Europe. It prints without supports (overhang ≤ 1.2 %) but is the visually heaviest part there.
* **Steeper wings cost a few equinox days**: partly shadowed days per year Stuttgart 48 → 50,
  Cairo 31 → 42, Rio 45 → 51, Ø 80 82 → 83 (the judges' count).
* **Numerals on the Ø 80 dial** sit close together (about a stroke apart) but do not touch.

## Per-place numbers

| Place | Lat | Ø mm | Stand tilt | Tip angle | Dial overhang | Dial CM off / foot r | Roller I wall | Roller overhang I / II | Stand h, overhang | Build s |
|---|---|---|---|---|---|---|---|---|---|---|
| reykjavik | +64.2 | 150 | 64.2° | 44° | 3.2% | 23.0 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 49.2 mm, 0.0% | 39 |
| anchorage | +61.2 | 150 | 61.2° | 46° | 3.2% | 23.0 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 48.1 mm, 0.2% | 36 |
| oslo | +59.9 | 150 | 59.9° | 48° | 3.2% | 23.5 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 47.6 mm, 0.2% | 33 |
| moscow | +55.8 | 150 | 55.8° | 51° | 3.5% | 23.4 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 45.9 mm, 0.4% | 31 |
| berlin | +52.5 | 150 | 52.5° | 53° | 3.6% | 23.7 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 44.3 mm, 0.6% | 26 |
| london | +51.5 | 150 | 51.5° | 54° | 3.5% | 23.9 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 43.8 mm, 0.6% | 27 |
| paris | +48.9 | 150 | 48.9° | 57° | 3.1% | 24.7 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 42.4 mm, 0.7% | 31 |
| newyork | +40.7 | 150 | 40.7° | 64° | 3.3% | 26.1 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 37.5 mm, 1.2% | 31 |
| beijing | +39.9 | 150 | 39.9° | 64° | 3.1% | 26.0 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 37.1 mm, 1.2% | 32 |
| tokyo | +35.7 | 150 | 35.7° | 63° | 2.8% | 27.0 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 45.4 mm, 1.2% | 28 |
| losangeles | +34.0 | 150 | 34.0° | 62° | 3.3% | 26.4 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 48.7 mm, 1.1% | 26 |
| cairo | +30.0 | 150 | 30.0° | 61° | 2.7% | 26.9 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 56.8 mm, 1.2% | 36 |
| delhi | +28.6 | 150 | 28.6° | 61° | 3.2% | 27.3 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 59.6 mm, 1.2% | 29 |
| mexicocity | +19.4 | 150 | 19.4° | 58° | 3.1% | 28.7 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 77.1 mm, 1.1% | 28 |
| lagos | +6.5 | 150 | 8.0° | 53° | 3.4% | 28.6 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 96.8 mm, 1.1% | 31 |
| singapore | +1.4 | 150 | 8.0° | 52° | 3.2% | 28.5 / 12.1 mm | 4.14 mm | 4.2% / 1.7% | 96.8 mm, 1.1% | 25 |
| nairobi | -1.3 | 150 | 8.0° | 68° | 2.9% | 29.2 / 12.1 mm | 5.55 mm | 1.4% / 2.6% | 96.8 mm, 0.5% | 32 |
| jakarta | -6.2 | 150 | 8.0° | 69° | 3.2% | 28.4 / 12.1 mm | 5.55 mm | 1.4% / 2.6% | 96.8 mm, 0.5% | 32 |
| lima | -12.1 | 150 | 12.1° | 70° | 2.8% | 28.1 / 12.1 mm | 5.55 mm | 1.4% / 2.6% | 90.2 mm, 0.4% | 30 |
| rio | -22.9 | 150 | 22.9° | 72° | 2.8% | 28.1 / 12.1 mm | 5.55 mm | 1.4% / 2.6% | 70.7 mm, 0.5% | 30 |
| johannesburg | -26.2 | 150 | 26.2° | 72° | 3.3% | 27.4 / 12.1 mm | 5.55 mm | 1.4% / 2.6% | 64.4 mm, 0.4% | 22 |
| sydney | -33.9 | 150 | 33.9° | 69° | 3.3% | 26.1 / 12.1 mm | 5.55 mm | 1.4% / 2.6% | 49.1 mm, 0.6% | 22 |
| buenosaires | -34.6 | 150 | 34.6° | 68° | 3.2% | 26.1 / 12.1 mm | 5.55 mm | 1.4% / 2.6% | 47.6 mm, 0.6% | 25 |
| wellington | -41.3 | 150 | 41.3° | 65° | 2.9% | 25.5 / 12.1 mm | 5.55 mm | 1.4% / 2.6% | 37.8 mm, 0.7% | 33 |
| puntaarenas | -53.2 | 150 | 53.2° | 33° | 2.5% | 25.2 / 12.1 mm | 5.55 mm | 1.4% / 2.6% | 44.6 mm, 0.6% | 42 |
| small singapore | +1.4 | 80 | 8.0° | 65° | 2.4% | 13.2 / 10.6 mm | 2.46 mm | 4.2% / 2.4% | 63.8 mm, 0.7% | 46 |
| small reykjavik | +64.2 | 80 | 64.2° | 66° | 2.3% | 10.8 / 10.6 mm | 2.46 mm | 4.2% / 2.4% | 29.9 mm, 0.2% | 45 |
| small sydney | -33.9 | 80 | 33.9° | 48° | 2.7% | 12.1 / 10.6 mm | 2.83 mm | 2.2% / 3.0% | 33.9 mm, 1.8% | 35 |

Columns: stand tilt is the polar axis angle the stand holds (floored at 8°); tip angle is how far the
assembly can be tilted before it falls; dial CM off / foot r is the horizontal offset of the dial's
centre of mass from its print foot against that foot's radius; build time measured with three builds
in parallel on a 4-core machine.
