"""Offline, paired single-pass OCR and parsing benchmark on two receipt corpora."""

import argparse
import hashlib
import json
import re
import time
import unicodedata
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from engine import ocr, parse, parse_original, read

CACHE = Path(__file__).resolve().parent / "runtime"
SOURCES = {
    "sroie": (
        "jsdnrs/ICDAR2019-SROIE/resolve/bffe40c26759f3376ec2b3ae9031dbba54cd587c/data/test-00000-of-00001.parquet",
        "04f8f31b45944cc6e6459a7a95c851a721fc93ffec0a5c29ece9ded734a684c2",
        3,
    ),
    "cord": (
        "naver-clova-ix/cord-v2/resolve/7f0115a4b758a71d6473b8d085751692da2fef98/data/test-00000-of-00001-9c204eb3f4e11791.parquet",
        "51c65f1788faff392abe2a0b55b023eb23e9be551c509138eaa3a832514224e7",
        1,
    ),
}


def source(k, download=False):
    import pyarrow.parquet as pq

    url, digest, _ = SOURCES[k]
    path = CACHE / (k + ".parquet")
    if not path.exists() and download:
        import httpx

        CACHE.mkdir(exist_ok=True)
        with httpx.stream(
            "GET",
            "https://huggingface.co/datasets/" + url,
            follow_redirects=True,
            timeout=120,
        ) as r:
            r.raise_for_status()
            with path.open("wb") as f:
                for block in r.iter_bytes():
                    f.write(block)
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError("Unexpected dataset hash")
    return pq.ParquetFile(path)


def selected(k, dev):
    stride = SOURCES[k][2]
    return [stride * i for i in (range(10) if dev else range(10, 100))]


SUPPLIER_CHECK = list(range(1, 241, 6))
SUPPLIER_HOLDOUT = list(range(2, 242, 6))


def prepare(dev_only=False, refresh=False):
    for dev in [True] if dev_only else [True, False]:
        for k in SOURCES:
            ids = selected(k, dev)
            if not dev and k == "sroie":
                ids += SUPPLIER_CHECK + SUPPLIER_HOLDOUT
            batches = source(k).iter_batches(8, columns=["image"])
            for i, row in enumerate(r for batch in batches for r in batch.to_pylist()):
                if i not in ids:
                    continue
                dest = CACHE / f"{k}-{i}.json"
                raw = row["image"]["bytes"]
                if dest.exists() and not refresh:
                    prior = json.loads(dest.read_text())
                    if (
                        not prior["error"]
                        and prior["digest"] == hashlib.sha256(raw).hexdigest()
                    ):
                        continue
                start = time.perf_counter()
                error = None
                try:
                    im = read(raw)[0][0]
                    lines = ocr(im, 1)
                # Count every failed input in the benchmark, including decoder errors.
                except Exception as exc:  # noqa: BLE001
                    lines = []
                    error = type(exc).__name__
                record = {
                    "lines": lines,
                    "ms": round(1000 * (time.perf_counter() - start)),
                    "error": error,
                    "digest": hashlib.sha256(raw).hexdigest(),
                }
                dest.write_text(json.dumps(record))
                print(k, i, record["ms"], error, flush=True)


def normalize(key, raw):
    if raw is None:
        return None
    s = unicodedata.normalize("NFKC", str(raw)).upper().strip()
    if not s:
        return None
    if key == "supplier":
        return "".join(ch for ch in s if ch.isalnum()) or None
    if key == "date":
        # Independent canonicalization of reference and prediction.
        t = re.sub("[^0-9A-Z]", "", s)
        formats = ["%Y%m%d", "%d%m%Y", "%d%m%y", "%d%b%Y", "%d%b%y", "%d%B%Y", "%d%B%y"]
        for fmt in formats:
            if fmt == "%Y%m%d" and not t.startswith(("19", "20")):
                continue
            if fmt in ("%Y%m%d", "%d%m%Y") and len(t) != 8:
                continue
            try:
                d = datetime.strptime(t, fmt)
                if 1970 <= d.year <= 2069:
                    return d.isoformat()
            except ValueError:
                pass
        return s
    s = re.sub(r"^(?:USD|MYR|IDR|RM|RP\.?|\$)\s*", "", s).replace(" ", "")
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{2})?", s):
        s = re.sub(r"[.,](?=\d{3}(?:[.,]|$))", "", s)
    if re.fullmatch(r"\d+(?:[.,]\d{1,2})?", s):
        return Decimal(s.replace(",", "."))
    return s


def truth(k, row):
    if k == "sroie":
        r = row["entities"]
        return {"supplier": r["company"], "date": r["date"], "total": r["total"]}
    r = json.loads(row["ground_truth"])["gt_parse"]
    return {
        "total": (r.get("total") or {}).get("total_price"),
        "tax": (r.get("sub_total") or {}).get("tax_price"),
    }


