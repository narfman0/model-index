#!/usr/bin/env python3
"""Move what was marked "remove" on the review page out of the library. Runs on the host.

  apply.py                       show what would happen
  apply.py --apply               move the files to HOLD, write an undo log, carry credits over
  apply.py --undo HOLD/undo.json put everything back

Nothing is deleted. A certain duplicate is only moved while a full copy of it stays behind.
"""
import collections
import json
import os
import sys
import time

D = os.environ.get("D", "/media/data/other/model-index")
ART = os.environ.get("ART", "/media/data/Media/Art")
HOLD = os.environ.get("HOLD", time.strftime("/media/data/dl/replaced-%Y-%m-%d/models"))


def load(p, default=None):
    try:
        with open(p) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(p, data):
    with open(p + ".tmp", "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def undo(log):
    for old, new in reversed(load(log)):
        if os.path.exists(old):
            sys.exit(f"already there, stopping: {old}")
        os.makedirs(os.path.dirname(old), exist_ok=True)
        os.rename(new, old)
    print("restored", len(load(log)), "files")


def main():
    go = "--apply" in sys.argv
    groups = load(f"{D}/review/review.json")
    marks = load(f"{D}/review/decisions.json", {})
    known = load(f"{D}/cache/hashes.json")
    cat = {i["id"]: i for i in load(f"{D}/repo/docs/catalog.json")}
    parts = load(f"{D}/repo/docs/files.json")
    over = load(f"{D}/repo/overrides.json", {})
    gone = {p for p, m in marks.items() if m == "remove"}
    moves, skipped, freed = {}, [], 0
    credit = collections.defaultdict(list)

    for g in groups:
        stay = [c for c in g["cards"] if c["p"] not in gone]
        for c in g["cards"]:
            if c["p"] not in gone:
                continue
            if g["k"] == "same" and not (c["rm"] and g["cards"][0]["p"] not in gone):
                # Not covered by the copy that stays (or that copy is going too): fine only if a byte-identical one stays.
                if not any(k["id"] == c["id"] for k in stay):
                    skipped.append((c["p"], "no full copy would be left"))
                    continue
            files = [c["p"] + f[0] for f in parts[c["id"][:20]]] if c["set"] else [c["p"]]
            bad = ""
            for f in files:
                st = os.stat(os.path.join(ART, f)) if os.path.exists(os.path.join(ART, f)) else None
                if f not in known or not st or [st.st_size, int(st.st_mtime)] != known[f][:2]:
                    bad = "changed since the last scan"
            if bad:
                skipped.append((c["p"], bad))
                continue
            for f in files:
                if f not in moves:
                    moves[f] = os.path.join(HOLD, f)
                    freed += known[f][0]
            if g["k"] == "same" and stay:
                credit[stay[0]["id"]].append(c)

    # A file refused in one group must not leave through another.
    refused = {p for p, _ in skipped}
    moves = {f: t for f, t in moves.items() if f not in refused and not any(p.endswith("/") and f.startswith(p) for p in refused)}
    for f, t in moves.items():
        if os.path.exists(t):
            sys.exit(f"already in the holding folder, stopping: {t}")

    for sha, cards in credit.items():
        item, o = cat.get(sha), dict(over.get(sha, {}))
        if not item:
            continue
        names = list(dict.fromkeys(c["c"] for c in cards if c["c"]))
        who = o.get("creator") or item.get("c") or (names[0] if names else "")
        also = [n for n in dict.fromkeys(o.get("also", []) + names) if n.lower() != who.lower()]
        if who and item.get("h") != "readme":
            o["creator"] = who
        if also:
            o["also"] = also
        if o:
            over[sha] = o

    for f in sorted(moves):
        print("move" if go else "would move", f)
    for p, why in skipped:
        print("SKIPPED", p, "|", why)
    print(len(moves), "files,", round(freed / 1e9, 1), "GB;", len(skipped), "skipped;", "holding folder", HOLD)
    if not go or not moves:
        return
    os.makedirs(HOLD, exist_ok=True)
    log = f"{HOLD}/undo.json"
    if os.path.exists(log):
        log = f"{HOLD}/undo-{int(time.time())}.json"
    save(log, [[os.path.join(ART, f), t] for f, t in moves.items()])  # written first, so a crash can be undone by hand
    done = []
    for f, t in moves.items():
        os.makedirs(os.path.dirname(t), exist_ok=True)
        os.rename(os.path.join(ART, f), t)
        done.append([os.path.join(ART, f), t])
    save(log, done)
    save(f"{D}/repo/overrides.json", over)
    print("undo log:", log)


if __name__ == "__main__":
    if "--undo" in sys.argv:
        undo(sys.argv[sys.argv.index("--undo") + 1])
    else:
        main()
