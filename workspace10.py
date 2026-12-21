"""Project-local functional API checks and browser run recommendations."""
import json
import math
import statistics
import time
from urllib.parse import urlsplit
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

SCHEMA="""
CREATE TABLE IF NOT EXISTS memory(project INTEGER PRIMARY KEY, note TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_checks(id INTEGER PRIMARY KEY,project INTEGER,created TEXT DEFAULT CURRENT_TIMESTAMP,
    method TEXT,path TEXT,status INTEGER,passed INTEGER,median REAL,p95 REAL,samples TEXT);
CREATE TABLE IF NOT EXISTS api_templates(project INTEGER,name TEXT,payload TEXT,PRIMARY KEY(project,name));
"""

class Note(BaseModel):
    note:str=Field(max_length=750)

class Check(BaseModel):
    method:Literal["GET","POST"]="GET"
    path:str=Field(min_length=1,max_length=400)
    body:str=Field(default="",max_length=8000)
    status:int=Field(default=200,ge=100,le=599)
    contains:str=Field(default="",max_length=250)
    limit:int=Field(default=1500,ge=1,le=30000)
    repeat:int=Field(default=1,ge=1,le=10)

def target(db,project):
    row=db.execute("SELECT url FROM projects WHERE id=?",(project,)).fetchone()
    if not row:
        raise HTTPException(404,"Unknown project")
    return row[0]

def validate(spec):
    if not spec.path.startswith("/") or spec.path.startswith("//") or any(c in spec.path for c in "\\#\r\n\t "):
        raise HTTPException(400,"Use a relative path beginning with one slash, such as /products.")
    if spec.method=="POST":
        if spec.repeat!=1:
            raise HTTPException(400,"POST must run once.")
        try:
            json.loads(spec.body)
        except (ValueError,RecursionError):
            raise HTTPException(400,"Provide a valid JSON body.")

def install(app,database):
    demo=FastAPI()

    @demo.get("/sandbox/products")
    def products():
        return {"product":"Field Notebook","price":250,"currency":"INR"}

    @demo.post("/sandbox/quote")
    def quote(data:dict):
        n=data.get("quantity")
        if type(n)!=int or not 1<=n<=9:
            raise HTTPException(400,"Use a quantity of 1 to 9.")
        return {"total":n*(225 if data.get("code")=="SAVE10" else 250)}

    @app.get("/lab/{project}")
    def overview(project:int):
        with database() as db:
            target(db,project)
            note=db.execute("SELECT note FROM memory WHERE project=?",(project,)).fetchone()
            runs=[dict(r) for r in db.execute("SELECT * FROM api_checks WHERE project=? ORDER BY id DESC LIMIT 30",(project,))]
            templates=[dict(r) for r in db.execute("SELECT name,payload FROM api_templates WHERE project=? ORDER BY name",(project,))]
            history=db.execute("SELECT id,title,status,duration,browser,build FROM runs WHERE project=? ORDER BY id DESC LIMIT 50",(project,)).fetchall()
            tips=[]
            seen=set()
            for r in history:
                key=(r["title"],r["browser"],r["build"])
                if key in seen:
                    continue
                seen.add(key)
                if r["status"]=="Failed":
                    tips.append(dict(id=r["id"],label=f"Recheck #{r['id']} · {r['title'][:65]}",reason=f"Latest result failed on {r['browser']} ({r['build']})."))
            if history:
                slow=max(history,key=lambda r:r["duration"])
                tips.append(dict(id=slow["id"],label=f"Review the slowest run · #{slow['id']}",reason=f"{slow['duration']} ms including browser startup. Repeat to check consistency."))
            return dict(note=note[0] if note else "",runs=runs,templates=templates,tips=tips[:5])

    @app.post("/memory/{project}")
    def remember(project:int,data:Note):
        with database() as db:
            target(db,project)
            db.execute("INSERT OR REPLACE INTO memory VALUES(?,?)",(project,data.note.strip()))
        return True

    @app.post("/template/{project}")
    def save(project:int,data:Check,name:str):
        validate(data)
        if not 1<=len(name.strip())<=70:
            raise HTTPException(400,"Choose a request name of 1–70 characters.")
        with database() as db:
            target(db,project)
            db.execute("INSERT OR REPLACE INTO api_templates VALUES(?,?,?)",(project,name.strip(),data.model_dump_json()))
        return True

    @app.post("/probe/{project}")
    async def probe(project:int,spec:Check):
        validate(spec)
        with database() as db:
            url=target(db,project)
        if url:
            parts=urlsplit(url)
            if parts.scheme!="http" or parts.hostname not in ("localhost","127.0.0.1") or parts.port==8765:
                raise HTTPException(400,"Only registered local applications are supported.")
            address="http://"+parts.netloc+spec.path
            transport=None
        else:
            if (spec.method,spec.path) not in (("GET","/products"),("POST","/quote")):
                raise HTTPException(400,"The demo accepts GET /products or POST /quote.")
            transport=httpx.ASGITransport(app=demo)
            address="http://127.0.0.1/sandbox"+spec.path
        timings=[]
        outcomes=[]
        body=""
        async with httpx.AsyncClient(transport=transport,timeout=5,follow_redirects=False,trust_env=False) as client:
            for i in range(spec.repeat):
                start=time.perf_counter()
                try:
                    async with client.stream(spec.method,address,content=spec.body.encode() if spec.method=="POST" else None,
                                             headers={"Content-Type":"application/json","X-Forge":"1","Origin":"http://127.0.0.1"} if not url else {"Content-Type":"application/json"}) as response:
                        raw=bytearray()
                        async for chunk in response.aiter_bytes():
                            raw.extend(chunk)
                            if len(raw)>256000:
                                raise HTTPException(400,"Response exceeds 256 KB.")
                        body=raw.decode("utf8","replace")
                        status=response.status_code
                except httpx.HTTPError as e:
                    raise HTTPException(400,"Request failed. Check the local server and port.") from e
                ms=round((time.perf_counter()-start)*1000,2)
                timings.append(ms)
                outcomes.append(dict(status=status,ms=ms,match=spec.contains in body,passed=status==spec.status and spec.contains in body and ms<=spec.limit))
        median=round(statistics.median(timings),2)
        p95=sorted(timings)[math.ceil(.95*len(timings))-1]
        passed=all(s["passed"] for s in outcomes)
        with database() as db:
            db.execute("INSERT INTO api_checks(project,method,path,status,passed,median,p95,samples) VALUES(?,?,?,?,?,?,?,?)",
                       (project,spec.method,spec.path,status,passed,median,p95,json.dumps(outcomes)))
        return dict(samples=outcomes,passed=passed,median=median,p95=p95,body=body[:12000],truncated=len(body)>12000)

