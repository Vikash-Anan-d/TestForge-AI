import base64
import json
import httpx
import auth
import automation
import studio
import workspace10
import lab11
import quality
from visual import classify
from insights import explain, insights, risk
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from playwright.sync_api import sync_playwright, Error as BrowserError
from pydantic import BaseModel, Field
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import make_pipeline

ROOT = Path(__file__).resolve().parent
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(auth.router)


@contextmanager
def database():
    conn = sqlite3.connect(auth.workspace.get())
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def initialize():
    with database() as db:
        db.executescript(lab11.SCHEMA + workspace10.SCHEMA + automation.SCHEMA + """
    CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, name TEXT UNIQUE, url TEXT);
    INSERT OR IGNORE INTO projects VALUES(1,'Northstar Store','');
    CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, project INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP,
        title TEXT, build TEXT, status TEXT, duration INTEGER, steps TEXT, image TEXT);
    """)
        automation.migrate(db)


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = request.headers.get("host", "")
    if not re.fullmatch(r"(127[.]0[.]0[.]1|localhost)(:[0-9]+)?", host):
        return JSONResponse({"detail": "Local access only"}, 403)
    if request.method != "GET" and (request.headers.get("origin") != "http://" + host
                                    or request.headers.get("x-forge") != "1"):
        return JSONResponse({"detail": "Open TestForge on localhost"}, 403)
    if request.url.path in ("/", "/login", "/register"):
        response = await call_next(request)
    else:
        user = auth.identity(request)
        if not user:
            return JSONResponse({"detail": "Please sign in again."}, 401)
        path = auth.directory / (user[1]+".sqlite")
        marker = auth.workspace.set(path)
        try:
            initialize()
            response = await call_next(request)
        finally:
            auth.workspace.reset(marker)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    return FileResponse(ROOT / "index.html")


