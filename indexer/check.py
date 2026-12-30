"""Test every archive for damage and take the CRC32 of loose files. Read-only; results by hash."""
import json, os, subprocess, zlib
from concurrent.futures import ThreadPoolExecutor
ART, C = "/art", "/cache"
known = json.load(open(f"{C}/hashes.json"))
try:
    out = json.load(open(f"{C}/check.json"))
except (OSError, ValueError):
    out = {}
jobs = {}
for p, (_, _, sha) in known.items():
    if sha not in out:
        jobs[sha] = p


def run(job):
    sha, p = job
    q = os.path.join(ART, p)
    if p.lower().endswith((".zip", ".rar", ".7z")):
        r = subprocess.run(["7z", "t", "-p-", "-bd", "--", q], capture_output=True, text=True, errors="replace")
        bad = [l.strip()[:200] for l in (r.stdout + r.stderr).splitlines() if l.startswith("ERROR") or "Unexpected end" in l]
        return sha, {"rc": r.returncode, "bad": len(bad), "msg": bad[:3]}
    c = 0
    with open(q, "rb") as f:
        while b := f.read(1 << 22):
            c = zlib.crc32(b, c)
    return sha, {"crc": f"{c:08X}"}


with ThreadPoolExecutor(5) as ex:
    for i, (sha, r) in enumerate(ex.map(run, jobs.items()), 1):
        out[sha] = r
        if i % 300 == 0:
            print(i, len(jobs), flush=True)
            json.dump(out, open(f"{C}/check.json", "w"))
json.dump(out, open(f"{C}/check.json", "w"))
paths = {}
for p, (_, _, s) in known.items():
    paths.setdefault(s, p)
for s, r in out.items():
    if r.get("rc"):
        print("BAD", r["rc"], paths.get(s), r["msg"][:1], flush=True)
print("done", flush=True)
