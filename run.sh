#!/bin/bash
# Nightly: scan the library, rebuild the page, push if anything changed.
# Expects this checkout at $D/repo, a write deploy key at $D/ssh/id_ed25519, and the
# model-index image (docker build -t model-index indexer).
set -euo pipefail
D=${D:-/media/data/other/model-index}
ART=${ART:-/media/data/Media/Art}
cd "$D/repo"
export GIT_SSH_COMMAND="ssh -i $D/ssh/id_ed25519 -o IdentitiesOnly=yes"
git pull -q --rebase --autostash
box() {
  docker run --rm --network none --user "$(id -u):$(id -g)" --cpus 6 --memory 6g \
    -v "$ART:/art:ro" -v "$D/cache:/cache" -v "$D/repo:/repo" -v "$D/review:/out" model-index nice python "/repo/indexer/$1"
}
date
box scan.py 2>&1 | grep -v "WARN|"
box build.py
box check.py
box review.py
git add docs overrides.json
if git diff --cached --quiet; then echo "no changes"; exit 0; fi
git commit -qm "Update index: $(python3 -c 'import json;print(len(json.load(open("docs/catalog.json"))))') entries"
git push -q
echo "pushed $(git rev-parse --short HEAD)"
