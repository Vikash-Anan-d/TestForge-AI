"""Two bounded Edge workers, per-account SQLite queues and recurring suites."""
import asyncio
import json
import logging
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from contextvars import ContextVar

import auth
import studio
from quality import rank
from fastapi import HTTPException
from pydantic import BaseModel, Field
from visual import compare

SCHEMA = """
CREATE TABLE IF NOT EXISTS library(
 id INTEGER PRIMARY KEY AUTOINCREMENT, project INTEGER, name TEXT, payload TEXT,
 minutes INTEGER DEFAULT 0, due REAL, UNIQUE(project,name));
CREATE TABLE IF NOT EXISTS jobs(
 id INTEGER PRIMARY KEY AUTOINCREMENT, project INTEGER, saved INTEGER, label TEXT,
 payload TEXT, state TEXT DEFAULT 'Queued', log TEXT DEFAULT '', result INTEGER);
CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state);
CREATE TABLE IF NOT EXISTS comparisons(run INTEGER PRIMARY KEY, baseline INTEGER, pixels INTEGER);
CREATE TABLE IF NOT EXISTS baselines(project INTEGER,title TEXT,run INTEGER,PRIMARY KEY(project,title));
"""
logger = ContextVar("job_logger", default=lambda msg: None)


current_job = ContextVar("job_id", default=None)


class Cancelled(Exception):
    pass


def checkpoint(db):
    number = current_job.get()
    if number is not None and not db.execute(
        "SELECT 1 FROM jobs WHERE id=? AND state='Running'", (number,)
    ).fetchone():
        raise Cancelled()


def cancel_job(db, number):
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT state,result FROM jobs WHERE id=?", (number,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown job")
    state, result = row
    if state in ("Cancelled", "Stopping"):
        return state
    if result is not None or state not in ("Queued", "Running", "Stopping"):
        raise HTTPException(409, "Job already finished.")
    state = "Cancelled" if state == "Queued" else "Stopping"
    message = "Cancelled before launch." if state == "Cancelled" else "Stop requested."
    db.execute("UPDATE jobs SET state=?,payload=NULL,log=log||? WHERE id=?",
               (state, message + "\n", number))
    return state


def migrate(db):
    columns = {row[1] for row in db.execute("PRAGMA table_info(runs)")}
    if columns and "browser" not in columns:
        db.execute("BEGIN IMMEDIATE")
        if "browser" not in {row[1] for row in db.execute("PRAGMA table_info(runs)")}:
            db.execute("ALTER TABLE runs ADD COLUMN browser TEXT NOT NULL DEFAULT 'msedge'")
        db.commit()
    db.execute("""CREATE TABLE IF NOT EXISTS references_v6(project INTEGER,title TEXT,browser TEXT,run INTEGER,
        PRIMARY KEY(project,title,browser))""")
    db.execute("INSERT OR IGNORE INTO references_v6 SELECT project,title,'msedge',run FROM baselines")


class Schedule(BaseModel):
    minutes: int = Field(ge=0, le=10080)


class Batch(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=20)


