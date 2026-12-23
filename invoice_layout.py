"""Document-title, seller and VAT rules for OCR rows. No external lookups."""

import re
import unicodedata
from decimal import ROUND_HALF_UP
from decimal import Decimal as D

from receipt_layout import amount, compact

PT_TITLE = re.compile(
    r"\bFA[C]?TURA(?:S?IMPLIFICADA|RECIBO)?\b|\bF[TS]\s*[A-Z0-9.-]{1,14}/\d{2,}"
)
DELIVERY = re.compile(
    r"^(?:(?:GOODS|MATERIAL|SALES|STOCK|PRODUCT|CUSTOMER)?DELIVERY(?:NOTE|CHALLAN|DOCKET|SLIP)|DESPATCHADVICE|DISPATCHNOTE|PACKINGSLIP|GUIADEREMESSA|GUIADETRANSPORTE|ALBARAN)",
    re.IGNORECASE,
)
INVOICE = re.compile(
    r"^(?:COMMERCIAL|VAT|SALES|TAX|SIMPLIFIED)?INV[O0][I1]CE(?:NO|NUMBER|#|\d|$)"
)
MONEY = r"(?:\d{1,3}(?:[.,]\d{3})+|\d{1,10})[.,]\d{2}"
ROLE = re.compile(
    r"^(?:SUPPLIER|SELLER|MERCHANT|VENDOR|FORNECEDOR|FROM)(?:\s+NAME)?\s*:"
)
TAX_LINE = re.compile(
    rf"^(?:TOTAL\s*)?(?:IVA|VAT|IUA)(?:\s*(?:AT|@|A)?\s*\d{{1,2}}(?:[.,]\d{{1,2}})?\s*%)?\s*[:=]?\s*(?:EUR|€)?\s*({MONEY})\s*(?:€|EUR)?$"
)
PT_TOTAL = re.compile(
    rf"^(?:TOTAL(?:\s*(?:DOCUMENTO|A PAGAR|EM EUROS|C/IVA|COM IVA))?|VALOR A PAGAR)\s*[.:=]?\s*(?:EUR|€)?\s*({MONEY})\s*(?:EUR|€)?$"
)


def plain(s):
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", s.upper())
        if not unicodedata.combining(c)
    ).strip()


def seller(rows):
    """Accept a merchant heading or a company/contact block, never a customer block."""
    for i, (_, text, src) in enumerate(rows):
        if i > 0 and i < len(rows) - 9:
            continue
        name = re.sub(r"^[0O]\s+(?=[A-Z])", "", text).strip(" -*")
        if not 4 <= len(name) <= 90 or not re.fullmatch(
            r"[^\W\d_][^\d_:@/<>]{2,}", name
        ):
            continue
        if i == 0 and len(rows) > 1 and len(name.split()) == 1:
            # Joined wordmark repeated at the start of the store/address line.
            heading = rows[1][1].split("-")[0].strip()
            if (
                compact(plain(heading)) == compact(plain(name))
                and len(heading.split()) > 1
            ):
                return heading, src + " / " + rows[1][2]
        if len(name.split()) < 2 or re.search(
            r"CLIENTE|CONSUMIDOR|FATURA|FACTURA|RECIBO|ORIGINAL|TOTAL|PAGAMENTO|OBRIGAD|ARTIGO|DESCONTO|MORADA|SOFTWARE|INSTRUCTION|IGNORE|^RUA |^AVENIDA ",
            plain(name),
        ):
            continue
        if i == 0:
            return name, src
        block = " ".join(plain(x[1]) for x in rows[i + 1 : i + 5])
        if (
            re.search(r"\b(?:RUA|AVENIDA|AV\.)", block)
            and re.search("TEL|CONTRIBUINTE|NIF", block)
            and not re.search("CLIENTE|ADQUIRENTE", block)
        ):
            return name, src
    return None, None


def table_tax(rows, total):
    """Read the actual VAT column. Validate each rate, base and reported amount."""
    for i, (page, s, header) in enumerate(rows):
        key = compact(plain(s)).replace("IUA", "IVA").replace("LVA", "IVA")
        if key.startswith(("TAXAIVAINCID", "TAXAVALORIVA")):
            order = (0, 2, 1)
        elif key.startswith("INCIDENCIATAXA"):
            order = (1, 0, 2)
        elif key.startswith(("TAXAINCID", "TAXABASE", "IVA%BASEIVA", "TAXALIQUIDOIVA")):
            order = (0, 1, 2)
        else:
            continue
        taxes = []
        bases = []
        evidence = [header]
        for p, line, src in rows[i + 1 : i + 10]:
            if p != page:
                break
            nums = re.findall(r"\d+(?:[.,]\d+)?", line)
            if (
                len(nums) not in (3, 4)
                or any(len(n) > 14 for n in nums)
                or re.search(r"[-(]", line)
            ):
                break
            rate, base, tax = [D(nums[j].replace(",", ".")) for j in order]
            if len(nums) == 4 and abs(base + tax - D(nums[3].replace(",", "."))) > D(
                "0.01"
            ):
                break
            if (
                not 0 <= rate <= 100
                or tax > base
                or abs(
                    tax
                    - (base * rate / 100).quantize(D("0.01"), rounding=ROUND_HALF_UP)
                )
                > D("0.01")
            ):
                break
            taxes.append(tax)
            bases.append(base)
            evidence.append(src)
        if (
            taxes
            and total is not None
            and abs(sum(bases) + sum(taxes) - D(str(total))) <= D("0.02")
        ):
            return float(sum(taxes)), " / ".join(evidence)
    return None, None


