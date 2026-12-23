import asyncio
import csv
import io
import json
import os
import secrets
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from engine import MAX_BYTES, Fields, LimitError, process
from fixtures import ROOT, SAMPLES, generate
from verify import verify

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)
DB = ROOT / os.getenv("DOCUFLOW_DB", "documents.db")
TOKEN = secrets.token_urlsafe()
lock = threading.Lock()


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def transact(add=None, edit=None):
    with lock, closing(sqlite3.connect(DB)) as db, db:
        db.execute(
            "create table if not exists docs(id integer primary key, data text, images text)"
        )
        docs = [
            json.loads(r[0]) for r in db.execute("select data from docs order by id")
        ]
        if add:
            if len(docs) + len(add) > 200:
                raise HTTPException(409, "Local archive limited to 200 files")
            for d in add:
                d.update(id=len(docs) + 1, created=now(), revision=0)
                db.execute(
                    "insert into docs values(?,?,?)",
                    (d["id"], "{}", json.dumps(d.pop("images"))),
                )
                docs.append(d)
        if edit:
            i, f, rev = edit
            if not 1 <= i <= len(docs):
                raise HTTPException(404)
            d = docs[i - 1]
            if rev != d["revision"]:
                raise HTTPException(409, "Stale document. Refresh first.")
            for k, v in f.items():
                if v != d["fields"][k]:
                    d["history"].append(
                        f"{now()} · Edited {k} from {d['fields'][k]} to {v}"
                    )
                    d["evidence"][k] = "Manual correction · " + now()
            d.update(fields=f, assisted=False, approved=True, revision=rev + 1)
            d["history"].append(now() + " · Human sign-off requested")
        verify(docs)
        if edit and d["issues"]:
            d["approved"] = False
            d["history"].append("Sign-off blocked by checks")
            d["trace"] = d["history"] + d["trace"][len(d["history"]) - 1 :]
        if add or edit:
            db.executemany(
                "update docs set data=? where id=?",
                [(json.dumps(x), x["id"]) for x in docs],
            )
        return docs


@app.get("/")
def home():
    return HTMLResponse(
        (ROOT / "index.html").read_text(encoding="utf8").replace("__TOKEN__", TOKEN),
        headers={
            "X-Frame-Options": "DENY",
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
        },
    )


@app.middleware("http")
async def guard(req: Request, next):
    if req.url.path != "/" and req.headers.get("x-session") != TOKEN:
        return Response(status_code=403)
    return await next(req)


@app.get("/docs")
def docs():
    return {
        "rows": transact(),
        "results": json.loads((ROOT / "results.json").read_text()),
        "real": json.loads((ROOT / "real_results.json").read_text()),
        "extended": json.loads((ROOT / "extended_results.json").read_text()),
        "business": json.loads((ROOT / "business_results.json").read_text())
        if (ROOT / "business_results.json").exists()
        else {},
        "vision": os.getenv("ENABLE_VISION") == "1"
        and bool(os.getenv("OPENAI_API_KEY")),
    }


@app.get("/preview/{i}")
def preview(i: int):
    with closing(sqlite3.connect(DB)) as db, db:
        row = db.execute("select images from docs where id=?", (i,)).fetchone()
        if not row:
            raise HTTPException(404)
        return json.loads(row[0])


async def body(req, limit):
    size = req.headers.get("content-length")
    if size and (not size.isdecimal() or len(size) > 12 or int(size) > limit):
        raise HTTPException(413, f"Upload limit is {limit:,} bytes")
    buf = bytearray()
    async for part in req.stream():
        if len(buf) + len(part) > limit:
            raise HTTPException(413, "File too large")
        buf.extend(part)
    return bytes(buf)


busy = threading.Lock()
receiving = threading.Lock()


def ingest(files):
    if not busy.acquire(False):
        raise HTTPException(429, "Processor busy")
    try:
        try:
            data = [process(raw, name) for raw, name in files]
        except LimitError as exc:
            raise HTTPException(413, str(exc)) from None
        # Decoder errors can contain details from the uploaded file.
        except Exception:  # noqa: BLE001
            raise HTTPException(
                422,
                "Unreadable file. Use a valid PNG, JPEG or unlocked PDF up to four pages.",
            ) from None
        return transact(add=data)[-1]["id"]
    finally:
        busy.release()


@app.post("/upload")
async def upload(req: Request, name: str):
    if not name.lower().endswith((".pdf", ".jpg", ".jpeg", ".png")):
        raise HTTPException(415, "Unsupported extension")
    if not receiving.acquire(False):
        raise HTTPException(429, "Upload in progress")
    try:
        try:
            async with asyncio.timeout(60):
                raw = await body(req, MAX_BYTES)
        except TimeoutError:
            raise HTTPException(408, "Upload timed out") from None
        return await run_in_threadpool(ingest, [(raw, name)])
    finally:
        receiving.release()


@app.post("/demo")
def demo():
    if not (SAMPLES / "truth.json").exists():
        generate()
    return ingest(
        [
            ((SAMPLES / n).read_bytes(), n)
            for i in [4201, 4202]
            for prefix in ["PO", "DN", "RC", "INV"]
            for n in [f"{prefix}-{i}.pdf"]
        ]
    )


@app.post("/review/{i}")
async def review(i: int, req: Request, revision: int):
    try:
        f = Fields.model_validate_json(await body(req, 50000)).model_dump()
    except ValueError:
        raise HTTPException(
            422,
            "Invalid fields. Check positive quantities, numeric amounts and item format.",
        ) from None
    return (await run_in_threadpool(transact, None, (i, f, revision)))[i - 1]["status"]


@app.get("/export/{fmt}")
def export(fmt: str):
    rows = transact()
    if fmt == "report":
        return rows
    rows = [r["fields"] for r in rows if not r["issues"]]
    if fmt == "json":
        return rows
    if fmt != "csv":
        raise HTTPException(404)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(Fields.model_fields)

    def safe(v):
        if isinstance(v, list):
            return json.dumps(v)
        return (
            "'" + v
            if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
            else v
        )

    for r in rows:
        w.writerow(map(safe, r.values()))
    return Response(buf.getvalue(), media_type="text/csv")
