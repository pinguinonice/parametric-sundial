"""Assemble the hosted preview (a single HTML page with everything inlined)
from the site's own files, so the story, the styling and the viewer stay
one source.  Usage: python build_demo.py <out_dir>  (needs info.json and
meshes.json in out_dir)."""
import re
import sys
from pathlib import Path

here = Path(__file__).parent
out = Path(sys.argv[1])
html = (here / "index.html").read_text()
css = (here / "style.css").read_text()
i18n = (here / "i18n.js").read_text().replace("export ", "")
core = (here / "viewer-core.js").read_text().replace("export ", "")
app = (here / "app.js").read_text()
app = re.sub(r"^import .*?from '\./.*?';\n", "", app, flags=re.M)     # local imports are inlined
app = app.replace("import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';\n", "")
app = app.replace("import { STLLoader } from 'three/addons/loaders/STLLoader.js';\n", "")

body = html[html.index("<body>") + len("<body>"):html.index("<script type=\"module\" src=\"app.js\">")]
importmap = re.search(r"<script type=\"importmap\">.*?</script>", html, re.S).group(0)
fonts = re.search(r'<link rel="stylesheet" href="https://fonts\.googleapis\.com[^>]*>', html).group(0)
# the preview has no place card (html.static hides #where), so it needs its own head: the title and the demo lede, right above the dial
TODAY = '<section class="beat" id="today" hidden>'
DEMO_HEAD = TODAY + '\n  <div class="beat-head demo-only"><h1 data-i18n="title"></h1><p class="eyebrow" data-i18n="demoEyebrow"></p><p class="lede" data-i18n="demoLede"></p></div>'
demo_body = body.replace(TODAY, DEMO_HEAD, 1)
assert demo_body != body, "index.html no longer has the #today beat where the demo head goes"
page = f"""<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>The Sundial That Keeps Clock Time</title>
{fonts}
<style>
{css}
</style>
<script>document.documentElement.classList.add('static');</script>
{demo_body}
{importmap}
<script type="module">
import * as THREE from 'three';
import {{ OrbitControls }} from 'three/addons/controls/OrbitControls.js';
import {{ RoomEnvironment }} from 'three/addons/environments/RoomEnvironment.js';
import * as BufferGeometryUtils from 'three/addons/utils/BufferGeometryUtils.js';
import {{ GLTFLoader }} from 'three/addons/loaders/GLTFLoader.js';
import {{ STLLoader }} from 'three/addons/loaders/STLLoader.js';
{re.sub(r"^import .*$", "", core, flags=re.M)}
{i18n}
{app}
</script>
"""
(out / "index.html").write_text(page)
print("wrote", out / "index.html", len(page) // 1024, "KB")
