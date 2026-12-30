#!/usr/bin/env python3
"""Scan a model library: hash every file, list archive contents, make thumbnails.

Reads the library only. Results are cached by SHA-256 in CACHE/raw/<sha>.json with
CACHE/thumbs/<sha>-N.webp, so renames and moves cost nothing on the next run.

  scan.py                 scan everything new
  scan.py --one PATH SHA  worker: process one file (run in its own process, because
                          a bad mesh can crash or exhaust the renderer)
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed

ART = os.environ.get("ART", "/art")
CACHE = os.environ.get("CACHE", "/cache")
FOLDERS = os.environ.get("FOLDERS", "Warhammer 40000,Dungeons and Dragons,pokemon,Animals").split(",")
WORKERS = int(os.environ.get("WORKERS", "3"))
VERSION = 1  # raise to redo every thumbnail

IMG = (".jpg", ".jpeg", ".png", ".webp", ".gif")
MESH = (".stl", ".obj", ".3mf")
ARC = (".zip", ".rar", ".7z")
MODEL = MESH + (".lys", ".chitubox", ".ctb", ".scad", ".step", ".blend", ".ztl")
# Some downloads carry the web page's own images, several sizes each and often named .stl. "preview"
# ones show this model; "display" ones can be anything on the page, other people's avatars included.
SITE = re.compile(r"(^|/)images/(tiny|small|medium|large|card)_(preview|thumb|display)_", re.I)
JUNK = re.compile(r"__MACOSX|(^|/)\._")
NOT_PREVIEW = re.compile(r"logo|banner|patreon|licen[sc]e|qr.?code|icon|thumbs\.db|texture|normal.?map|albedo|roughness|diffuse|_nrm|_spec", re.I)
GOOD = re.compile(r"render|preview|cover|main|title|promo|assembled|full|front|complete|all|squad|painted", re.I)
WEAK = re.compile(r"base|part|head|arm|leg|weapon|support|scale|size|print|instruct|guide|assembl[ey]|explod|bits|back|rear|bottom", re.I)
SUPPORTED = re.compile(r"(?<!un)(?<!un-)(?<!un_)(?<!un )support|(^|[/_ ])sup([/_ .]|$)", re.I)
README = re.compile(r"(readme|licen[sc]e|attribution|credit)[^/]*\.(txt|html?|md)$", re.I)
MAX_MESH = {".stl": 700e6, ".obj": 260e6, ".dae": 260e6, ".3mf": 40e6}
MAX_NESTED = 2.5e9


def ext(name):
    return os.path.splitext(name)[1].lower()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


# ---------- archives ----------

def listing(path):
    """[(name, size, crc)] for the files in an archive. Damaged archives give what is readable."""
    r = subprocess.run(["7z", "l", "-slt", "-p-", "--", path], capture_output=True, text=True, errors="replace")
    out = []
    body = r.stdout.split("\n----------\n", 1)
    for block in (body[1] if len(body) > 1 else "").split("\n\n"):
        d = dict(line.split(" = ", 1) for line in block.splitlines() if " = " in line)
        name = d.get("Path")
        if not name or d.get("Folder") == "+" or d.get("Attributes", "").startswith("D") or JUNK.search(name):
            continue
        out.append((name, int(d.get("Size") or 0), d.get("CRC", "")))
    err = ""
    if r.returncode:
        text = (r.stdout + r.stderr)
        err = "password protected" if "password" in text.lower() else "damaged archive"
    return out, err


def extract(path, names, dest):
    """Extract the named files. Returns {name: extracted path} for the ones that came out."""
    if not names:
        return {}
    with tempfile.NamedTemporaryFile("w", suffix=".lst", dir=dest, delete=False) as f:
        f.write("\n".join(names))
    subprocess.run(["7z", "x", "-y", "-p-", "-spd", "-scsUTF-8", f"-o{dest}/x", f"-i@{f.name}", "--", path],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    got = {}
    for n in names:
        p = os.path.join(dest, "x", n)
        if os.path.isfile(p) and not os.path.islink(p) and os.path.getsize(p):
            got[n] = p
    missing = [n for n in names if n not in got]
    if missing and ext(path) == ".zip":  # odd filename encodings
        try:
            with zipfile.ZipFile(path) as z:
                for i, n in enumerate(missing):
                    if n in z.NameToInfo:
                        p = os.path.join(dest, f"z{i}{ext(n)}")
                        with z.open(n) as a, open(p, "wb") as b:
                            shutil.copyfileobj(a, b)
                        got[n] = p
        except Exception:
            pass
    return got


# ---------- pictures ----------

def webp(im, size=400):
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(im)
    if im.mode != "RGB":
        im = im.convert("RGBA")
        box = im.getchannel("A").getbbox()  # small model on a big clear canvas
        if box and (box[2] - box[0]) > 40 and (box[3] - box[1]) > 40:
            pad = max(box[2] - box[0], box[3] - box[1]) // 20
            im = im.crop((max(0, box[0] - pad), max(0, box[1] - pad), min(im.width, box[2] + pad), min(im.height, box[3] + pad)))
        bg = Image.new("RGBA", im.size, (38, 40, 46, 255))
        bg.alpha_composite(im)
        im = bg.convert("RGB")
    im.thumbnail((size, size))
    b = io.BytesIO()
    im.save(b, "WEBP", quality=74, method=5)  # re-encoding also drops EXIF
    return b.getvalue()


def is_img(name):
    return ext(name) in IMG or bool(SITE.search(name))


def stem(name):
    name = SITE.sub("/", name)
    return re.sub(r"[^a-z0-9]", "", os.path.splitext(os.path.basename(name))[0].lower())


def photo_rank(name, mesh_stems=()):
    base = os.path.basename(name)
    s = 0
    if stem(name) not in mesh_stems:  # sites add one automatic picture per part, named after it
        s += 3
    if GOOD.search(base):
        s += 2
    if WEAK.search(base):
        s -= 2
    if re.search(r"(^|/)images?/", name, re.I):
        s += 1
    return -s


def photos(paths, limit=4):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 250_000_000
    good, small = [], []
    for p in paths:
        try:
            im = Image.open(p)
            w, h = im.size
            (good if min(w, h) >= 220 and 0.35 <= w / h <= 2.8 else small).append(webp(im))
        except Exception:
            continue
        if len(good) >= limit:
            break
    return (good or small)[:limit]


def load_mesh(path):
    import numpy as np
    import pyvista as pv
    if ext(path) == ".stl":
        # Read binary STL directly: the library reader merges points, which needs many times the
        # memory, and takes files whose header is off by a few bytes for text.
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            n = int.from_bytes(f.read(84)[80:84], "little")
        if n and 84 + 50 * n <= size:
            tri = np.memmap(path, dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")], mode="r", offset=84, shape=(n,))
            pts = np.array(tri["v"]).reshape(-1, 3)
            bad = ~np.isfinite(pts).all(axis=1)
            if bad.any():
                pts[bad] = pts[~bad][0]
            return pv.PolyData.from_regular_faces(pts, np.arange(3 * n).reshape(-1, 3))
    if ext(path) == ".dae":  # skinned models are not in the scene graph, so take the geometry itself
        import collada
        c = collada.Collada(path, ignore=[collada.common.DaeUnsupportedError, collada.common.DaeBrokenRefError])
        v, i, at = [], [], 0
        for g in c.geometries:
            for q in g.primitives:
                q = q.triangleset() if hasattr(q, "triangleset") else q
                v.append(q.vertex)
                i.append(q.vertex_index.reshape(-1, 3) + at)
                at += len(q.vertex)
        v = np.concatenate(v)
        if "Y" in str(c.assetInfo.upaxis):
            v = np.c_[v[:, 0], -v[:, 2], v[:, 1]]
        return pv.PolyData.from_regular_faces(v, np.concatenate(i))
    if ext(path) == ".3mf":
        import trimesh
        t = trimesh.load(path, force="mesh")
        return pv.PolyData(np.asarray(t.vertices), np.c_[np.full(len(t.faces), 3), t.faces].ravel())
    m = pv.read(path)
    if isinstance(m, pv.MultiBlock):
        m = m.combine().extract_surface()
    return m


def render(path, y_up=False):
    import pyvista as pv
    from PIL import Image
    pv.OFF_SCREEN = True
    m = load_mesh(path)
    if not m.n_cells:
        raise ValueError("empty mesh")
    p = pv.Plotter(off_screen=True, window_size=(800, 800), lighting="three lights")
    p.set_background("#26282e")
    p.add_mesh(m, color="#b9bec8", smooth_shading=False, specular=0.15)
    if y_up:
        p.view_vector((0.55, 0.45, 1), viewup=(0, 1, 0))
    else:
        p.view_vector((0.55, -1, 0.45), viewup=(0, 0, 1))
    p.camera.zoom(1.25)
    im = Image.fromarray(p.screenshot(return_img=True))
    p.close()
    return webp(im), int(m.n_cells)


def varied(mesh, n):
    """Largest n parts, passing over copies and near-identical variants while others remain."""
    mesh = sorted(mesh, key=lambda m: -m[1])
    pick = []
    for m in mesh:
        if len(pick) < n and all(abs(m[1] - q[1]) > 0.04 * q[1] for q in pick):
            pick.append(m)
    pick += [m for m in mesh if m not in pick][:n - len(pick)] if len(pick) < min(n, 2) else []
    return [m[0] for m in pick]


def lychee(path):
    """The preview picture a Lychee scene file carries."""
    with open(path, "rb") as f:
        d = f.read()
    best = b""
    at = d.find(b"\x89PNG\r\n")
    while at >= 0:
        end = d.find(b"IEND", at)
        if end < 0:
            break
        best = max(best, d[at:end + 8], key=len)
        at = d.find(b"\x89PNG\r\n", end)
    from PIL import Image
    return [webp(Image.open(io.BytesIO(best)))] if best else []


def spread(items, n):
    return items if len(items) <= n else [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)]


# ---------- one file ----------

def handle(path, tmp, depth=0):
    files, err = listing(path)
    rec = {"files": [list(f) for f in files], "docs": {}, "kind": "none", "err": err}
    names = [f[0] for f in files]
    models = [f for f in files if not is_img(f[0])]
    game_rip = any(ext(n) in (".dae", ".smd", ".fbx", ".psk", ".3ds", ".max") for n in names)

    stems = {stem(n) for n, _, _ in models if ext(n) in MODEL}
    rank = lambda n: photo_rank(n, stems)
    imgs = [n for n, s, _ in files if is_img(n) and s > 6000 and not NOT_PREVIEW.search(n)]
    if any(SITE.search(n) for n in imgs):
        imgs = [n for n in imgs if "/large_preview_" in f"/{n}"]
    if game_rip and any(ext(n) in MESH + (".dae",) for n in names):
        imgs = []  # pictures beside game-format files are textures
    imgs = sorted(imgs, key=rank)
    best = [n for n in imgs if rank(n) == rank(imgs[0])] if imgs else []
    imgs = (spread(best, 4) + [n for n in imgs if n not in spread(best, 4)])[:8]

    mesh = [(n, s) for n, s, _ in models if ext(n) in MESH and 0 < s < MAX_MESH[ext(n)]]
    plain = [m for m in mesh if not SUPPORTED.search(m[0])]
    if not mesh:
        mesh = [(n, s) for n, s, _ in files if ext(n) == ".dae" and 0 < s < MAX_MESH[".dae"]]
    packed = sum(s for n, s, _ in files if ext(n) in ARC)
    if sum(m[1] for m in mesh) < 0.03 * packed:
        mesh = []  # a stand-in part ("files are in the rar"); the real ones are in the inner archive
    mesh = varied([m for m in plain if m in mesh] or mesh, 4)
    docs = [n for n, s, _ in files if README.search(n) and s < 300_000][:6]

    d = tempfile.mkdtemp(dir=tmp)
    got = extract(path, docs + imgs, d)
    for n in docs:
        if n in got:
            with open(got[n], "rb") as f:
                rec["docs"][n] = f.read(20000).decode("utf8", "replace")
    thumbs = photos([got[n] for n in imgs if n in got])
    if thumbs:
        rec["kind"] = "photo"
    elif mesh:
        got = extract(path, mesh, d)
        for n in mesh:
            if n not in got:
                continue
            try:
                thumbs.append(render(got[n], y_up=game_rip and ext(n) == ".obj" and not n.lower().endswith("out.obj"))[0])
            except Exception as x:
                rec["err"] = rec["err"] or f"{type(x).__name__}: {x}"[:120]
        if thumbs:
            rec["kind"] = "render"
    scenes = [n for n, s, _ in files if ext(n) == ".lys" and s < 400e6]
    if not thumbs and scenes and not mesh:
        got = extract(path, spread(scenes, 4), d)
        for f in got.values():
            thumbs += lychee(f)
        if thumbs:
            rec["kind"] = "photo"
    shutil.rmtree(d, ignore_errors=True)

    if depth < 2:
        inner = [(n, s) for n, s, _ in files if ext(n) in ARC and s < MAX_NESTED]
        inner.sort(key=lambda a: bool(SUPPORTED.search(a[0])))
        for n, _ in inner[:12]:
            if thumbs and len(rec["files"]) > 400:
                break
            d = tempfile.mkdtemp(dir=tmp)
            got = extract(path, [n], d)
            if n in got:
                sub, st = handle(got[n], tmp, depth + 1)
                rec["files"] += [[f"{n} › {a}", s, c] for a, s, c in sub["files"]]
                for k, v in sub["docs"].items():
                    rec["docs"].setdefault(f"{n} › {k}", v)
                if not thumbs or rec["kind"] == "nested":
                    if st:
                        thumbs = (thumbs + st[:2])[:4]
                        rec["kind"] = "nested"
            shutil.rmtree(d, ignore_errors=True)
    return rec, thumbs


def one(path, sha):
    tmp = tempfile.mkdtemp(dir=f"{CACHE}/tmp")
    t = time.time()
    try:
        if ext(path) in ARC:
            rec, thumbs = handle(path, tmp)
        else:
            rec, thumbs = {"files": [], "docs": {}, "kind": "none", "err": ""}, []
            if ext(path) in MESH:
                try:
                    im, rec["tris"] = render(path)
                    thumbs, rec["kind"] = [im], "render"
                except Exception as x:
                    rec["err"] = f"{type(x).__name__}: {x}"[:120]
            elif ext(path) == ".lys":
                thumbs = lychee(path)
                rec["kind"] = "photo" if thumbs else "none"
            elif ext(path) in IMG:
                thumbs = photos([path])
                rec["kind"] = "photo" if thumbs else "none"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    save(sha, path, rec, thumbs, t)


def save(sha, path, rec, thumbs, t):
    for i, b in enumerate(thumbs):
        with open(f"{CACHE}/thumbs/{sha}-{i}.webp", "wb") as f:
            f.write(b)
    rec.update(v=VERSION, sha=sha, size=os.path.getsize(path), thumbs=len(thumbs), secs=round(time.time() - t, 1))
    with open(f"{CACHE}/raw/{sha}.json.tmp", "w") as f:
        json.dump(rec, f, ensure_ascii=False)
    os.replace(f"{CACHE}/raw/{sha}.json.tmp", f"{CACHE}/raw/{sha}.json")


def done(sha):
    try:
        with open(f"{CACHE}/raw/{sha}.json") as f:
            return json.load(f).get("v") == VERSION
    except (OSError, ValueError):
        return False


def main():
    for d in ("raw", "thumbs", "tmp"):
        os.makedirs(f"{CACHE}/{d}", exist_ok=True)
    try:
        with open(f"{CACHE}/hashes.json") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    todo, now = [], {}
    for folder in FOLDERS:
        if not os.path.isdir(os.path.join(ART, folder)):
            sys.exit(f"library folder missing: {folder}")  # never publish an empty index
        for p, _, fs in os.walk(os.path.join(ART, folder)):
            for f in fs:
                if ext(f) in ARC + MODEL + IMG and not f.startswith("._"):
                    q = os.path.join(p, f)
                    if not os.path.islink(q):
                        todo.append(q)
    t0 = time.time()
    for q in sorted(todo):
        st = os.stat(q)
        rel = os.path.relpath(q, ART)
        key = [st.st_size, int(st.st_mtime)]
        prev = old.get(rel)
        now[rel] = prev if prev and prev[:2] == key else key + [sha256(q)]
    with open(f"{CACHE}/hashes.json", "w") as f:
        json.dump(now, f, ensure_ascii=False)
    print(f"{len(now)} files hashed or known in {time.time()-t0:.0f}s", flush=True)

    jobs = {}
    for rel, (_, _, sha) in now.items():
        if sha not in jobs and not done(sha):
            jobs[sha] = os.path.join(ART, rel)
    print(f"{len(jobs)} to process with {WORKERS} workers", flush=True)

    def run(sha, path):
        why = ""
        try:
            r = subprocess.run([sys.executable, __file__, "--one", path, sha], capture_output=True, text=True, timeout=1500)
            if r.returncode:
                why = f"worker exit {r.returncode}: " + (r.stderr.strip().splitlines() or [""])[-1][:120]
        except subprocess.TimeoutExpired:
            why = "timed out"
        if why:
            files, _ = listing(path) if ext(path) in ARC else ([], "")
            save(sha, path, {"files": [list(f) for f in files], "docs": {}, "kind": "none", "err": why}, [], time.time())
        return path, why

    with ThreadPoolExecutor(WORKERS) as ex:
        futures = [ex.submit(run, s, p) for s, p in jobs.items()]
        again = []
        for i, f in enumerate(as_completed(futures), 1):
            path, why = f.result()
            if why:
                again.append(path)
            if i % 100 == 0:
                print(f"{i}/{len(jobs)} {time.time()-t0:.0f}s", flush=True)
    for path in again:  # usually memory: big meshes at the same time. One at a time works.
        _, why = run(now[os.path.relpath(path, ART)][2], path)
        if why:
            print("FAILED", os.path.relpath(path, ART), "|", why, flush=True)
    shutil.rmtree(f"{CACHE}/tmp", ignore_errors=True)
    print(f"scan finished in {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--one":
        one(sys.argv[2], sys.argv[3])
    else:
        main()
