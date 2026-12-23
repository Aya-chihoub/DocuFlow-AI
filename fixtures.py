"""Generate synthetic procurement packets with independent expected outcomes."""

import json
from pathlib import Path

import pymupdf as pdf
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "samples"
KINDS = ["Purchase Order", "Delivery Note", "Invoice", "Receipt"]


def generate():
    SAMPLES.mkdir(exist_ok=True)
    truth = []
    for i in range(1, 15):
        for j, kind in enumerate(KINDS):
            po = f"PO-{4200 + i}"
            ref = ["PO", "DN", "INV", "RC"][j] + f"-{4200 + i}"
            vendor = ["Atlas Paper", "Cedar Works", "Delta Supply"][i % 3]
            qty = i + 2 + int(j == 1 and i in (3, 10))
            rows = [
                {"item": "Binders", "qty": qty, "price": 12.5},
                {"item": "Folders", "qty": 4, "price": 5.0},
            ]
            subtotal = qty * 12.5 + 20
            tax = subtotal / 10
            total = subtotal + tax + (17 if j == 2 and i in (2, 9) else 0)
            date = None if j == 2 and i in (4, 11) else f"2026-03-{i + j:02}"
            fields = {
                "kind": kind,
                "number": ref,
                "po": po,
                "supplier": vendor,
                "date": date,
                "items": rows,
                "tax": tax,
                "total": total,
            }
            lines = []
            doc = pdf.open()
            page = doc.new_page(width=480, height=560)
            navy = (0.09, 0.16, 0.28)
            teal = (0.03, 0.43, 0.39)

            def add(y, t, size=14, color=navy, x=34, page=page, lines=lines):
                page.insert_text((x, y), t, fontsize=size, color=color)
                lines.append(t)

            page.draw_rect((34, 30, 446, 35), fill=teal, color=None)
            add(78, kind.upper(), 25, teal)
            add(119, "Number: " + ref)
            add(145, "Supplier: " + vendor)
            add(171, "Order: " + po)
            if date:
                add(197, "Date: " + date)
            page.draw_rect((30, 222, 450, 253), fill=(0.92, 0.96, 0.96), color=None)
            for k, row in enumerate(
                [["Item", "Qty", "Price", "Amount"]]
                + [
                    [
                        r["item"],
                        str(r["qty"]),
                        f"{r['price']:.2f}",
                        f"{r['qty'] * r['price']:.2f}",
                    ]
                    for r in rows
                ]
            ):
                for x, t in zip([34, 194, 284, 376], row, strict=False):
                    add(243 + k * 32, t, 14, navy, x)
            page.draw_line((34, 330), (446, 330), color=teal)
            add(365, f"Tax: {tax:.2f}", x=284)
            add(398, f"Total: {total:.2f}", 17, teal, 284)
            add(505, "SYNTHETIC   /   USD", 11)
            style = {
                5: "scan",
                6: "rotate",
                7: "blur",
                12: "scan",
                13: "rotate",
                14: "blur",
            }.get(i, "native")
            path = SAMPLES / (ref + (".pdf" if style == "native" else ".png"))
            if style == "native":
                doc.save(path, no_new_id=True)
            else:
                pix = page.get_pixmap(matrix=pdf.Matrix(2, 2))
                im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                if style == "rotate":
                    im = im.transpose(Image.Transpose.ROTATE_270)
                if style == "blur":
                    im = im.filter(ImageFilter.GaussianBlur(1.45))
                im.save(path)
            problems = []
            if i in (3, 10):
                problems.append("quantity")
            if not date:
                problems.append("missing")
            if i in (2, 9) and j == 2:
                problems.append("total")
            truth.append(
                {
                    "file": path.name,
                    "style": style,
                    "fields": fields,
                    "text": " ".join(lines),
                    "issues": problems,
                }
            )
            if i in (1, 8) and j == 2:
                copy = SAMPLES / ("copy-" + path.name)
                copy.write_bytes(path.read_bytes())
                truth.append(dict(truth[-1], file=copy.name, issues=["duplicate"]))
    (SAMPLES / "truth.json").write_text(json.dumps(truth, indent=2))
    return truth


if __name__ == "__main__":
    generate()
