#!/usr/bin/env python3
"""Work out which library files are redundant, for the private review page.

Writes OUT/review.json. Nothing in the library is touched. Three kinds of claim, strictest first:
  same     byte-identical files
  inside   every file that matters in A is also in B (same size and CRC)
  version  same source page or mostly the same part names, but different contents: a person decides
"inside" is only claimed when both archives were read completely and the one being kept is undamaged.
"""
import collections
import json
import os
import re

CACHE = os.environ.get("CACHE", "/cache")
REPO = os.environ.get("REPO", "/repo")
OUT = os.environ.get("OUT", "/out")
ARC = (".zip", ".rar", ".7z")
SITE = re.compile(r"(^|/)images/(tiny|small|medium|large|card|tinycard)_(preview|thumb|display)_", re.I)
SIDE = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".txt", ".url", ".html", ".htm", ".md", ".ini", ".db", ".nfo", ".pdf",
        ".doc", ".docx", ".rtf", ".lnk", ".ds_store")
MESH = (".stl", ".obj", ".3mf")
WEAK = re.compile(r"reduced|low.?poly|low.?res|decimated|(?<![a-z])wip(?![a-z])|old.?version|broken|resized|copy of|\(\d\)$", re.I)


def ext(n):
    return os.path.splitext(n)[1].lower()


def base(n):
    return re.split(r"/| › ", n)[-1].lower()


def variants(a, b):
    """Different on purpose: supported/unsupported, or numbered sets of a series."""
    ta, tb = (" ".join(os.path.basename(p.rstrip("/")).lower() for p in n["paths"]) for n in (a, b))
    if ("unsupport" in ta) != ("unsupport" in tb) and "support" in ta and "support" in tb:
        return True
    num = lambda t: re.findall(r"(?:set|pack|part|release|week|vol)\W{0,2}(\d+)", t)
    return bool(num(ta) and num(tb) and num(ta) != num(tb))


def load(p, d=None):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


