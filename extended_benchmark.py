"""Fresh, paired OCR comparisons on modern delivery notes and simplified invoices."""

import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile

import httpx

from business_benchmark import DATA, sources
from engine import ocr, parse, read
from real_benchmark import CACHE, metrics, normalize

REPOS = [
    (
        "synthetic-stamped-documents/resolve/3f51c373ea5b6153269ff042435f177f906c5295/data/test/",
        "4cb0843d8351a3a811e197f4de170456dbda649a50c1f7176098be368a28f3b8",
    ),
    (
        "synthetic-doc-classification/resolve/eb39e69908b31b5e75aed2ed590197c0b5ae8e7f/data/test/",
        "76216ac32e59f8faf66dd470b62adbab642185f3f92047466b2332c104ce290f",
    ),
]
ROOT = CACHE.parent
DIR = CACHE / "modern"


def fetch(url, path, download, expected):
    if download and not path.exists():
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as r:
            r.raise_for_status()
            b = bytearray()
            for chunk in r.iter_bytes():
                b.extend(chunk)
                if len(b) > 6_000_000:
                    raise ValueError("File too large")
        path.write_bytes(b)
    raw = path.read_bytes()
    if expected and hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Dataset changed")
    return raw


def modern(download=False):
    DIR.mkdir(parents=True, exist_ok=True)
    manifest = ROOT / "modern_hashes.json"
    hashes = json.loads(manifest.read_text())
    for repo, digest in REPOS:
        url = "https://huggingface.co/datasets/hyperbots-inc/" + repo
        raw = fetch(url + "metadata.jsonl", DIR / (digest + ".jsonl"), download, digest)
        for line in raw.splitlines():
            r = json.loads(line)
            kind = r["doc_type"]
            if kind not in ("delivery_note", "purchase_order", "invoice") and not (
                kind == "tax_invoice" and "labels" in r
            ):
                continue
            name = r["file_name"]
            if not re.fullmatch(r"(?:stamp|cls)-\d+\.jpg", name):
                raise ValueError("Unexpected filename")
            image = fetch(url + name, DIR / name, download, hashes[name])
            yield r, image


def recognize(raw, refresh=False):
    path = DIR / (hashlib.sha256(raw).hexdigest() + ".json")
    if not refresh and path.exists():
        return json.loads(path.read_text())
    lines = ocr(read(raw)[0][0], 1)
    path.write_text(json.dumps(lines))
    return lines


def samples(download, refresh):
    sources(download, archives_only=True)
    with ZipFile(DATA / "0.zip") as images, ZipFile(DATA / "1.zip") as labels:
        names = [n for n in sorted(labels.namelist()) if n.endswith(".txt")]
        subset = [
            n
            for n in names
            if json.loads(labels.read(n))["invoice_number"].startswith("FS ")
        ]
        if len(subset) < 32:
            raise ValueError("Incomplete simplified invoice sample")
        for i, name in enumerate(subset[:16] + subset[-16:]):
            label = json.loads(labels.read(name))
            raw = images.read("1_Images/" + Path(name).stem + ".jpg")
            yield (
                "simplified development" if i < 16 else "simplified check",
                "Invoice",
                recognize(raw, refresh),
                {
                    "supplier": label["company"],
                    "tax": label["iva_amount"],
                    "total": label["total"],
                    "date": label["date"],
                },
            )
    for row, raw in modern(download):
        kind = {
            "delivery_note": "Delivery Note",
            "invoice": "Invoice",
            "tax_invoice": "Invoice",
            "purchase_order": "Purchase Order",
        }[row["doc_type"]]
        fields = {}
        if "labels" in row and kind == "Delivery Note":
            label = json.loads(row["labels"])
            fields = {
                "supplier": label["supplier_name"],
                "number": label["delivery_note_number"],
                "po": label["po_number"],
                "date": label["date"],
            }
        elif "labels" in row:
            label = json.loads(row["labels"])
            fields = {
                "supplier": label.get("vendor_name", label.get("supplier_name")),
                "tax": label["tax_amount"],
                "total": label["total_amount"],
            }
        yield (
            "stamped" if fields else "classification",
            kind,
            recognize(raw, refresh),
            fields,
        )


def comparison(data, enhanced):
    groups = {}
    for source, kind, lines, truth in data:
        try:
            f, _ = parse(lines, enhanced=enhanced)
        except ValueError:
            f = {"kind": "Unknown"}
        g = groups.setdefault(
            source + " / " + kind,
            {"documents": 0, "classified": 0, "predicted": {}, "slots": {}},
        )
        g["documents"] += 1
        g["classified"] += int(f["kind"] == kind)
        g["predicted"][f["kind"]] = g["predicted"].get(f["kind"], 0) + 1
        for key, val in truth.items():
            ref = normalize(key, val)
            if ref is not None:
                g["slots"].setdefault(key, []).append((normalize(key, f.get(key)), ref))
    for g in groups.values():
        slots = g.pop("slots")
        g["fields"] = {key: metrics(pairs) for key, pairs in slots.items()}
        if slots:
            g["micro"] = metrics([pair for pairs in slots.values() for pair in pairs])
    return groups


def run(download=False, refresh=False):
    data = list(samples(download, refresh))
    out = {
        label: comparison(data, enhanced)
        for label, enhanced in [("before", False), ("after", True)]
    }
    (ROOT / "extended_results.json").write_text(json.dumps(out, indent=2) + "\n")
    for label, groups in out.items():
        for k, g in groups.items():
            print(
                label,
                k,
                g["classified"],
                g["predicted"],
                {
                    key: [v["correct"], v["predicted"], v["labeled"]]
                    for key, v in g["fields"].items()
                },
            )


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--download", action="store_true")
    cli.add_argument("--refresh", action="store_true")
    args = cli.parse_args()
    run(args.download, args.refresh)
