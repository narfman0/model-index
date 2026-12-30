#!/usr/bin/env python3
"""Turn the scan cache into the public site: docs/catalog.json, docs/files.json, docs/thumbs/.

Identical files become one entry that lists every place it is stored, so a creator named on
only one copy is kept for all of them. overrides.json (sha -> {creator, title, hide}) wins
over anything worked out here.
"""
import collections
import filecmp
import json
import os
import re
import shutil
import sys
import time

CACHE = os.environ.get("CACHE", "/cache")
REPO = os.environ.get("REPO", "/repo")
DOCS = f"{REPO}/docs"
IMG = (".jpg", ".jpeg", ".png", ".webp", ".gif")
ARC = (".zip", ".rar", ".7z")
SITE = re.compile(r"(^|/)images/(tiny|small|medium|large|card)_(preview|thumb|display)_", re.I)  # see scan.py
MODEL = (".stl", ".obj", ".3mf", ".dae", ".lys", ".chitubox", ".ctb", ".scad", ".step", ".blend", ".ztl", ".psk", ".fbx")
GAMES = {"pokemon": "Pokémon"}

# Spellings of one creator, as found in folder and file names.
ALIAS = {
    "vod": "VOD", "station forge": "Station Forge", "stationforge": "Station Forge",
    "jmo": "JMO", "mrshnibbles": "mrshnibbles", "mrschnibbles": "mrshnibbles", "io_butov": "IO_Butov",
    "io butov": "IO_Butov", "strokemyunicornsunihorn": "StrokeMyUnicornsUnihorn", "gambody": "Gambody",
    "red makers": "Red Makers", "cyber forge": "Cyber Forge", "davidmartin": "DavidMartin",
    "karnageking": "KarnageKing", "leesedrenfort": "leesedrenfort", "psmini": "PSMini", "mrmcangry": "MrMcAngry",
}
# Folders under "other/" that are makers. Anything else there (unsorted, Forge) is not.
MAKERS = {"gambody", "vod", "strokemyunicornsunihorn", "stationforge", "station forge", "sky_and_dzen", "red makers",
          "mrmodulork", "mrmcangry", "mojodod", "meshbrain_lab", "martinletiec", "malus_ferox", "louiskim92",
          "kaitech", "jmo", "jimsbeanz", "j4studio", "io_butov", "ghamak", "geargutz", "forgemaster", "davidmartin"}
NOT_NAMES = re.compile(r"^(me|you|the|hand|thanks.*|unknown|anonym\w*|others?|a|an|and|default|.*followers.*|.*scale.*|"
                       r"pieces|\d+.*|.*supported.*|.*version.*|fdm|resin|copyright)$", re.I)


def ext(n):
    return os.path.splitext(n)[1].lower()


def norm(name):
    name = re.sub(r"\s+", " ", name.replace("+", " ")).strip(" .,:;-_'\"()[]")
    return ALIAS.get(name.lower(), name)


def ok(name):
    return bool(name) and 2 <= len(name) <= 48 and not NOT_NAMES.match(name) and "http" not in name.lower()


def from_docs(docs):
    """(creator, link, licence, title) from the readme and licence files."""
    text = "\n".join(re.sub(r"<style.*?</style>", "", v, flags=re.S) for v in docs.values())
    who = title = link = lic = rip = ""
    m = re.search(r"^\ufeff?(.{2,140}?) by (.{2,60}?) on Thingiverse: (https?://\S*?thing:\d+)", text, re.M)
    if m:
        title, who, link = m.groups()
    if not who:
        m = re.search(r"<h1>(.{2,160}) by (.{2,60}?)</h1>", text)
        if m:
            title, who = m.groups()
    if not who:
        m = re.search(r"Thingiverse user (.{2,60}?),? and is licen", text)
        who = m.group(1) if m else ""
    if not who:
        m = re.search(r"\bCreator:\s*((?:\{[^}]*\}\s*)+)", text)
        if m:
            who = " ".join(re.sub(r"\s*(%!s\(bool=)?true\)?\s*$", "", x).strip() for x in re.findall(r"\{([^}]*)\}", m.group(1)))
    if not who:
        m = re.search(r"^\s*(?:CREATOR|Created by|Designed by|Sculpted by|Author)\s*:?\s*\r?\n?\s*(\S[^\r\n]{1,40})\s*$", text, re.M | re.I)
        who = m.group(1) if m else ""
    m2 = re.match(r"\{([^}]*?)\s*%!s\(bool=true\)\}?$", who.strip())
    if m2:
        who = m2.group(1)
    if not who:
        m = re.search(r"\bripped by ([^,.\r\n]{2,40})", text, re.I)
        if m:
            rip = m.group(1).strip()
    if not link:
        m = re.search(r"(?:https?://)?(?:www\.)?thingiverse\.com/thing:(\d+)", text)
        link = f"https://www.thingiverse.com/thing:{m.group(1)}" if m else ""
    m = re.search(r"licen[sc]ed under ([^\r\n<]{2,60})|License:\s*([^\r\n<]{2,60})", text)
    if m:
        lic = (m.group(1) or m.group(2)).strip(" .")
    import html
    who = html.unescape(who)
    title = re.sub(r"^\{|\s*%!s\(bool=true\)\}?$", "", html.unescape(title).strip())
    who = norm(who) if ok(norm(who)) else f"{norm(rip)} (game rip)" if rip else ""
    return who, link, lic, title.strip()