def main():
    cat = {i["id"]: i for i in load(f"{REPO}/docs/catalog.json")}
    parts = load(f"{REPO}/docs/files.json")
    check = load(f"{CACHE}/check.json")
    known = load(f"{CACHE}/hashes.json")
    disk = collections.defaultdict(list)
    for p, (_, _, s) in known.items():
        disk[s].append(p)

    N = {}
    for i, c in cat.items():
        loose_set = c["p"][0].endswith("/")
        if loose_set:
            raw, fl = {}, [[f[0], f[1], check.get(f[2], {}).get("crc", "")] for f in parts.get(i[:20], [])]
            damaged, whole = False, True
            # Paths come from the hash list: the published list leaves nothing out, but this is what gets moved.
            paths = c["p"]
        else:
            raw = load(f"{CACHE}/raw/{i}.json", {})
            fl = raw.get("files") or [[os.path.basename(c["p"][0]), c["s"], check.get(i, {}).get("crc", "")]]
            damaged = bool(check.get(i, {}).get("rc"))
            names = [f[0] for f in fl]
            inner = [n for n in names if ext(n) in ARC]
            opened = {n.rsplit(" › ", 1)[0] for n in names if " › " in n}
            whole = not damaged and all(n in opened for n in inner) and all(f[2] for f in fl if f[1])
            paths = sorted(disk[i])
        fl = [f for f in fl if not SITE.search(f[0]) and f[1]]
        body = [f for f in fl if ext(f[0]) not in SIDE and ext(f[0]) not in ARC]
        N[i] = dict(id=i, t=c["t"], o=c.get("o", ""), c=c.get("c", ""), u=c.get("u", ""), th=c["th"], s=c["s"], d=c["d"], f=c.get("f", ""), g=c["g"],
                    paths=paths, n=len(body), damaged=damaged, whole=whole and bool(body), kind=c.get("k", ""),
                    keys={(f[1], f[2]) for f in body}, body=body, set=loose_set,
                    weak=bool(WEAK.search(" ".join(os.path.basename(p.rstrip("/")) for p in paths))),
                    docs=len([f for f in fl if ext(f[0]) in SIDE]))

    inv = collections.defaultdict(set)
    for i, n in N.items():
        for k in n["keys"]:
            inv[k].add(i)

    inside = {}   # a -> entries holding everything a holds
    for i, n in N.items():
        if not n["whole"]:
            continue
        over = set.intersection(*(inv[k] for k in n["keys"])) - {i}
        over = {o for o in over if not N[o]["damaged"]}
        if over:
            inside[i] = over

    # ---- groups of certain duplicates: each redundant entry hangs off the largest entry that covers it
    def root(i):
        best = max(inside[i] | {i}, key=lambda o: (len(N[o]["keys"]), N[o]["whole"], bool(N[o]["c"]), N[o]["docs"], N[o]["s"], o))
        return best

    groups = collections.defaultdict(set)
    for i in inside:
        r = root(i)
        while r in inside and root(r) != r:
            r = root(r)
        groups[r] |= {r, i}
    for i, n in N.items():
        if len(n["paths"]) > 1:
            r = next((r for r, g in groups.items() if i in g), i)
            groups[r].add(i)
    certain = []
    for r, g in groups.items():
        order = sorted(g, key=lambda i: (i != r, -len(N[i]["keys"]), -N[i]["s"]))
        certain.append(order)

    # ---- probable versions of one model
    pair = collections.defaultdict(set)
    by_url = collections.defaultdict(list)
    for i, n in N.items():
        if n["u"]:
            by_url[re.sub(r"\D", "", n["u"])].append(i)
    dead = {i for g in certain for i in g[1:]}
    for ids in by_url.values():
        ids = [i for i in ids if i not in dead]
        for a in ids:
            for b in ids:
                if a < b:
                    pair[(a, b)].add("the same source page")
    generic = re.compile(r"^(head|body|torso|legs?|arms?|base|left|right|gun|sword|weapon|backpack|shield|cape|pauldron)?s?[ _-]?\w{0,2}\.\w+$")
    names = {i: {base(f[0]) for f in n["body"] if ext(f[0]) in MESH and f[1] > 20000 and not generic.match(base(f[0]))} for i, n in N.items()}
    who = collections.defaultdict(set)
    for i, s in names.items():
        for x in s:
            who[x].add(i)
    cnt = collections.Counter()
    for x, ids in who.items():
        if len(ids) <= 12:
            ids = sorted(i for i in ids if i not in dead)
            for k, a in enumerate(ids):
                for b in ids[k + 1:]:
                    cnt[(a, b)] += 1
    for (a, b), c in cnt.items():
        if N[a]["f"] != N[b]["f"]:
            continue
        small = min(len(names[a]), len(names[b]))
        if c / small >= 0.7 and (c >= 3 or len(names[a]) == len(names[b]) == c and N[a]["c"] == N[b]["c"]):
            pair[(a, b)].add("matching part names")
    for a, b in [p for p in pair if variants(N[p[0]], N[p[1]])]:
        del pair[(a, b)]
    link = collections.defaultdict(set)
    for (a, b) in pair:
        link[a].add(b)
        link[b].add(a)
    done, versions = set(), []
    for i in link:
        if i in done:
            continue
        g, todo = {i}, [i]
        while todo:
            for j in link[todo.pop()]:
                if j not in g:
                    g.add(j)
                    todo.append(j)
        done |= g
        order = sorted(g, key=lambda i: (N[i]["damaged"], N[i]["weak"], -N[i]["s"]))
        why = sorted({w for p, ws in pair.items() if p[0] in g for w in ws})
        versions.append((order, why))

    # ---- output: one card per file on disk
    def best(n):
        return sorted(n["paths"], key=lambda p: ("/other/" in p or "unsorted" in p.lower(), bool(WEAK.search(os.path.basename(p))),
                                                      not (n["c"] and n["c"].lower() in p.lower()), -len(os.path.basename(p))))

    def cards(order, mode):
        out = []
        keep = order[0]
        kept = best(N[keep])[0]
        for i in order:
            n = N[i]
            paths = best(n)
            for k, p in enumerate(paths):
                note, rem = [], False
                if n["damaged"]:
                    note.append("Damaged: part of this file can't be read")
                if n["weak"]:
                    note.append("Name suggests a reduced or older version")
                if not n["whole"] and not n["damaged"] and mode == "certain":
                    note.append("Has contents I couldn't fully check")
                if mode == "certain":
                    if k:
                        note.insert(0, "Byte-for-byte the same as " + os.path.basename(paths[0]))
                        rem = i == keep or keep in inside.get(i, ())
                    elif i != keep and i in inside:
                        rem = keep in inside[i]
                        if rem:
                            same = N[keep]["keys"] == n["keys"]
                            note.insert(0, ("Same models as " if same else "All of its models are also in ") + os.path.basename(kept.rstrip("/")))
                    if rem and p.split("/")[:-1] != kept.rstrip("/").split("/")[:-1]:
                        note.append("Filed in a different folder from the one kept")
                else:
                    big = N[max(order, key=lambda j: N[j]["s"])]
                    if n is not big:
                        common = names[i] & names[big["id"]]
                        a = sum(f[1] for f in n["body"] if base(f[0]) in common)
                        b = sum(f[1] for f in big["body"] if base(f[0]) in common)
                        if common and b and ext(next(iter(common))) == ".stl" and a / b < 0.7:
                            note.append(f"Matching parts have about {round(100 * a / b)}% of the detail of {os.path.basename(big['paths'][0].rstrip('/'))}")
                out.append(dict(p=p, id=i, t=n["t"], o=n["o"], c=n["c"], u=n["u"], th=n["th"][:3], s=n["s"], d=n["d"], n=n["n"],
                                x=n["docs"], note=note, rm=rem, eq=mode == "certain" and N[keep]["whole"] and n["keys"] == N[keep]["keys"], bad=n["damaged"], set=n["set"]))
        return out

    G = []
    for order in certain:
        cs = cards(order, "certain")
        if len(cs) < 2:
            continue
        G.append(dict(k="same", f=N[order[0]]["f"] or N[order[0]]["g"], cards=cs, save=sum(c["s"] for c in cs if c["rm"])))
    for order, why in versions:
        cs = cards(order, "version")
        G.append(dict(k="damaged" if any(c["bad"] for c in cs) else "version", f=N[order[0]]["f"] or N[order[0]]["g"], cards=cs, why=" and ".join(why), save=sum(c["s"] for c in cs) - max(c["s"] for c in cs)))
    grouped = {c["p"] for g in G for c in g["cards"]}
    lone = [n for n in N.values() if n["damaged"] and not set(n["paths"]) & grouped]
    for n in lone:
        G.append(dict(k="damaged", f=n["f"] or n["g"], cards=cards([n["id"]], "version"), save=n["s"]))
    G.sort(key=lambda g: ({"same": 0, "version": 1, "damaged": 2}[g["k"]], -g["save"]))
    for g in G:
        g["id"] = g["k"] + ":" + g["cards"][0]["id"][:16]
    os.makedirs(OUT, exist_ok=True)
    with open(f"{OUT}/review.json.tmp", "w") as f:
        json.dump(G, f, ensure_ascii=False)
    os.replace(f"{OUT}/review.json.tmp", f"{OUT}/review.json")
    c = collections.Counter(g["k"] for g in G)
    print(dict(c), "largest", sorted((len(g["cards"]) for g in G), reverse=True)[:12])
    print("suggested removals", sum(x["rm"] for g in G for x in g["cards"]), round(sum(x["s"] for g in G for x in g["cards"] if x["rm"]) / 1e9, 1), "GB")


if __name__ == "__main__":
    main()