def install(app, database, Suite, run, preview):
    def submit(db, suite, label, saved=None):
        preview(suite)
        if not db.execute("SELECT 1 FROM projects WHERE id=?", (suite.project,)).fetchone():
            raise HTTPException(404, "Project unavailable")
        if db.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('Queued','Running','Stopping')").fetchone()[0] >= 40:
            raise HTTPException(409, "Queue full. Retry after some jobs finish.")
        return db.execute("INSERT INTO jobs(project,saved,label,payload) VALUES(?,?,?,?)",
                          (suite.project, saved, label, suite.model_dump_json())).lastrowid

    def worker(path, job):
        token = auth.workspace.set(path)

        def log(message):
            with database() as db:
                db.execute("UPDATE jobs SET log=log||? WHERE id=?",
                           (time.strftime("%H:%M:%S ") + message + "\n", job["id"]))

        job_token = current_job.set(job["id"])
        mark = logger.set(log)
        recording=studio.start(job["id"])
        result = None
        state = "Error"
        try:
            with database() as db:
                checkpoint(db)
            log("Starting " + json.loads(job["payload"]).get("browser","msedge"))
            result = run(Suite.model_validate_json(job["payload"]))
            with database() as db:
                state = db.execute("SELECT status FROM runs WHERE id=?", (result,)).fetchone()[0]
            log(f"{state} · run #{result}")
            try:
                diff = visual(result)
                if "count" in diff:
                    with database() as db:
                        db.execute("INSERT OR REPLACE INTO comparisons VALUES(?,?,?)",
                                   (result, diff["baseline"], diff["count"]))
                    log(f"Baseline #{diff['baseline']} · {diff['count']} changed pixels")
            except (OSError, ValueError, sqlite3.Error):
                log("Comparison unavailable. Review this screenshot manually.")
        except Cancelled:
            state = "Cancelled"
        except Exception as exc:
            log(str(getattr(exc, "detail", exc))[:300])
        finally:
            with database() as db:
                db.execute("""UPDATE jobs SET state=CASE WHEN state='Stopping' THEN 'Cancelled' ELSE ? END,
                    result=?,payload=NULL WHERE id=?""", (state,result,job["id"]))
            current_job.reset(job_token)
            studio.current.reset(recording)
            logger.reset(mark)
            auth.workspace.reset(token)

    def tick(pool, active, opened):
        for future in list(active):
            if future.done():
                active.remove(future)
                if future.exception():
                    logging.error("Worker error %s", future.exception())
        for path in auth.directory.glob("*.sqlite"):
            if path.name == "accounts.sqlite":
                continue
            token = auth.workspace.set(path)
            try:
                with database() as db:
                    if path not in opened:
                        db.executescript(__import__("lab11").SCHEMA+SCHEMA)
                        migrate(db)
                        db.execute("UPDATE jobs SET state='Cancelled',payload=NULL WHERE state='Stopping'")
                        db.execute("UPDATE jobs SET state='Interrupted',payload=NULL WHERE state='Running'")
                        opened.add(path)
                    now = time.time()
                    for item in db.execute("SELECT * FROM library WHERE minutes>0 AND due<=?", (now,)).fetchall():
                        if db.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('Queued','Running','Stopping')").fetchone()[0] >= 40:
                            break
                        if not db.execute("SELECT 1 FROM jobs WHERE saved=? AND state IN ('Queued','Running','Stopping')",
                                          (item["id"],)).fetchone():
                            submit(db, Suite.model_validate_json(item["payload"]), item["name"], item["id"])
                        db.execute("UPDATE library SET due=? WHERE id=?", (now+60*item["minutes"],item["id"]))
                    jobs = db.execute("SELECT * FROM jobs WHERE state='Queued' ORDER BY id LIMIT ?",
                                      (2-len(active),)).fetchall()
                    claimed = []
                    for job in jobs:
                        if db.execute("UPDATE jobs SET state='Running' WHERE id=? AND state='Queued'",
                                      (job["id"],)).rowcount:
                            claimed.append(job)
                for job in claimed:
                    active.add(pool.submit(worker, path, dict(job)))
            except (sqlite3.Error, HTTPException, ValueError):
                logging.exception("Queue scan failed")
            finally:
                auth.workspace.reset(token)

    @asynccontextmanager
    async def lifespan(_):
        pool = ThreadPoolExecutor(max_workers=2)
        stop = asyncio.Event()

        async def dispatch():
            active, opened = set(), set()
            while not stop.is_set():
                await asyncio.to_thread(tick, pool, active, opened)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=.55)
                except asyncio.TimeoutError:
                    pass
        loop = asyncio.create_task(dispatch())
        try:
            yield
        finally:
            stop.set()
            await loop
            await asyncio.to_thread(pool.shutdown)

    app.router.lifespan_context = lifespan

    @app.post("/cancel/{number}")
    def cancel(number: int):
        with database() as db:
            return cancel_job(db, number)

    @app.post("/enqueue")
    def enqueue(suite: Suite):
        with database() as db:
            return submit(db, suite, suite.title)

    @app.post("/run")
    async def compatible_run(suite: Suite):
        number = enqueue(suite)
        while True:
            row = status(number)
            if row["result"]:
                return row["result"]
            if row["state"] not in ("Queued", "Running", "Stopping"):
                raise HTTPException(400, row["log"])
            await asyncio.sleep(.4)

    @app.post("/library")
    def save(suite: Suite, name: str):
        preview(suite)
        if not 1 <= len(name.strip()) <= 70:
            raise HTTPException(400, "Use a suite name of 1–70 characters.")
        with database() as db:
            try:
                return db.execute("INSERT INTO library(project,name,payload) VALUES(?,?,?)",
                                  (suite.project, name.strip(), suite.model_dump_json())).lastrowid
            except sqlite3.IntegrityError:
                raise HTTPException(409, "Choose a new suite name.")

    @app.post("/schedule/{number}")
    def schedule(number: int, data: Schedule):
        with database() as db:
            db.execute("UPDATE library SET minutes=?,due=? WHERE id=?",
                       (data.minutes, time.time()+data.minutes*60, number))
        return True

    @app.post("/remove/{number}")
    def remove(number: int):
        with database() as db:
            db.execute("DELETE FROM library WHERE id=?", (number,))
        return True

    @app.post("/batch")
    def batch(data: Batch):
        ids = []
        with database() as db:
            for number in dict.fromkeys(data.ids):
                row = db.execute("SELECT * FROM library WHERE id=?", (number,)).fetchone()
                if not row:
                    raise HTTPException(404, "Suite unavailable")
                ids.append(submit(db, Suite.model_validate_json(row["payload"]), row["name"], number))
        return ids

    @app.get("/queue/{project}")
    def queue(project: int):
        with database() as db:
            suites = [dict(r) for r in db.execute("SELECT * FROM library WHERE project=? ORDER BY id", (project,))]
            jobs = [dict(r) for r in db.execute("""SELECT id,label,state,log,CASE WHEN state!='Running' THEN result END AS result FROM jobs WHERE project=?
                ORDER BY (state IN ('Queued','Running','Stopping')) DESC,id DESC LIMIT 50""", (project,))]
            rank(db,suites)
            return dict(suites=suites, jobs=jobs)

    @app.get("/job/{number}")
    def status(number: int):
        with database() as db:
            job = db.execute("SELECT state,log,CASE WHEN state!='Running' THEN result END AS result FROM jobs WHERE id=?", (number,)).fetchone()
            if not job:
                raise HTTPException(404, "Unknown job")
            return dict(job)

    @app.post("/baseline/{number}")
    def pin(number: int):
        with database() as db:
            row = db.execute("SELECT * FROM runs WHERE id=? AND status='Passed'", (number,)).fetchone()
            if not row:
                raise HTTPException(400, "Select a passing run.")
            info=db.execute("SELECT viewport FROM debug_runs WHERE run=?",(number,)).fetchone()
            suffix=":"+info[0] if info and info[0]!="desktop" else ""
            db.execute("INSERT OR REPLACE INTO references_v6 VALUES(?,?,?,?)",(row["project"],row["title"],row["browser"]+suffix,number))
        return True

    @app.get("/visual/{number}")
    def visual(number: int):
        with database() as db:
            row = db.execute("""SELECT r.image current,b.run,a.image original FROM runs r
               JOIN references_v6 b ON r.title=b.title AND r.project=b.project AND (r.browser || COALESCE((SELECT ':'||viewport FROM debug_runs WHERE run=r.id AND viewport!='desktop'),''))=b.browser
               JOIN runs a ON a.id=b.run WHERE r.id=?""", (number,)).fetchone()
        if not row:
            return {}
        if row["run"] == number:
            return {"baseline": number}
        return dict(baseline=row["run"], **compare(row["original"],row["current"]))