def metrics(cases):
    n = len(cases)
    p = sum(pred is not None for pred, ref in cases)
    hit = sum(pred == ref for pred, ref in cases)
    return {
        "labeled": n,
        "predicted": p,
        "correct": hit,
        "precision": hit / p if p else None,
        "recall": hit / n if n else None,
        "f1": 2 * hit / (p + n) if n else None,
    }


def evaluate(k, dev):
    col = "entities" if k == "sroie" else "ground_truth"
    rows = source(k).read(columns=[col]).to_pylist()
    ids = selected(k, dev)
    data = [json.loads((CACHE / f"{k}-{i}.json").read_text()) for i in ids]
    hashes = [d["digest"] for d in data]
    seen = (
        {
            json.loads((CACHE / f"{k}-{i}.json").read_text())["digest"]
            for i in selected(k, True)
        }
        if not dev
        else set()
    )
    ref = [truth(k, rows[i]) for i in ids]
    out = {
        "documents": len(ids),
        "unique_images": len(set(hashes)),
        "also_in_development": sum(h in seen for h in hashes),
        "input_or_ocr_errors": sum(bool(d["error"]) for d in data),
        "no_text": sum(not d["lines"] for d in data),
    }
    if k == "sroie":
        vendors = [normalize("supplier", r["supplier"]) for r in ref]
        development = {
            normalize("supplier", truth(k, rows[i])["supplier"])
            for i in selected(k, True)
        }
        out["unique_vendors"] = len(set(vendors))
        out["rows_from_development_vendors"] = sum(v in development for v in vendors)
    pairs = {}
    for name, parser in [("original", parse_original), ("updated", parse)]:
        predictions = []
        for d in data:
            try:
                f, _ = parser(d["lines"])
            except ValueError:
                f = {}
            predictions.append(f)
        fields = {}
        pairs[name] = {}
        for key in ref[0]:
            labeled = {}
            extra = 0
            for i, (p, t) in enumerate(zip(predictions, ref, strict=True)):
                a, b = normalize(key, p.get(key)), normalize(key, t[key])
                if b is not None:
                    labeled[i, key] = (a, b)
                elif a is not None:
                    extra += 1
            pairs[name].update(labeled)
            fields[key] = dict(
                metrics(labeled.values()), predictions_without_label=extra
            )
        out[name] = {"fields": fields, "micro": metrics(pairs[name].values())}
    old, new = pairs.values()
    if k == "sroie" and not dev:
        out["unseen_vendor_micro"] = {
            name: metrics(
                [
                    pair
                    for (i, _), pair in values.items()
                    if vendors[i] not in development
                ]
            )
            for name, values in pairs.items()
        }
    out["paired_gains"] = sum(
        a != b and new[key][0] == b for key, (a, b) in old.items()
    )
    out["paired_losses"] = sum(
        a == b and new[key][0] != b for key, (a, b) in old.items()
    )
    return out, pairs


def supplier_check(holdout=False):
    rows = source("sroie").read(columns=["entities"]).to_pylist()
    previous = selected("sroie", True) + selected("sroie", False)
    if holdout:
        previous += SUPPLIER_CHECK

    def cached(i):
        return json.loads((CACHE / f"sroie-{i}.json").read_text())

    def company(i):
        return normalize("supplier", rows[i]["entities"]["company"])

    hashes = {cached(i)["digest"] for i in previous}
    vendors = {company(i) for i in previous}
    results = {}
    for label, legacy in [("prior", True), ("updated", False)]:
        pairs = []
        unseen = []
        for i in SUPPLIER_HOLDOUT if holdout else SUPPLIER_CHECK:
            row = cached(i)
            if row["digest"] in hashes:
                continue
            f, _ = parse(row["lines"], previous=legacy)
            pair = (normalize("supplier", f["supplier"]), company(i))
            pairs.append(pair)
            if company(i) not in vendors:
                unseen.append(pair)
        results[label] = {"all": metrics(pairs), "unseen_vendor": metrics(unseen)}
    return results


def score(dev=False):
    results = {
        "split": "development" if dev else "regression",
        "api_usd": 0,
        "protocol": "single OCR pass, paired parsers, labeled slots only",
    }
    combined = {"original": [], "updated": []}
    for k in SOURCES:
        report, pairs = evaluate(k, dev)
        results[k] = report
        for name, values in pairs.items():
            combined[name].extend(values.values())
    results["pooled"] = {name: metrics(values) for name, values in combined.items()}
    if not dev:
        results["supplier_development"] = supplier_check()
        results["supplier_check"] = supplier_check(holdout=True)
    text = json.dumps(results, indent=2)
    print(text)
    if not dev:
        (CACHE.parent / "real_results.json").write_text(text + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--download", action="store_true", help="Fetch missing public Parquet files"
    )
    cli.add_argument("--dev", action="store_true", help="Score only development rows")
    cli.add_argument(
        "--refresh", action="store_true", help="Recompute all selected OCR caches"
    )
    args = cli.parse_args()
    if args.download:
        for k in SOURCES:
            source(k, True)
    prepare(args.dev, args.refresh)
    score(args.dev)
