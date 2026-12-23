import io
import struct
import zlib

import pymupdf as pdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import app
import engine
from real_benchmark import SUPPLIER_CHECK, SUPPLIER_HOLDOUT, selected


def test_supplier_validation_separated():
    assert len(SUPPLIER_HOLDOUT) == 40
    assert set(SUPPLIER_HOLDOUT).isdisjoint(
        SUPPLIER_CHECK + selected("sroie", True) + selected("sroie", False)
    )


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (
            ["CLOUD PAPER", "SDN BHD (123456-X)", "GST ID 12345", "Total 20.00"],
            "CLOUD PAPER SDN BHD",
        ),
        (
            ["Purchase Order", "City Council", "Supplier: ACME Tools P.O. No: 403"],
            "ACME Tools",
        ),
        (
            [
                "Purchase Order",
                "Public Works Limited",
                "Supplier:",
                "North Trading Ltd",
            ],
            "North Trading Ltd",
        ),
        (["Receipt", "JLN ORCHARD", "TAMAN BARU", "Total 25.00"], None),
        (["Receipt", "(Rainy Day Sdn Bhd)", "Total 20.00"], "Rainy Day Sdn Bhd"),
        (["Receipt", "Supplier ID: 12345", "Total 20.00"], None),
    ],
)
def test_supplier_evidence(lines, expected):
    f, e = engine.parse([(1, s) for s in lines])
    assert f["supplier"] == expected
    if expected:
        assert "p1" in e["supplier"]


def test_large_jpeg_draft_before_decode(monkeypatch):
    from PIL import JpegImagePlugin

    buf = io.BytesIO()
    Image.new("L", (5000, 7000)).save(buf, "JPEG")
    load = JpegImagePlugin.JpegImageFile.load

    def check(im, *args, **kwargs):
        assert im.width * im.height <= engine.DECODE_PIXELS
        return load(im, *args, **kwargs)

    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "load", check)
    im, _ = engine.read(buf.getvalue())[0]
    assert max(im.size) <= 1600


def png_header(w, h):
    b = io.BytesIO()
    Image.new("RGB", (2, 2)).save(b, "PNG")
    raw = bytearray(b.getvalue())
    raw[16:24] = struct.pack(">II", w, h)
    raw[29:33] = struct.pack(">I", zlib.crc32(raw[12:29]))
    return bytes(raw)


@pytest.mark.parametrize(("w", "h"), [(4096, 4096), (10001, 1), (6500, 6500)])
def test_header_only_rejection(w, h):
    with pytest.raises(engine.LimitError):
        engine.read(png_header(w, h))


def test_limits_reject_without_persistence(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "DB", tmp_path / "local.db")
    with TestClient(app.app, headers={"x-session": app.TOKEN}) as c:
        with pdf.open() as doc:
            for _ in range(5):
                doc.new_page()
            assert (
                c.post("/upload?name=a.pdf", content=doc.tobytes()).status_code == 413
            )
        assert (
            c.post(
                "/upload?name=a.pdf", content=b"%PDF-" + b"0" * engine.PDF_BYTES
            ).status_code
            == 413
        )
        assert (
            c.post("/upload?name=a.png", content=png_header(4500, 4000)).status_code
            == 413
        )
        assert (
            c.post(
                "/upload?name=a.png",
                content=b"0",
                headers={"content-length": str(engine.MAX_BYTES + 1)},
            ).status_code
            == 413
        )
        assert not app.DB.exists()


def test_large_png_and_stream_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "DB", tmp_path / "local.db")
    monkeypatch.setattr(engine, "ocr", lambda im, page: [(page, "Receipt")])
    monkeypatch.delenv("ENABLE_VISION", raising=False)
    buf = io.BytesIO()
    Image.new("RGB", (2000, 1100), "white").save(buf, "PNG", compress_level=0)
    assert 6_000_000 < buf.tell() < engine.MAX_BYTES
    with TestClient(app.app, headers={"x-session": app.TOKEN}) as c:
        assert (
            c.post("/upload?name=large.png", content=buf.getvalue()).status_code == 200
        )
        assert c.get("/docs").json()["rows"][0]["status"] == "Review"

        def pieces():
            yield b"0" * 9_000_000
            yield b"1" * 9_000_001

        assert c.post("/upload?name=bad.png", content=pieces()).status_code == 413
        assert len(c.get("/docs").json()["rows"]) == 1


@pytest.mark.parametrize(
    ("title", "kind"),
    [
        ("Lieferschein", "Delivery Note"),
        ("FATURA FT 20", "Invoice"),
        ("PURCHASEORDER", "Purchase Order"),
    ],
)
def test_titles(title, kind):
    f, _ = engine.parse([(1, title)])
    assert f["kind"] == kind
