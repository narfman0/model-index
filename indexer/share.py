#!/usr/bin/env python3
"""Turn a hash from the index into a download link that works for 3 days. Runs on the host.

  share.py HASH        upload the file (a loose-file set is zipped first) and print the link
  share.py --setup     create the private bucket; uploads in it are deleted after 4 days
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import zipfile

D = os.environ.get("D", "/media/data/other/model-index")
ART = os.environ.get("ART", "/media/data/Media/Art")
AWS = os.environ.get("AWS_DIR", "/media/data/other/aws")
BUCKET = os.environ.get("BUCKET", "narfman0-model-share")
DAYS = 3


def aws(*args, mount=None):
    cmd = ["docker", "run", "--rm", "-v", f"{AWS}:/root/.aws:ro"]
    if mount:
        cmd += ["-v", f"{mount}:/send:ro"]
    r = subprocess.run(cmd + ["amazon/aws-cli", "--profile", "personal", "--region", "us-east-1", *args], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"aws {args[0]} {args[1]} failed: {r.stderr.strip()[-400:]}")
    return r.stdout.strip()


def setup():
    aws("s3api", "create-bucket", "--bucket", BUCKET)
    aws("s3api", "put-public-access-block", "--bucket", BUCKET, "--public-access-block-configuration",
        "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true")
    rule = {"ID": "expire", "Status": "Enabled", "Filter": {}, "Expiration": {"Days": DAYS + 1},
            "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}}
    aws("s3api", "put-bucket-lifecycle-configuration", "--bucket", BUCKET, "--lifecycle-configuration", json.dumps({"Rules": [rule]}))
    print("ready:", BUCKET)


def load(p):
    with open(p) as f:
        return json.load(f)


def digest(p):
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def send(path, sha, name):
    ext = os.path.splitext(name)[1].lower()
    plain = re.sub(r'[^ -~]|["\\]', "_", name)
    disp = f"attachment; filename=\"{plain}\"; filename*=UTF-8''{urllib.parse.quote(name)}"
    url = f"s3://{BUCKET}/{sha}{ext}"
    aws("s3", "cp", "--only-show-errors", "--content-disposition", disp, "/send/" + os.path.basename(path), url, mount=os.path.dirname(path))
    link = aws("s3", "presign", url, "--expires-in", str(DAYS * 86400))
    print(f"{name} | {os.path.getsize(path) / 1e6:.0f} MB | sha256 {digest(path)}")
    print(link)


def main(want):
    want = want.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{12,64}", want):
        sys.exit("give at least the first 12 characters of a hash")
    known = load(f"{D}/cache/hashes.json")
    hits = {}
    for p, (_, _, sha) in known.items():
        if sha.startswith(want) and os.path.exists(os.path.join(ART, p)):
            hits.setdefault(sha, p)
    sets = [c for c in load(f"{D}/repo/docs/catalog.json") if c["id"].startswith(want) and c["p"][0].endswith("/")]
    if len(hits) + len(sets) != 1:
        sys.exit("no such model" if not hits and not sets else "more than one match, use the full hash")
    if hits:
        sha, p = next(iter(hits.items()))
        path = os.path.join(ART, p)
        if digest(path) != sha:
            sys.exit(f"the file changed since the last scan: {p}")
        return send(path, sha, os.path.basename(p))
    c = sets[0]
    folder = c["p"][0]
    name = os.path.basename(folder.rstrip("/")) + ".zip"
    with tempfile.TemporaryDirectory(dir=D) as t:
        with zipfile.ZipFile(f"{t}/set.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for f in load(f"{D}/repo/docs/files.json")[c["id"][:20]]:
                z.write(os.path.join(ART, folder, f[0]), f[0])
        send(f"{t}/set.zip", c["id"], name)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    setup() if sys.argv[1] == "--setup" else main(sys.argv[1])