def enrich(lines, f):
    rows = [
        (p, unicodedata.normalize("NFKC", s).strip(), f"p{p} · {s}") for p, s in lines
    ]
    offers = {}
    pt = False
    header = [compact(plain(s)) for _, s, _ in rows[:8]]
    if (
        f["kind"] in ("Unknown", "Receipt")
        and any(t.endswith("PURCHASEORDER") for t in header)
        and any(re.match(r"^PO(?:NUMBER|NO)", t) for t in header)
    ):
        offers["kind"] = (
            "Purchase Order",
            next(
                src
                for _, s, src in rows[:8]
                if compact(plain(s)).endswith("PURCHASEORDER")
            ),
        )
    for _, s, src in rows[:30]:
        label = plain(s)
        title = compact(label)
        if DELIVERY.match(title) and f["kind"] not in ("Invoice", "Purchase Order"):
            offers["kind"] = ("Delivery Note", src)
        if PT_TITLE.search(label) and not re.search("REFERENTE|ANULA|EXEMPLO", label):
            pt = True
            if f["kind"] in ("Unknown", "Receipt"):
                offers["kind"] = ("Invoice", src)
        elif f["kind"] in ("Unknown", "Receipt") and INVOICE.match(title):
            offers.setdefault("kind", ("Invoice", src))
    kind = offers.get("kind", (f["kind"],))[0]
    explicit = any(ROLE.match(plain(s)) for _, s, _ in rows)
    if kind in ("Delivery Note", "Invoice") and rows and not explicit:
        _, first, src = rows[0]
        if (
            re.search(
                r"(?:LTD|LIMITED|GMBH|LLP|INC|PLC|CORP|LLC)\.?$", first, re.IGNORECASE
            )
            and not re.search(
                r"[\d:@]|CUSTOMER|BUYER|SHIP TO|BILL TO", first, re.IGNORECASE
            )
            and len(first) <= 100
        ):
            # Ignore a separate initial badge only when it matches the wordmark.
            badge, _, rest = first.partition(" ")
            capitals = "".join(re.findall("[A-Z]", rest))
            if len(badge) == 2 and badge.isupper() and capitals.startswith(badge):
                first = rest
            offers["supplier"] = (first, src)
    if kind == "Delivery Note":
        for _, s, src in rows[:30]:
            for key, pattern in (
                (
                    "number",
                    r"(?:DELIVERY\s*(?:NOTE|CHALLAN|DOCKET)|CHALLAN|D\.?N\.?)\s*(?:NO\.?|NUMBER|#|ID)?",
                ),
                (
                    "po",
                    r"(?:CUSTOMER\s*)?(?:P\.?O\.?|PURCHASE\s*ORDER)\s*(?:NO\.?|REF|NUMBER|#)?",
                ),
            ):
                m = re.match(
                    pattern + r"\s*[:#-]?\s*([A-Z0-9/-]{3,40})(?:\s|$)",
                    s,
                    re.IGNORECASE,
                )
                if m and any(c.isdigit() for c in m[1]) and not f[key]:
                    offers.setdefault(key, (m[1], src))
    if kind != "Invoice":
        return offers
    if pt and not explicit:
        name, src = seller(rows)
        if name:
            offers["supplier"] = (name, src)
    for _, s, src in rows:
        if pt and (m := PT_TOTAL.fullmatch(plain(s).replace("(EUR)", "EUR"))):
            offers["total"] = (amount(m[1]), src)
        if (
            pt
            and not f["number"]
            and (m := re.search(r"\b(F[TS]\s*[A-Z0-9.-]{1,14}/\d{2,})", plain(s)))
        ):
            offers.setdefault("number", (m[1], src))
    total = offers.get("total", (f["total"],))[0]
    tax, source = table_tax(rows, total)
    if tax is not None:
        offers["tax"] = (tax, source)
    else:
        matches = [
            (amount(m[1]), src, m[0].startswith("TOTAL"))
            for _, s, src in rows
            if (m := TAX_LINE.fullmatch(plain(s)))
        ]
        # A single rate line cannot represent the whole invoice when others exist.
        candidates = [m for m in matches if m[2]] or matches
        if candidates:
            value = candidates[0][0]
            if any(m[0] != value for m in candidates) or (
                len(candidates) > 1 and not candidates[0][2]
            ):
                value = None
            offers["tax"] = (value, " / ".join(m[1] for m in candidates[:8]))
        value = offers.get("tax", (f["tax"],))[0]
        if value is not None and total is not None and value > total:
            offers["tax"] = (None, "Tax exceeds the invoice total")
    return offers
