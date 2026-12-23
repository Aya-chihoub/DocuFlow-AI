import pytest

import engine
from real_benchmark import metrics, normalize, selected
from verify import verify


def extract(*rows):
    return engine.parse([(1, r) for r in rows])


def test_company_timestamp_and_payable():
    f, e = extract(
        "COPY",
        "HILL HOUSE SDN BHD",
        "Tax Invoice",
        "Date:27/04/202514:30",
        "Total Amt Incl.GST 41.99",
        "Total Amt Payable RM 42.00",
        "Cash 50.00",
        "Change 8.00",
    )
    assert f["supplier"] == "HILL HOUSE SDN BHD"
    assert f["date"] == "2025-04-27"
    assert f["total"] == 42
    assert "Payable" in e["total"]


def test_adjacent_label_and_currency():
    f, e = extract(
        "Receipt",
        "Dawn Cafe",
        "Sub total 97.000",
        "PB1(10%) 9.700",
        "Grand Total",
        "Rp.106.700",
        "Tunai 110.000",
    )
    assert f["total"] == 106700 and f["tax"] == 9700
    assert "Grand Total" in e["total"] and "Rp." in e["total"]
    assert engine.parse([(1, "Grand Total"), (2, "103.50")])[0]["total"] is None


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("TOTAL SALES 32,000", 32000),
        ("Nett Total RM 3,480.75", 3480.75),
        ("Total harga 1.275,50", 1275.5),
        ("Total 23,95", 23.95),
        ("Total Qty 13", None),
        ("Subtotal 46.50", None),
        ("Total discount 9.00", None),
        ("Change 1,000", None),
    ],
)
def test_money_labels(label, expected):
    assert extract("Receipt", label)[0]["total"] == expected


def test_invalid_and_due_dates():
    assert extract("Receipt", "Due date 14/05/2024", "31/02/2023")[0]["date"] is None
    assert extract("Receipt", "03Mar202010:21")[0]["date"] == "2020-03-03"


def test_no_tax_from_registration():
    f, _ = extract(
        "Invoice", "GST ID:123456789", "GST 10:000123456789", "Total RM 20.00"
    )
    assert f["tax"] is None


def test_review_on_inference():
    f, e = extract(
        "Receipt",
        "Moss Garden",
        "Number:ABC-1",
        "Date:2024-06-02",
        "Tea 1 4.00 4.00",
        "Tax:0.00",
        "Total:4.00",
    )
    d = {
        "id": 1,
        "fields": f,
        "evidence": e,
        "assisted": False,
        "history": [],
        "digest": "test",
    }
    verify([d])
    assert set(d["issues"]) == {"layout"}
    d["approved"] = True
    verify([d])
    assert d["status"] == "Approved"


def test_independent_scoring():
    assert normalize("supplier", "B.C. WORKS") == normalize("supplier", "bcworks")
    assert normalize("date", "02/04/2018") == normalize("date", "2018-04-02")
    assert normalize("total", "Rp. 10.500") == normalize("total", 10500)
    report = metrics([(None, 2), (4, 4), (1, 3)])
    assert (
        report["precision"] == 0.5 and report["recall"] == 1 / 3 and report["f1"] == 0.4
    )
    for k in ("cord", "sroie"):
        assert not set(selected(k, True)) & set(selected(k, False))
        assert len(selected(k, False)) == 90
