import datetime
import json
import re
from collections import Counter
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from pathlib import Path

from engine import missing

POLICY = json.loads(Path(__file__).with_name("policies.json").read_text())


def retrieve(query):
    def vector(s):
        return Counter(re.findall("[a-z]+", s.lower()))

    q = vector(query)

    def score(k):
        v = vector(POLICY[k])
        return sum(q[w] * v[w] for w in q) / (sum(n * n for n in v.values()) ** 0.5)

    return max(POLICY, key=score)


def norm(s):
    return " ".join((s or "").lower().split())


def money(n):
    return D(str(n)).quantize(D(".01"), rounding=ROUND_HALF_UP)


def verify(docs):
    seen = set()
    groups = {}
    for d in docs:
        f = d["fields"]
        if norm(f["po"]):
            groups.setdefault(norm(f["po"]), []).append(d)
    for d in docs:
        f = d["fields"]
        issues = {}
        checks = []

        def flag(key, msg, query, issues=issues):
            issues[key] = {"reason": msg, "policy": retrieve(query)}

        peers = [x for x in groups.get(norm(f["po"]), []) if x is not d]
        d["links"] = [x["id"] for x in peers]
        absent = missing(f)
        if absent:
            flag(
                "missing",
                "Missing " + ", ".join(absent),
                "missing fields uncertain extraction",
            )
        if f["date"]:
            try:
                datetime.date.fromisoformat(f["date"])
            except ValueError:
                flag("date", "Confirm ISO date", "invalid date")
        if d.get("evidence", {}).get("layout_inference") and not d.get("approved"):
            flag(
                "layout",
                "Confirm inferred values, date order and currency",
                "uncertain extraction",
            )
        if d["assisted"]:
            flag("vision", "Confirm model suggestions", "vision suggestions")
        keys = [d["digest"]]
        if f["number"] and f["supplier"]:
            keys.append((f["kind"], norm(f["supplier"]), norm(f["number"])))
        if seen.intersection(keys):
            flag(
                "duplicate",
                "Earlier file or supplier reference already exists",
                "duplicate number identical file",
            )
        seen.update(keys)
        subtotal = D(0)
        for r in f["items"]:
            line = money(D(str(r["price"])) * r["qty"])
            subtotal += line
            checks.append(f"{r['item']} · {r['qty']} × {r['price']} = {line}")
            if r.get("amount") is not None and line != money(r["amount"]):
                flag(
                    "amount",
                    "Incorrect line amount for " + r["item"],
                    "calculation amount total tax",
                )
        if f["total"] is not None and f["items"] and f["tax"] is not None:
            expected = subtotal + money(f["tax"])
            checks.append(f"{subtotal} + {money(f['tax'])} tax = {expected}")
            if expected != money(f["total"]):
                flag(
                    "total",
                    f"Expected {expected}, found {f['total']}",
                    "calculation total tax",
                )
        kinds = {x["fields"]["kind"] for x in peers}
        if (
            f["kind"] in ("Delivery Note", "Invoice")
            and "Purchase Order" not in kinds
            or f["kind"] == "Invoice"
            and "Delivery Note" not in kinds
        ):
            flag(
                "unmatched",
                "Waiting for order or delivery note",
                "unmatched transaction reconciliation",
            )

        def signature(g, price=False):
            return sorted(
                (norm(i["item"]), i["price" if price else "qty"]) for i in g["items"]
            )

        for x in peers:
            g = x["fields"]
            ref = " differs from " + x["name"]
            if (
                f["supplier"]
                and g["supplier"]
                and norm(f["supplier"]) != norm(g["supplier"])
            ):
                flag("supplier", "Supplier" + ref, "supplier mismatch reconciliation")
            if g["items"] and f["items"]:
                if signature(f) != signature(g):
                    flag(
                        "quantity",
                        "Items or quantities" + ref,
                        "quantity mismatch reconciliation",
                    )
                elif signature(f, True) != signature(g, True):
                    flag("price", "Unit price" + ref, "price mismatch reconciliation")
        d.update(
            issues=issues,
            checks=checks,
            status="Review"
            if issues
            else "Approved"
            if d.get("approved")
            else "Verified",
        )
        ids = {
            retrieve(f["kind"] + " calculation total tax"),
            *[v["policy"] for v in issues.values()],
        }
        if peers:
            ids.add(retrieve("transaction reconciliation"))
        d["policies"] = {k: POLICY[k] for k in sorted(ids)}
        d["report"] = f"{f['kind']} · {len(peers)} linked · " + (
            " / ".join(v["reason"] for v in issues.values())
            or "All applicable checks passed"
        )
        d["trace"] = d["history"] + [
            f"Matched {len(peers)} by order",
            *checks,
            "Retrieved " + ", ".join(sorted(ids)),
            d["status"],
        ]
    return docs