class Project(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    url: str = Field(max_length=500)


@app.get("/projects")
def projects():
    with database() as db:
        return [dict(r) for r in db.execute("SELECT * FROM projects ORDER BY id")]


@app.post("/projects")
def create(p: Project):
    if not p.name.strip() or not re.fullmatch(r"http://(?:localhost|127[.]0[.]0[.]1):[1-9][0-9]{0,4}(?:/[^\s\\]*)?", p.url):
        raise HTTPException(400, "Use a name and a local HTTP address with a port.")
    port = int(p.url.split(":")[2].split("/")[0])
    if port > 65535 or port == 8765:
        raise HTTPException(400, "Use a valid application port other than 8765.")
    with database() as db:
        try:
            return db.execute("INSERT INTO projects(name,url) VALUES (?,?)", (p.name.strip(), p.url)).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(409, "That project name already exists.")


samples = {"cart":["add notebooks to cart","buy a notebook","check basket quantity","verify cart total","put products in basket","calculate subtotal"],"coupon":["apply a coupon","use discount code","redeem voucher","check promo savings","apply save10","test invalid coupon"],"remove":["remove all items","clear the basket","delete a notebook","remove from cart","reset cart","discard products"],"checkout":["complete checkout","pay for my order","place order","finish purchase","check payment amount","submit order"],"empty":["empty cart checkout","checkout without items","no products in basket","block empty order","pay with nothing","order zero items"]}
training = [(s, k) for k, lines in samples.items() for s in lines]
model = make_pipeline(CountVectorizer(ngram_range=(1, 2)), MultinomialNB())
model.fit(*zip(*training))


class Step(BaseModel):
    action: Literal["click", "fill", "text", "visible"]
    selector: str = Field(min_length=1, max_length=180)
    fallback: str = Field(default="", max_length=180)
    value: str = Field(default="", max_length=300)


class Suite(BaseModel):
    viewport:Literal["desktop","tablet","phone"]="desktop"
    project: int = 1
    title: str = Field(min_length=1, max_length=500)
    browser: Literal["msedge","chrome","firefox"] = "msedge"
    build: Literal["bug", "fixed"] = "bug"
    steps: list[Step] = Field(default_factory=list, max_length=20)


def plan(title):
    s = title.lower()
    if not model[0].transform([s]).nnz or re.search(r"\b(login|password|refund|cancel|not|shipping)\b", s):
        raise HTTPException(400, "Try a cart, coupon, removal or checkout request.")
    intent = str(model.predict([s])[0])
    nums = re.findall(r"\b\d+\b", s)
    if len(nums) > 1 or nums and nums[0] not in list("123456789") or re.search(r"-\d|\d[.,]\d", s):
        raise HTTPException(400, "Use one quantity between 1 and 9.")
    qty = int(nums[0]) if nums else 1
    remove = intent == "remove" or re.search("remove|clear|discard|delete", s)
    empty = not remove and (intent == "empty" or re.search("empty|nothing|zero|without items|no products", s))
    discount = intent == "coupon" or re.search("coupon|save10|discount|voucher|promo", s)
    invalid = re.search("invalid|wrong|expired|bad", s)
    checkout = intent == "checkout" or re.search("checkout|pay|place order|purchase", s)
    steps = []

    def add(selector, value=None):
        steps.append(Step(action="click" if value is None else "text", selector="#" + selector, value=value or ""))

    if not empty:
        for _ in range(qty):
            add("add")
        add("count", f"{qty} in cart")
        add("total", f"₹{qty * 250}")
        if discount:
            add("bad" if invalid else "discount")
            add("notice", "Invalid coupon" if invalid else "10% off applied")
            add("total", f"₹{qty * (250 if invalid else 225)}")
        if remove:
            add("clear")
            add("count", "0 in cart")
    if checkout or empty:
        add("pay")
        price = qty * (225 if discount and not invalid else 250)
        add("notice", "Your cart is empty" if empty or remove else f"Order placed · ₹{price}")
    return {"intent": intent, "steps": steps}


@app.get("/insights/{project}")
def analytics(project: int):
    with database() as db:
        return insights(db, project)


@app.post("/plan")
def prediction(suite: Suite):
    result = preview(suite)
    with database() as db:
        result["risk"] = risk(db, suite.project, suite.build if suite.project == 1 else "local", result["steps"])
    return result


class Draft(BaseModel):
    prompt: str = Field(min_length=3, max_length=500)
    model: str = Field(pattern=r"^[a-zA-Z0-9._:/-]{1,90}$")


@app.get("/benchmark")
def benchmark():
    return FileResponse(ROOT / "metrics.json", media_type="application/json")


@app.post("/local-draft")
def offline(data: Draft):
    from local_ai import generate
    return preview(Suite(project=2, title=data.prompt, steps=generate(data.prompt)))


@app.post("/draft")
def draft(data: Draft):
    instruction = ("Write a UI test as JSON with a steps array. Each step has action, selector, value. "
                   "Use click, fill, visible or text. Use simple CSS and exact expected text. "
                   "Include an assertion. No secrets, scripts or external URLs. Task: ")
    try:
        with httpx.Client(trust_env=False, timeout=90) as client:
            reply = client.post("http://127.0.0.1:11434/api/generate", json={
                "model": data.model, "stream": False, "format": "json",
                "prompt": instruction + data.prompt})
            reply.raise_for_status()
            parsed = json.loads(reply.json()["response"])
            suite = Suite(project=2, title=data.prompt, steps=parsed["steps"])
            for s in suite.steps:
                if any(c in s.selector+s.value+s.fallback for c in "|\r\n") or s.fallback:
                    raise ValueError()
            return preview(suite)
    except httpx.HTTPError:
        raise HTTPException(503, "Start Ollama with the named model installed, or enter steps manually.")
    except (ValueError, KeyError, TypeError):
        raise HTTPException(422, "Could not read the model draft. Try specifying CSS selectors and expected text.")


def preview(suite: Suite):
    if suite.project == 1:
        return plan(suite.title)
    if not suite.steps or not any(t.action in ("text", "visible") for t in suite.steps):
        raise HTTPException(400, "Include at least one text or visibility check.")
    return {"intent": "Manual", "steps": suite.steps}


def run_browser(url, build, steps, channel,viewport):
    results = [dict(**t.model_dump(), status="Skipped", actual="") for t in steps]
    image = ""
    status = "Passed"
    with sync_playwright() as pw:
        browser = quality.launch(pw,channel)
        try:
            with database() as db:
                automation.checkpoint(db)
            page = browser.new_page(viewport=lab11.size(viewport), service_workers="block")
            events=lab11.debug(page)
            page.set_default_timeout(3500)
            if url:
                origin = urlsplit(url).netloc
                page.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url)[:2] ==
                           ("http", origin) else route.abort())
                page.goto(url, wait_until="domcontentloaded", timeout=12000)
            else:
                page.set_content((ROOT / "store.html").read_text(encoding="utf8").replace("__BUILD__", build))
            studio.capture(page,0,"Page loaded","Ready")
            for index, row in enumerate(results,1):
                with database() as db:
                    automation.checkpoint(db)
                automation.logger.get()(f"{index} · {row['action']} {row['selector']}")
                started = time.monotonic()
                try:
                    el = page.locator(row["selector"])
                    if row["fallback"] and el.count() == 0:
                        try:
                            el.wait_for(state="attached", timeout=900)
                        except BrowserError:
                            alternative = page.locator(row["fallback"])
                            if el.count() == 0 and alternative.count() == 1 and alternative.is_visible():
                                el = alternative
                                row["recovered"] = row["fallback"]
                    action = row["action"]
                    if action == "click":
                        el.click()
                    elif action == "fill":
                        el.fill(row["value"])
                    else:
                        el.wait_for(state="visible")
                        if action == "text":
                            end = time.monotonic() + 1.5
                            while True:
                                row["actual"] = el.inner_text().strip()[:1000]
                                if row["actual"] == row["value"]:
                                    break
                                if time.monotonic() >= end:
                                    status = "Failed"
                                    break
                                page.wait_for_timeout(100)
                        else:
                            row["actual"] = "Visible"
                except BrowserError as exc:
                    row["actual"] = str(exc).splitlines()[0][:300]
                    status = "Failed"
                row.update(status=status, ms=round(1000 * (time.monotonic() - started)))
                automation.logger.get()(f"{status} · {row['ms']} ms")
                studio.capture(page,index,row["action"]+" "+row["selector"],status)
                if status == "Failed":
                    break
            image = base64.b64encode(page.screenshot(type="jpeg", quality=78)).decode()
        finally:
            browser.close()
    return status, results, image, events


