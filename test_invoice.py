import pytest

from engine import parse
from verify import verify


def extract(*rows):
    return parse([(1, x) for x in rows])


def test_portuguese_title_and_summary():
    f, e = extract(
        "Northern Store",
        "2025-01-03 FATURA-RECIBO N:",
        "Original FT A/12345",
        "TAXA IVA INCID.",
        "6% 0,60 10,00",
        "23% 4,60 20,00",
        "Total: EUR 35,20",
    )
    assert (f["kind"], f["supplier"], f["tax"], f["total"]) == (
        "Invoice",
        "Northern Store",
        5.20,
        35.20,
    )
    assert "6%" in e["tax"] and "23%" in e["tax"]
    assert f["number"] == "FT A/12345"
    d = {
        "id": 1,
        "digest": "test",
        "fields": f,
        "evidence": e,
        "assisted": False,
        "history": [],
    }
    verify([d])
    assert "layout" in d["issues"]


@pytest.mark.parametrize(
    ("heading", "row"),
    [
        ("Taxa Valor IVA Base Imp Valor Total", "23% 2,30 10,00 12,30"),
        ("IVA% Base IVA Total", "23% 10.00 2.30 12.30"),
        ("Incidencia Taxa Valor IVA", "10.00 23 2.30"),
        ("Taxa Incidencia Valor", "23% 10.00 2.30"),
    ],
)
def test_tax_table_order(heading, row):
    f, _ = extract("Invoice", heading, row, "Total 12.30")
    assert f["tax"] == 2.30


@pytest.mark.parametrize(
    "row",
    [
        "23% 8,30 4,00 12,30",
        "23% 2,30 10,00 12,00",
        "23% 2,30 10,00 12,30",
        "23% 0,01 12,30 12,31",
    ],
)
def test_tax_table_abstains(row):
    f, _ = extract("Invoice", "Taxa Valor IVA Base Imp Valor Total", row, "Total 18.00")
    assert f["tax"] is None


def test_invalid_rate_and_id():
    f, _ = extract(
        "Invoice",
        "VAT ID: 123456789",
        "Taxa IVA Incid.",
        "23% 1.00 11.30",
        "Total 12.30",
    )
    assert f["tax"] is None


def test_explicit_supplier_overrides_wordmark():
    f, _ = extract(
        "Bright Home Ltd",
        "Fatura FT X/125",
        "Fornecedor: Blue Tree",
        "IVA23% 2,30",
        "Total: Eur 12,30",
    )
    assert f["supplier"] == "Blue Tree" and f["tax"] == 2.30


def test_modern_dispatch_fields():
    f, e = extract(
        "AB Alder Bay GmbH",
        "Goods Delivery Note",
        "Delivery Note No.: DN-900 Dated: 03/03/2026",
        "Customer PO: PO-4430",
    )
    assert f["kind"] == "Delivery Note"
    assert f["supplier"] == "Alder Bay GmbH"
    assert f["po"] == "PO-4430" and f["number"] == "DN-900"
    assert "Customer PO" in e["po"]


def test_merged_title_requires_po_number():
    f, _ = extract(
        "Address here PURCHASE ORDER",
        "PO Number: PO-765 Date:20/02/2025",
        "Subtotal 10",
        "Total 10",
    )
    assert f["kind"] == "Purchase Order"
    assert extract("Email us your purchase order")[0]["kind"] == "Unknown"


def test_explicit_supplier_name_overrides_header():
    f, _ = extract("Acme LLC", "Invoice", "Supplier Name: Other LLC")
    assert f["supplier"] == "Other LLC"


def test_multiple_vat_rates_need_summary_or_reconciled_table():
    lines = ("Invoice", "VAT 23% 2.30", "VAT 6% 0.60", "Total 22.90")
    assert extract(*lines)[0]["tax"] is None
    assert extract(*lines, "Total VAT 2.90")[0]["tax"] == 2.90
    assert extract(*lines, "Total VAT 2.90", "Total VAT 3.40")[0]["tax"] is None


def test_invalid_vat_exceeds_total():
    assert extract("Invoice", "VAT 999.00", "Total 20.00")[0]["tax"] is None


def test_paired_scores_keep_misses_and_skip_absent_labels():
    from extended_benchmark import comparison

    sample = [
        ("check", "Invoice", [], {"supplier": "Missing Co", "tax": "0.60"}),
        ("check", "Invoice", [(1, "Invoice"), (1, "VAT 2.00")], {"tax": "2.00"}),
        ("check", "Delivery Note", [(1, "Delivery Note")], {}),
    ]
    for enhanced in (False, True):
        groups = comparison(sample, enhanced)
        invoices = groups["check / Invoice"]
        assert invoices["classified"] == 1
        assert invoices["fields"]["supplier"]["labeled"] == 1
        assert invoices["micro"]["labeled"] == 3
        assert invoices["micro"]["f1"] == 0.5
        assert "micro" not in groups["check / Delivery Note"]