def from_path(path):
    """Creator named in the file or folder name: (name, 'file' | 'folder' | '')."""
    parts = path.split("/")
    base = os.path.splitext(parts[-1])[0].replace("+", " ")
    for p in reversed(parts[:-1]):
        if p.lower() in MAKERS:
            return norm(p), "folder"
    for m in re.findall(r"\[([^\]]{2,40})\]", base):
        if ok(norm(m)):
            return norm(m), "file"
    m = re.search(r"(?:^|[\s_(-])by[\s_]+([A-Za-z][\w .&'-]{1,30}?)(?:\)|\s-\s|$)", base, re.I)
    if m and ok(norm(m.group(1))) and len(m.group(1).split()) <= 3:
        return norm(m.group(1)), "file"
    return "", ""


def titles(path):
    """(title, original name): files are mostly saved as "Unit_name it was published under"."""
    base = re.sub(r"[ -]?20\d{6}-\d+-\w+$", "", os.path.splitext(path.split("/")[-1])[0])  # download-site suffixes
    left, _, rest = base.partition("_")
    if len(left) > 3 and len(rest) > 3 and (re.search(r"[+ -]", rest) or " " in left) and not re.match(r"\d", rest):
        return tidy(left), "" if re.match(r"by\b", rest, re.I) else tidy(rest)
    return tidy(base), ""


def tidy(t):
    t = t.replace("+", " ").replace("_", " ")
    t = re.sub(r"\s*\[[^\]]*\]\s*$", "", t) or t
    if " " not in t and t.count("-") > 1:
        t = t.replace("-", " ")
    return re.sub(r"\s+", " ", t).strip()


SLOT = re.compile(r"^\d\d_|^(other|parts?|unsorted|troops|vehicles|bases|pokemon|animals|terrain|non-codex models|chapters)$", re.I)
SPLIT = re.compile(r"^(un)?support(ed)?( stls?)?$|^lychee|^lys$|^stls?$|^chitubox$", re.I)


def group_of(path):
    """Loose files that are parts of one model share its folder; None means the file stands alone."""
    parts = path.split("/")[:-1]
    while len(parts) > 2 and SPLIT.match(parts[-1]):
        parts.pop()
    if len(parts) < 3 or SLOT.match(parts[-1]):
        return None
    return "/".join(parts)


