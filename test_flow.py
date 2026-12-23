import json

import pytest
from fastapi.testclient import TestClient

import app
from engine import Fields, process
from fixtures import SAMPLES, generate
from verify import retrieve, verify


@pytest.fixture(scope="module", autouse=True)
def data():
    generate()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "DB", tmp_path / "test.db")
    monkeypatch.delenv("ENABLE_VISION", raising=False)
    with TestClient(app.app, headers={"x-session": app.TOKEN}) as c:
        yield c


def test_signoff(client):
    assert client.post("/demo").json() == 8
    rows = client.get("/docs").json()["rows"]
    assert len(rows[-1]["links"]) == 3
    assert rows[-1]["issues"]["total"]["policy"] == "FIN-01"
    assert len(client.get("/export/json").json()) == 7
    f = rows[-1]["fields"]
    assert client.post("/review/8?revision=0", json=f).json() == "Review"
    f["total"] = 77
    assert client.post("/review/8?revision=1", json=f).json() == "Approved"
    assert client.post("/review/8?revision=1", json=f).status_code == 409
    assert len(client.get("/export/json").json()) == 8
    assert (
        "Manual correction"
        in client.get("/export/report").json()[-1]["evidence"]["total"]
    )
    assert client.get("/preview/8").json()[0]


def test_denied(client):
    assert TestClient(app.app).get("/docs").status_code == 403
    for body in [b"junk", b"%PDF-", b"", b"a" * 6000001]:
        assert client.post("/upload?name=a.pdf", content=body).status_code in (413, 422)
    assert client.post("/upload?name=test.exe", content=b"data").status_code == 415
    assert (
        client.post("/review/1?revision=0", json={"action": "pay"}).status_code == 422
    )


def test_duplicate_csv(client):
    raw = (SAMPLES / "RC-4201.pdf").read_bytes()
    for n in (1, 2):
        assert client.post("/upload?name=a.pdf", content=raw).json() == n
    rows = client.get("/export/report").json()
    assert "duplicate" in rows[1]["issues"]
    f = rows[0]["fields"]
    f["supplier"] = "=TEST"
    f["po"] = None
    client.post("/review/1?revision=0", json=f)
    assert "'=TEST" in client.get("/export/csv").text


def test_mismatch():
    docs = []
    for i, p in enumerate(["PO", "DN", "INV"]):
        path = SAMPLES / (p + "-4203.pdf")
        docs.append(dict(process(path.read_bytes(), path.name), id=i))
    assert all("quantity" in r["issues"] for r in verify(docs))
    docs[0]["fields"]["items"][0]["amount"] = 1
    assert "amount" in verify(docs)[0]["issues"]


def test_ocr():
    d = process((SAMPLES / "INV-4206.png").read_bytes(), "scan")
    assert d["fields"]["kind"] == "Invoice" and d["method"] == "OCR 90°"


def test_prompt_boundary(monkeypatch):
    monkeypatch.setenv("ENABLE_VISION", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "fake")

    def fail(_):
        raise RuntimeError("private")

    monkeypatch.setattr("engine.vision", fail)
    d = process((SAMPLES / "INV-4204.pdf").read_bytes(), "test")
    assert "missing" in verify([dict(d, id=1)])[0]["issues"]
    assert "private" not in json.dumps(d)
    assert retrieve("duplicate identical file") == "AP-02"
    with pytest.raises(ValueError):
        Fields(total=float("nan"))
