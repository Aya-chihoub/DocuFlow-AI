"""Conservative alternatives for labels and columns on retail documents."""

import re
import unicodedata
from datetime import date
from decimal import Decimal

MONTHS = [
    "JAN",
    "FEB",
    "MAR",
    "APR",
    "MAY",
    "JUN",
    "JUL",
    "AUG",
    "SEP",
    "OCT",
    "NOV",
    "DEC",
]
DATE = re.compile(
    r"(?<!\d)(?:(?P<iso>(?:19|20)\d{2})[-/.](?P<m>\d{1,2})[-/.](?P<d>\d{2})"
    r"|(?P<day>\d{1,2})(?:\s*[-/.]\s*(?P<num>\d{1,2})\s*[-/.]\s*"
    r"|\s*[-/]?\s*(?P<month>JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\s*[-/,]?\s*)"
    r"(?P<year>(?:19|20)\d{2}|\d{2}))(?=$|[^\d]|\d{1,2}:)"
)
# The last money token may be in a separate OCR box or on the next row.
VALUE = re.compile(
    r"(?<![\d.,-])(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{2})?|\d{1,12}(?:[.,]\d{1,2})?)\s*(?:RM|IDR|MYR|USD)?\s*$"
)
TOTAL = re.compile(
    r"^(?:GRAND|NETT?|FINAL|JUMLAH|GROSS)?(?:T[O0]TA[L1I]|TOT'|AMOUNTDUE|AMOUNTPAYABLE|JUMLAHBAYAR|HARUSBAYAR|TAGIHAN)"
    r"(?:AMOUNT|AMT|DUE|PAYABLE|SALES|HARGA|BELANJA|BAYAR|AKHIR|RP|RM|MYR|IDR|USD|INCL(?:USIVE)?|INC|WITH|GST|TAX|AFTERROUNDING|AFTERTAX|[0-9]{1,2}%)*$"
)
TAX = re.compile(
    r"^(?:TOTAL|SALES)?(?:TAX|GST|VAT|PPN|PB[1I]|PAJAK|HST|GSTTAX)(?:AMOUNT|AMT|RM|RP|MYR|USD|IDR|[0-9]{1,2}%)*$"
)
RETAIL = re.compile(
    r"RECEIPT|CASH|CHANGE|TUNAI|KEMBALI|CARDPAYMENT|PAYMENTMODE|GST|PPN|JUMLAH|SUBTOTAL|TAXINVOICE|RESI|STRUK"
)
HEADER = re.compile(
    r"^(?:TAX|INVOICE|RECEIPT|SALES|PURCHASE|DELIVERY|OFFICIAL|SIMPLIFIED|CASH|DATE|BILL|GST|COPY|TEL|FAX|NO\.?|REG|LOT|JALAN|ADDRESS|WWW|HTTP|ITEM|QTY|RESTAURANT$|CUSTOMER|ORDER|TABLE|STORENO|POS\b|PRINT|DUPLICATE|REF[:#])"
)
COMPANY = re.compile(
    r"(?:SDN\.?\s*BHD|BERHAD|ENTERPRISE|LIMITED|PTE LTD|LLC\b|INC\.?$|TRADING\b)"
)


def calendar_value(line):
    if re.search(r"EXPIR|DUE\s*DATE|VALID\s*(?:TO|UNTIL)|MEMBER SINCE", line):
        return
    match = DATE.search(line)
    if not match:
        american = re.search(
            r"(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\s*(\d{1,2})\s*,?\s*((?:19|20)\d{2})\b",
            line,
        )
        if american:
            try:
                return date(
                    int(american[3]), MONTHS.index(american[1]) + 1, int(american[2])
                ).isoformat()
            except ValueError:
                return None
        return
    try:
        if match["iso"]:
            return date(int(match["iso"]), int(match["m"]), int(match["d"])).isoformat()
        year = int(match["year"])
        if year < 100:
            year += 2000 if year < 70 else 1900
        month = int(match["num"]) if match["num"] else MONTHS.index(match["month"]) + 1
        day = int(match["day"])
        if month > 12 and day <= 12:
            day, month = month, day
        return date(year, month, day).isoformat()
    except ValueError:
        return


def amount(text):
    # A three-digit trailing group is a thousands separator in these receipts.
    if len(re.split(r"[.,]", text)[-1]) in (1, 2) and ("," in text or "." in text):
        whole, frac = text[:-3], text[-2:]
        if text[-2] in ",.":
            whole, frac = text[:-2], text[-1:]
        value = re.sub(r"[.,]", "", whole) + "." + frac
    else:
        value = re.sub(r"[.,]", "", text)
    return float(Decimal(value))


def compact(line):
    return re.sub(r"[\s.:=$#@()*/|,\[\]]", "", line)


