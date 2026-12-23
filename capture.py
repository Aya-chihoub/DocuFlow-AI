"""Run against an empty local demo instance."""

import json
import os
import tempfile
import threading
from pathlib import Path

import uvicorn
from PIL import Image
from playwright.sync_api import sync_playwright

import app

out = Path("docs")
out.mkdir(exist_ok=True)
os.environ["ENABLE_VISION"] = "0"
with tempfile.TemporaryDirectory() as work, sync_playwright() as pw:
    app.DB = Path(work) / "demo.db"
    server = uvicorn.Server(uvicorn.Config(app.app, port=8877, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    b = pw.chromium.launch(channel="msedge", headless=True)
    p = b.new_page(viewport={"width": 1440, "height": 1000})
    p.on("pageerror", lambda err: print(str(err)))
    p.set_default_timeout(10000)
    p.goto("http://127.0.0.1:8877")

    def snap(name):
        p.wait_for_timeout(450)
        p.screenshot(path=str(out / (name + ".png")))

    def click(name):
        p.get_by_text(name, exact=False).first.click()

    p.wait_for_selector("#root h1")
    if p.get_by_text("Load synthetic demo").count():
        click("Load synthetic demo")
    p.wait_for_selector("tr[data-id]")
    p.wait_for_selector("#note:empty", state="attached")
    snap("workspace")
    click("Review queue")
    snap("queue")
    click("INV-4202.pdf")
    p.wait_for_selector("#ftotal")
    snap("review")
    p.fill("#ftotal", "77.00")
    click("Save & approve")
    p.wait_for_selector(".pill.Approved")
    snap("approved")
    click("Evaluation")
    p.wait_for_selector("text=CORD v2")
    p.wait_for_selector("text=Supplier precision")
    p.wait_for_selector("text=Business documents")
    p.wait_for_selector("#note:empty", state="attached")
    p.wait_for_selector("text=Stamped delivery notes")
    snap("evaluation")
    click("Documents")
    p.set_input_files("#files", "samples/RC-4206.png")
    p.wait_for_selector('tr[data-id]:has-text("RC-4206.png")', timeout=45000)
    with p.expect_download() as dl:
        p.select_option("select", "json")
    data = json.loads(dl.value.path().read_bytes())
    print("Exported", len(data))
    assert any(r["number"] == "RC-4206" for r in data)
    b.close()
    server.should_exit = True
    thread.join(5)

frames = [
    Image.open(out / (n + ".png")).resize((1080, 750))
    for n in ("workspace", "queue", "review", "approved", "evaluation")
]
frames[0].save(
    out / "walkthrough.gif",
    save_all=True,
    append_images=frames[1:],
    loop=0,
    duration=[2500, 1600, 4000, 2600, 3200],
)