def main():
    with open(f"{CACHE}/hashes.json") as f:
        known = json.load(f)
    over = {}
    if os.path.exists(f"{REPO}/overrides.json"):
        with open(f"{REPO}/overrides.json") as f:
            over = json.load(f)
    raw = {}

    def rec(sha):
        if sha not in raw:
            try:
                with open(f"{CACHE}/raw/{sha}.json") as f:
                    raw[sha] = json.load(f)
            except (OSError, ValueError):
                raw[sha] = {"files": [], "docs": {}, "thumbs": 0, "kind": "none", "err": "not scanned"}
        return raw[sha]

    images = collections.defaultdict(list)
    archives, loose = collections.defaultdict(list), collections.defaultdict(list)
    for path, (size, mtime, sha) in sorted(known.items()):
        if ext(path) in IMG:
            images[os.path.dirname(path)].append((path, sha))
        elif ext(path) in ARC:
            archives[sha].append(path)
        else:
            loose[group_of(path) or path].append(path)

    squash = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())

    def beside(path):
        """Pictures saved next to a file under the same name."""
        s = squash(os.path.splitext(os.path.basename(path))[0])
        return [i for p, i in images[os.path.dirname(path)]
                if len(s) > 4 and (squash(os.path.splitext(os.path.basename(p))[0]).startswith(s))]

    items = []

    def add(sha, paths, size, mtime, files, docs, thumbs, kind, err, parts=None):
        o = over.get(sha, {})
        if o.get("hide"):
            return
        if o.get("pictures") is False:
            thumbs = []
        if os.path.exists(f"{REPO}/pictures/{sha}.webp"):
            thumbs, kind, err = [f"{sha}-m"] + thumbs[:3], "render", ""
        who, link, lic, title = from_docs(docs)
        how = "readme" if who else ""
        for p in paths:
            w, h = from_path(p)
            if w and not who:
                who, how = w, h
        if o.get("creator"):
            who, how = o["creator"], "set by hand"
        # The copy with the longest name usually says most about what it is.
        main_path = max(paths, key=lambda p: (len(p.split("/")[-1]) if parts is None else 0))
        bits = main_path.rstrip("/").split("/")
        name, alt = titles(main_path) if parts is None else (" / ".join(b for b in bits[2:] or bits[-1:] if not re.match(r"\d\d_|(other|unsorted)$", b) and b.lower() not in MAKERS) or bits[-1], "")
        if parts is None and len(bits) > 1 and re.match(r"(pre|un)?-?support(ed)?( stls?| files)?$|lychee|stls?$|files$|\d+$", name, re.I):
            name = f"{bits[-2]} / {name}"
        items.append(dict(
            id=sha, t=o.get("title") or name,
            o=title or alt, g=GAMES.get(bits[0], bits[0]), f=bits[1] if len(bits) > 2 or parts is not None and len(bits) > 1 else "",
            p=paths, s=size, d=time.strftime("%Y-%m-%d", time.gmtime(mtime)), c=who, h=how, u=link, l=lic,
            k=kind, th=thumbs, n=len(files) or 1, e=err, _files=files, _parts=parts))

    for sha, paths in archives.items():
        r = rec(sha)
        r["files"] = [f for f in r["files"] if not SITE.search(f[0])]
        side = [i for p in paths for i in beside(p) if rec(i)["thumbs"]][:2]
        th = [f"{i}-0" for i in dict.fromkeys(side)] + [f"{sha}-{n}" for n in range(r["thumbs"])]
        add(sha, paths, known[paths[0]][0], max(known[p][1] for p in paths), r["files"], r["docs"], th[:4],
            "photo" if side else r["kind"], r["err"])

    import hashlib
    for key, paths in loose.items():
        shas = [known[p][2] for p in paths]
        single = len(paths) == 1
        gid = shas[0] if single else hashlib.sha256("\n".join(sorted(shas)).encode()).hexdigest()
        side = [i for p in paths for i in beside(p) if rec(i)["thumbs"]]
        if not single:
            side += [i for d in sorted({os.path.dirname(p) for p in paths} | {key}) for _, i in images[d] if rec(i)["thumbs"]]
        shown = sorted((p for p in paths if rec(known[p][2])["thumbs"]),
                       key=lambda p: (bool(re.search(r"(?<!un)support", p, re.I)), -known[p][0]))
        th = [f"{i}-0" for i in dict.fromkeys(side)][:4]
        th = list(dict.fromkeys(th + [f"{known[p][2]}-0" for p in shown]))[:4]
        errs = [rec(s)["err"] for s in shas if rec(s)["err"]]
        rel = lambda p: p[len(key) + 1:]
        add(gid, paths if single else [key + "/"], sum(known[p][0] for p in paths), max(known[p][1] for p in paths),
            [] if single else [[rel(p), known[p][0], known[p][2]] for p in paths], {}, th,
            "photo" if side else "render" if th else "none", errs[0] if errs and not th else "",
            None if single else [[rel(p), known[p][0], known[p][2], rec(known[p][2])["thumbs"]] for p in paths])

    # One spelling per creator (DavikDesigns / davikdesigns / Davik Designs).
    key = lambda c: re.sub(r"[\W_]", "", c.lower())
    forms = collections.defaultdict(collections.Counter)
    for i in items:
        if i["c"]:
            forms[key(i["c"])][i["c"]] += 1
    for i in items:
        if i["c"] and i["h"] != "set by hand":
            i["c"] = forms[key(i["c"])].most_common(1)[0][0]

    # Creators already seen, found again as a whole word in names that say nothing else.
    seen = collections.Counter(i["c"] for i in items if i["c"])
    vocab = sorted((c for c in seen if len(re.sub(r"\W", "", c)) >= 6 and "game rip" not in c
                    and (re.search(r"[A-Z].*[A-Z]|\d|_", c) or " " in c)), key=len, reverse=True)
    pats = [(c, re.compile(r"(?<![a-z0-9])" + re.escape(c).replace("_", "[ _+-]").replace(r"\ ", "[ _+-]") + r"(?![a-z0-9])", re.I)) for c in vocab]
    pats += [(v, re.compile(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", re.I)) for k, v in ALIAS.items() if k in ("jmo", "psmini", "mrshnibbles")]
    for i in items:
        if not i["c"]:
            for c, pat in pats:
                if any(pat.search(p) for p in i["p"]):
                    i["c"], i["h"] = c, "file"
                    break

    items.sort(key=lambda i: (i["g"] != "Warhammer 40000", i["g"], i["f"], i["t"].lower()))
    if len(items) < 100:
        sys.exit(f"only {len(items)} entries: refusing to publish")

    # Models inside, for finding overlaps: written to the cache, not published.
    overlaps(items)

    os.makedirs(f"{DOCS}/thumbs", exist_ok=True)
    want = {t for i in items for t in i["th"]} | {f"{s}-0" for i in items for _, _, s, n in i["_parts"] or [] if n}
    short = lambda t: t[:20] + t[64:]
    keep = set()
    for t in want:
        s = short(t)
        dst = f"{DOCS}/thumbs/{s[:2]}/{s}.webp"
        keep.add(dst)
        src = (f"{REPO}/pictures/{t[:64]}.webp" if t.endswith("-m") else f"{CACHE}/thumbs/{t}.webp")
        if not os.path.exists(dst) or not filecmp.cmp(src, dst, shallow=False):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
    for p, _, fs in os.walk(f"{DOCS}/thumbs"):
        for f in fs:
            if os.path.join(p, f) not in keep:
                os.remove(os.path.join(p, f))

    files = {}
    for i in items:
        parts, fl = i.pop("_parts"), i.pop("_files")
        i["th"] = [short(t) for t in i["th"]]
        if parts:
            files[i["id"][:20]] = [[n, s, sha, short(f"{sha}-0") if th else ""] for n, s, sha, th in parts]
        elif fl:
            fl = sorted(fl, key=lambda f: (ext(f[0]) not in MODEL, f[0].lower()))
            files[i["id"][:20]] = [[f[0], f[1]] for f in fl[:400]]
        for k in [k for k, v in i.items() if v in ("", None, [])]:
            if k != "th":
                del i[k]
    for name, data in (("catalog", items), ("files", files)):
        with open(f"{DOCS}/{name}.json", "w") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"), sort_keys=name == "files")

    c = collections.Counter
    print(len(items), "entries;", "thumbs", dict(c(i.get("k") for i in items)))
    print("creator from", dict(c(i.get("h", "unknown") for i in items)))
    print("files with copies", sum(len(i["p"]) > 1 for i in items))
    for i in items:
        if not i["th"]:
            print("NO THUMB", i["p"][0], "|", i.get("e", ""))


def overlaps(items):
    sets = {}
    for i in items:
        s = {(f[1], f[2]) for f in i["_files"] if ext(f[0]) in MODEL and f[1] > 5000 and f[2]}
        if s:
            sets[i["id"]] = s
    inv = collections.defaultdict(set)
    for k, s in sets.items():
        for m in s:
            inv[m].add(k)
    out = []
    for k, s in sets.items():
        over = set.intersection(*(inv[m] for m in s)) - {k}
        if over:
            out.append({"id": k, "inside": sorted(o for o in over if len(sets[o]) > len(s)),
                        "same": sorted(o for o in over if len(sets[o]) == len(s))})
    with open(f"{CACHE}/overlaps.json", "w") as f:
        json.dump(out, f)


if __name__ == "__main__":
    main()