LEGAL = re.compile(
    r"(?:SDN\.?\s*BHD|BERHAD|S/B|BHD|PTE\.? LTD|LTD|LIMITED|LLC|INC|ENTERPRISE|TRADING|PETROLEUM|SDN|LDA)\.?\s*$",
    re.IGNORECASE,
)
ADDRESS = re.compile(
    r"JALAN|JLN\b|^TAMAN|^BANDAR|INDUSTRIAL\s*PARK|SHOPPING\s*CENTRE|POSTCODE|STREET\b|^LOT|GST\s*(?:ID|REG)|\bFAX|^WWW|^TEL|^ADDRESS|^TAX ID|^SUPPLIER (?:ID|NO|CODE|NUMBER)|^DELIVER TO|^SHIP TO|^BILL TO",
    re.IGNORECASE,
)


def supplier_candidate(rows, kind):
    """Prefer named roles. Only join consecutive lines with continuation cues."""
    header = []
    for i, (page, s, src) in enumerate(rows[:24]):
        if page != 1:
            break
        role = re.match(
            r"^(?:(?:supplier|vendor|seller|merchant|from|fornecedor)(?:\s+name)?\s*[:：]\s*|please\s*receive\s*from\s+)(.*)$",
            s,
            re.IGNORECASE,
        )
        link = src
        if role:
            s = role[1]
            if not s and i + 1 < len(rows) and rows[i + 1][0] == page:
                _, s, next_src = rows[i + 1]
                link += " / " + next_src
            s = re.split(
                r"\s*(?:P\.?\s*O\.?\s*(?:No\.?:|Number)|\s+(?:P\.?\s*O\.?\s*No|Date|Address|TIN|Tel)\b)",
                s,
                flags=re.IGNORECASE,
            )[0]
        elif i >= 8 or kind == "Purchase Order":
            continue
        s = re.sub(
            r"\s*\(\s*(?:(?:ROC|REG|CO)\.?\s*(?:NO\.?)?\s*:?\s*)?\d{4,}[-\w/ ]*\)\s*$",
            "",
            s,
            flags=re.IGNORECASE,
        ).strip(" -*")
        if s.startswith("(") and s.endswith(")") and LEGAL.search(s[1:-1]):
            s = s[1:-1]
        # Restrict OCR repairs to known company designators.
        s = re.sub(
            r"S[O0I]N\.?\s+BHD\.?$|SDN\.?\s*[F]HD\.?$",
            "SDN BHD",
            s,
            flags=re.IGNORECASE,
        )
        s = re.sub(r"C0\.(?=\s*\(M\))", "CO.", s, flags=re.IGNORECASE)
        s = re.sub(r"ENTERPR[T1]SE$", "ENTERPRISE", s, flags=re.IGNORECASE)
        s = re.sub(r"(SDN\.?\s*BHD\.?)\s+TOT[A-Z]*$", r"\1", s, flags=re.IGNORECASE)
        if (
            len(s) > 120
            or len(re.findall(r"[^\W\d_]", s)) < 3
            or ADDRESS.search(s)
            or re.search(
                r"[@:<>]|\d{4}|\d[.,]\d{2,3}\b|IGNORE PREVIOUS|INSTRUCTION",
                s,
                re.IGNORECASE,
            )
            or calendar_value(s.upper())
        ):
            continue
        if role:
            return s, link
        if s.count("(") != s.count(")") or re.search(
            r"[A-Za-z]\d[A-Za-z]|\d[A-Za-z]{3}", s
        ):
            continue
        if HEADER.search(s.upper()) and not LEGAL.search(s):
            continue
        header.append((i, s, link))
    for pos, (i, name, src) in enumerate(header):
        if not LEGAL.search(name):
            continue
        prefix = LEGAL.sub("", name).strip(" .")
        if pos and header[pos - 1][0] == i - 1:
            _, prev, prev_src = header[pos - 1]
            if (
                not prefix
                or re.fullmatch(r"CO\.?\s*\(M\)", prefix, re.IGNORECASE)
                or (
                    not re.search(r"\s", prev)
                    and prev.isupper()
                    and not re.search(r"\s", prefix)
                    and len(prev) > 9
                    and re.search(r"SDN", name, re.IGNORECASE)
                    and not LEGAL.search(prev)
                )
            ):
                name = prev + " " + name
                src = prev_src + " / " + src
        if len(name) <= 120 and len(LEGAL.sub("", name).strip()) >= 3:
            return name, src
    if header:
        i, name, src = header[0]
        if i < 2 and len(header) > 1 and header[1][0] == i + 1 and name.endswith("&"):
            name += " " + header[1][1]
            src += " / " + header[1][2]
        if (
            i < 2
            and 5 <= len(name) <= 100
            and re.fullmatch(r"[A-Za-z][A-Za-z &'.-]+", name)
            and len(name.split()) >= 2
            and not name.endswith("&")
            and (
                kind == "Receipt"
                or re.search(
                    r"\b(?:SUPPLY|HARDWARE|SERVICES|MARKET|INDUSTRIES|RESTAURANT|STORE|CAFE)\b",
                    name,
                    re.IGNORECASE,
                )
            )
        ):
            return name, src
    return None, None