def run(suite: Suite):
    with database() as db:
        project = db.execute("SELECT * FROM projects WHERE id=?", (suite.project,)).fetchone()
    if not project:
        raise HTTPException(404, "Unknown project")
    steps = preview(suite)["steps"]
    start = time.monotonic()
    try:
        status, results, image, events = run_browser(project["url"], suite.build, steps, suite.browser,suite.viewport)
    except BrowserError as exc:
        raise HTTPException(400, f"Check {suite.browser} installation and the target app. " + str(exc).splitlines()[0])
    with database() as db:
        # Serialize cancellation and committing a run, including its job link.
        db.execute("BEGIN IMMEDIATE")
        automation.checkpoint(db)
        number=db.execute("""INSERT INTO runs(project,title,build,status,duration,steps,image,browser)
            VALUES (?,?,?,?,?,?,?,?)""", (suite.project, suite.title, suite.build if suite.project == 1 else "local",
            status, round(1000 * (time.monotonic() - start)), json.dumps(results), image, suite.browser)).lastrowid
        db.execute("UPDATE jobs SET result=? WHERE id=?", (number, automation.current_job.get()))
        db.execute("INSERT INTO debug_runs VALUES(?,?,?)",(number,suite.viewport,json.dumps(events)))
        return number


@app.get("/history/{project}")
def history(project: int):
    with database() as db:
        return [dict(r) for r in db.execute("""SELECT id,created,status,title,duration,build,browser,coalesce((SELECT viewport FROM debug_runs WHERE run=runs.id),'desktop') AS viewport,baseline,pixels FROM runs LEFT JOIN comparisons ON comparisons.run=runs.id
            WHERE project=? ORDER BY id DESC LIMIT 50""", (project,))]


@app.get("/result/{number}")
def result(number: int):
    with database() as db:
        row = db.execute("SELECT *, (SELECT max(id) FROM jobs WHERE result=runs.id) AS job FROM runs WHERE id=?", (number,)).fetchone()
        info=db.execute("SELECT * FROM debug_runs WHERE run=?",(number,)).fetchone()
    if not row:
        raise HTTPException(404, "Run unavailable")
    steps = json.loads(row["steps"])
    return dict(dict(row), steps=steps, viewport=info["viewport"] if info else "desktop",events=json.loads(info["events"]) if info else [],category=classify(steps), diagnosis=explain(steps))


import repository
repository.install(app,database)
import workspace_ops
workspace_ops.install(app,database,quality.answer)
lab11.install(app,database,Suite,preview)
workspace10.install(app,database)
studio.install(app,database,Suite,preview)
quality.install(app,database)
automation.install(app, database, Suite, run, preview)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8765)

