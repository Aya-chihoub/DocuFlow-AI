"""Offline agent test. Report aggregate counts without publishing source data."""

import argparse
import hashlib
import json
import os
import time
from pathlib import Path
from zipfile import ZipFile

import httpx

from engine import process
from real_benchmark import CACHE, metrics, normalize
from verify import verify

ROOT = CACHE.parent
DATA = CACHE / "trade"
ORDERS = {
    "2.pdf": ("Gowldn Rayz View Hotel", "2026-09-15", 255000),
    "3.pdf": ("El Jardine Food Catering & Management Services", "2026-08-19", 24860),
    "4.pdf": ("VSB Enterprise OPC", "2026-10-22", 298538),
    "ph2.pdf": ("Frankies Catering Services", "2024-10-04", 128455),
}
NOTES = {
    "w0.jpg": ("The Alloa Coal Co Ltd", "1946-02-11"),
    "w1.jpg": ("Donner-Bräu", "1951-11-29"),
}


def sources(download, *, archives_only=False):
    DATA.mkdir(exist_ok=True, parents=True)
    for name, meta in json.loads((ROOT / "business_sources.json").read_text()).items():
        if archives_only and not name.endswith(".zip"):
            continue
        path = DATA / name
        if not path.exists() and download:
            with httpx.stream(
                "GET", meta["url"], follow_redirects=True, timeout=90
            ) as r:
                r.raise_for_status()
                tmp = path.with_suffix(".part")
                with tmp.open("wb") as f:
                    for block in r.iter_bytes():
                        if f.tell() + len(block) > 120_000_000:
                            raise ValueError("Unexpected download size")
                        f.write(block)
                tmp.replace(path)
            time.sleep(2)
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != meta["sha256"]:
                raise ValueError("File changed: " + name)


def cases():
    for n, (s, d) in NOTES.items():
        yield "Delivery Note", (DATA / n).read_bytes(), {"supplier": s, "date": d}
    for n, (s, d, t) in ORDERS.items():
        yield (
            "Purchase Order",
            (DATA / n).read_bytes(),
            {"supplier": s, "date": d, "total": t},
        )
    with ZipFile(DATA / "0.zip") as images, ZipFile(DATA / "1.zip") as annotations:
        for name in sorted(annotations.namelist()):
            if not name.endswith(".txt"):
                continue
            with annotations.open(name) as f:
                r = json.loads(f.read(50000))
            if not r["invoice_number"].startswith("FT "):
                continue
            with images.open("1_Images/" + Path(name).stem + ".jpg") as f:
                raw = f.read(18_000_001)
            yield (
                "Invoice",
                raw,
                {
                    "supplier": r["company"],
                    "date": r["date"],
                    "total": r["total"],
                    "tax": r["iva_amount"],
                },
            )


def run():
    os.environ["ENABLE_VISION"] = "0"
    groups = {}
    for i, (kind, raw, truth) in enumerate(cases()):
        doc = process(raw, "document")
        doc["id"] = i
        verify([doc])
        f = doc["fields"]
        g = groups.setdefault(
            kind, {"documents": 0, "classified": 0, "review": 0, "slots": {}}
        )
        g["documents"] += 1
        g["classified"] += int(f["kind"] == kind)
        g["review"] += int(doc["status"] == "Review")
        for key, val in truth.items():
            ref = normalize(key, val)
            if ref is not None:
                g["slots"].setdefault(key, []).append((normalize(key, f[key]), ref))
        print(i, kind, doc["method"], doc["status"], flush=True)
    for g in groups.values():
        slots = g.pop("slots")
        g["fields"] = {key: metrics(pairs) for key, pairs in slots.items()}
        g["micro"] = metrics([pair for pairs in slots.values() for pair in pairs])
    (ROOT / "business_results.json").write_text(json.dumps(groups, indent=2) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--download", action="store_true")
    sources(cli.parse_args().download)
    run()