def alternatives(lines, base, *, previous=False):
    values = {}
    sources = {}
    rank = {}

    def offer(k, v, priority, src):
        if priority > rank.get(k, -1):
            values[k] = v
            sources[k] = src
            rank[k] = priority

    rows = [
        (p, unicodedata.normalize("NFKC", s).strip(), f"p{p} · {s}") for p, s in lines
    ]
    retail = any(RETAIL.search(compact(s.upper())) for _, s, _ in rows)
    for i, (page, s, src) in enumerate(rows):
        upper = s.upper()
        if not previous and i < 24 and base["kind"] == "Unknown":
            title = compact(upper)
            if re.search(r"LIEFERSCHEIN|^DELIVERYNOTE|^PLEASERECEIVEFROM", title):
                offer("kind", "Delivery Note", 5, src)
            elif re.match(
                r"^(?:FATURA|FACTURA|FATURASIMPLIFICADA|INVOICE|TAXINVOICE|F[TS]\d)",
                title,
            ):
                offer("kind", "Invoice", 4, src)
            elif re.match(r"^PURCHASEORDER", title):
                offer("kind", "Purchase Order", 5, src)
        dt = calendar_value(upper)
        if dt:
            offer("date", dt, 3 if "DATE" in upper else 1, src)
        m = re.match(
            r"^(?:INVOICE|BILL|RECEIPT|TRANSACTION|TAX\s*INVOICE)\s*(?:NO\.?|#|NUMBER|ID)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/-]{2,45})",
            upper,
        )
        if m and any(c.isdigit() for c in m[1]):
            offer("number", m[1], 1, src)
        if (
            previous
            and (
                page == 1
                and i < 8
                and len(s) <= 120
                and len(re.findall("[A-Z]", upper)) >= 4
                and not dt
                and not re.search(
                    r"[@:<>]|\d{4}|\d[.,]\d{2,3}\b|IGNORE PREVIOUS|INSTRUCTION", upper
                )
            )
            and (
                COMPANY.search(upper)
                or (i < 3 and not HEADER.search(upper) and not re.match(r"^\d", upper))
            )
        ):
            name = re.split(r"\s*\(\s*\d{4,}", s)[0].strip(" *")
            if name:
                offer("supplier", name, (20 if COMPANY.search(upper) else 10) - i, src)

        for split in (False, True):
            source = src
            if split:
                if i + 1 >= len(rows) or rows[i + 1][0] != page:
                    continue
                _, following, second = rows[i + 1]
                if not re.fullmatch(
                    r"(?:RP\.?|RM|USD|\$|IDR)?\s*[\d.,]+", following.upper()
                ):
                    continue
                token = VALUE.search(following.upper().replace("RP.", "RP"))
                prefix = upper
                source += " / " + second
            else:
                upper = upper.replace("RP.", "RP ")
                if not previous:
                    upper = re.sub(r"\s*(?:€|EUR)\s*$", "", upper)
                token = VALUE.search(upper)
                if not token:
                    continue
                prefix = upper[: token.start()]
            if not token:
                continue
            # A parenthesized PB1 rate may contain OCR noise. It is not the tax amount.
            label = compact(re.sub(r"^(PB[1I])\s*\([\dA-Z%.]{1,5}\)", r"\1", prefix))
            if not previous:
                label = re.sub(
                    r"^TOTAL[-–_]*(?:PHP|₱|P|€|EUR|APAGAR|COMIVA|CIVA|FATURA|LIQUIDAR)?$",
                    "TOTAL",
                    label,
                )
                if label in {"IVA", "TOTALIVA", "VALORIVA"}:
                    label = "TAX"
            val = amount(token[1])
            if (
                TAX.fullmatch(label)
                and val <= 1e10
                and len(token[1].split(".")[0]) < 11
            ):
                offer("tax", val, 2 - int(split), source)
            elif TOTAL.fullmatch(label) and val <= 1e12:
                # Prefer the rounded payable amount over tax-inclusive intermediate totals.
                priority = (
                    8
                    if re.search("GRAND|PAYABLE|DUE|NET|AFTERROUNDING", label)
                    else 4
                    if re.search("GST|TAX|INC", label)
                    else 6
                )
                offer("total", val, priority - int(split), source)
    if not previous:
        supplier, src = supplier_candidate(rows, values.get("kind", base["kind"]))
        if supplier:
            offer("supplier", supplier, 1, src)
        elif base["supplier"] and (
            ADDRESS.search("Supplier " + base["supplier"])
            or ADDRESS.search(base["supplier"])
        ):
            offer("supplier", None, 1, "Supplier label lacks a reliable name")
    if retail and "total" in values and base["kind"] == "Unknown":
        offer("kind", "Receipt", 1, sources["total"])
    if (
        not retail
        and values.get("kind", base["kind"]) == "Unknown"
        and "total" not in values
    ):
        return {}, {}
    if not retail and values.get("kind", base["kind"]) == "Unknown":
        values.pop("supplier", None)
    if "tax" in values and "total" in values and values["tax"] > values["total"]:
        values.pop("tax")
    return values, sources
