import json
import os
import time

from rapidfuzz.distance import Levenshtein

from engine import process
from fixtures import ROOT, SAMPLES, generate
from verify import verify


def facts(f):
    return {
        (k, str(v))
        for k, v in f.items()
        if k not in ("kind", "items") and v is not None
    } | {
        (f"{i}.{k}", str(v))
        for i, r in enumerate(f["items"])
        for k, v in r.items()
        if k != "amount"
    }


def measure(truth, docs):
    start = time.perf_counter()
    verify(docs)
    extra = (time.perf_counter() - start) * 1000
    tp = pred = actual = dp = det = positive = correct = match = success = errors = (
        chars
    ) = review = 0
    for i, (t, d) in enumerate(zip(truth, docs, strict=False)):
        a, b = facts(t["fields"]), facts(d["fields"])
        tp += len(a & b)
        pred += len(b)
        actual += len(a)
        u, v = set(t["issues"]), set(d["issues"])
        dp += len(u & v)
        det += len(v)
        positive += len(u)
        good = t["fields"]["kind"] == d["fields"]["kind"]
        correct += good
        links = [
            j
            for j, y in enumerate(truth)
            if j != i and y["fields"]["po"] == t["fields"]["po"]
        ]
        match += links == d["links"]
        success += good and links == d["links"] and a == b and u == v
        review += bool(v)

        def flat(s):
            return "".join(s.lower().split())

        if t["style"] != "native" or d["method"].startswith("OCR"):
            errors += Levenshtein.distance(flat(t["text"]), flat(d["text"]))
            chars += len(flat(t["text"]))
    n = len(docs)
    return {
        "documents": n,
        "classification": correct / n,
        "precision": tp / max(pred, 1),
        "recall": tp / actual,
        "f1": 2 * tp / (pred + actual),
        "cer": errors / max(chars, 1),
        "matching": match / n,
        "issue_precision": dp / max(det, 1),
        "issue_recall": dp / positive,
        "success": success / n,
        "review": review / n,
        "mean_ms": round((sum(d["ms"] for d in docs) + extra) / n, 1),
        "api_usd": 0,
    }


def run(cache=False):
    os.environ["ENABLE_VISION"] = "0"
    truth = (
        generate() if not cache else json.loads((SAMPLES / "truth.json").read_text())
    )
    results = {}
    for mode in ["agent", "ocr"]:
        docs = []
        for i, t in enumerate(truth):
            path = SAMPLES / t["file"]
            d = (
                json.loads((SAMPLES / (mode + t["file"] + ".json")).read_text())
                if cache
                else process(path.read_bytes(), path.name, mode)
            )
            d.pop("images", None)
            docs.append(dict(d, id=i))
        results[mode] = measure(truth, docs)
        print(mode, results[mode])
    (ROOT / "results.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    run()
