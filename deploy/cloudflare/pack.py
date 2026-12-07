"""Turn a built site into what gets uploaded: each page gzipped, listed in bulk files for `wrangler kv bulk put`.

Usage: pack.py <pages dir> <upload dir> [--indexable]. No network. Refuses a file that is not a page, a page too
large for one KV value, and a page whose robots tag is not the one expected: "noindex" by default, "index" with
--indexable (the owner's decision), never a mixture. A sitemap is taken only with --indexable.
"""
import base64
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

NAME = re.compile(r"^(?:index|part/[a-z0-9]+(?:-[a-z0-9]+)*)\.html$")
NOINDEX = b'<meta name="robots" content="noindex, nofollow">'
INDEX = b'<meta name="robots" content="index, follow">'
VALUE_LIMIT = 25 * 1024 * 1024            # one KV value
BATCH_LIMIT = 60 * 1024 * 1024            # of base64 text per bulk file; the API takes 100 MB a request


def main(pages: Path, out: Path, indexable: bool = False) -> int:
    wanted, unwanted = (INDEX, NOINDEX) if indexable else (NOINDEX, INDEX)
    out.mkdir(parents=True, exist_ok=False)
    names = sorted(str(p.relative_to(pages)) for p in pages.rglob("*") if p.is_file() and p.name != "site.json")
    problems, batches, batch, size, listing = [], [], [], 0, {}
    for name in names:
        raw = (pages / name).read_bytes()
        if name == "sitemap.xml" and indexable:
            pass
        elif not NAME.match(name):
            problems.append(f"{name}: not a page of the site")
            continue
        elif wanted not in raw or unwanted in raw:
            problems.append(f"{name}: lacks its {'index' if indexable else 'noindex'} tag, or carries the other one")
        packed = gzip.compress(raw, compresslevel=9, mtime=0)       # mtime=0: the same page gives the same bytes
        if len(packed) > VALUE_LIMIT:
            problems.append(f"{name}: {len(packed)} bytes compressed, over the limit of one stored value")
        text = base64.b64encode(packed).decode("ascii")
        if batch and size + len(text) > BATCH_LIMIT:
            batches.append(batch)
            batch, size = [], 0
        batch.append({"key": name + ".gz", "value": text, "base64": True})
        size += len(text)
        listing[name + ".gz"] = {"bytes": len(raw), "gzip_bytes": len(packed), "gzip_sha256": hashlib.sha256(packed).hexdigest()}
    if "index.html" not in names:
        problems.append("no index.html")
    if problems:
        print(json.dumps({"status": "refused", "problems": problems}, indent=1))
        return 1
    if batch:
        batches.append(batch)
    for number, content in enumerate(batches):
        (out / f"bulk-{number:03d}.json").write_text(json.dumps(content), encoding="utf-8")
    (out / "keys.json").write_text(json.dumps(listing, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": "packed", "pages": len(listing), "bulk_files": len(batches),
                      "gzip_bytes": sum(v["gzip_bytes"] for v in listing.values()),
                      "largest_gzip": max(listing.items(), key=lambda kv: kv[1]["gzip_bytes"])[0]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), indexable="--indexable" in sys.argv[3:]))
