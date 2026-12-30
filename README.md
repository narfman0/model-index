# model-index

A searchable page of the 3D-print models in my library: names, creators, thumbnails, sizes and SHA-256 hashes.

**Page:** https://narfman0.github.io/model-index/

The model files are not in this repository and are not hosted on the page. Models and preview pictures belong to their creators; where a creator is known, the entry names them and links to the source. If something of yours is listed and you want it removed, open an issue.

## How it works

- `indexer/scan.py` reads the library (never writes to it), hashes every file, lists what is inside each archive and makes up to four thumbnails: the creator's own pictures if the archive has any, otherwise renders of the largest parts. Results are cached by hash, so moving or renaming a file costs nothing.
- `indexer/build.py` merges identical files into one entry, works out the creator (readme, then file name, then folder) and writes `docs/`.
- `run.sh` does both every night and pushes if something changed.

## Duplicates

`indexer/check.py` tests every archive for damage and `indexer/review.py` groups redundant files. `review/` is a small private web page for marking what to keep; it is not part of the public site. `indexer/apply.py` then moves the marked files to a holding folder with an undo log. It never deletes, and it refuses to move a certain duplicate unless a full copy stays.

## Fixing an entry

Add it to `overrides.json` under its full SHA-256 (or set ID):

```json
{"<sha256>": {"creator": "Name", "title": "Better title", "hide": false}}
```

`"hide": true` leaves an entry out of the page, and `"pictures": false` lists it without thumbnails. To supply a picture for something the scanner cannot draw (Blender files, for example), save it as `pictures/<sha256>.webp`.

## Licence

The code is MIT. That does not cover the thumbnails or anything else made by the models' creators.
