"""Responsive browser sessions, page diagnostics and project test data."""
from base64 import b64encode
from queue import Queue, Empty
from threading import Lock, Thread
from urllib.parse import urlsplit
import json
import re
from fastapi import HTTPException
from pydantic import BaseModel,Field
from playwright.sync_api import sync_playwright
import auth, studio, quality

SIZES={"desktop":(1060,680),"tablet":(768,1024),"phone":(390,844)}
SCHEMA="""
CREATE TABLE IF NOT EXISTS debug_runs(run INTEGER PRIMARY KEY,viewport TEXT,events TEXT);
CREATE TABLE IF NOT EXISTS examples11(project INTEGER PRIMARY KEY,items TEXT);
"""

def size(name):
    w,h=SIZES[name]
    return dict(width=w,height=h)

def debug(page):
    events=[]
    def push(kind,detail):
        if len(events)<120:
            events.append(dict(kind=kind,detail=str(detail)[:240]))
    def request(r):
        return f"{r.method} {urlsplit(r.url).path[:140]}"
    page.on("response",lambda r:push("HTTP",f"{r.status} {request(r.request)}"))
    page.on("requestfailed",lambda r:push("Failed",request(r)))
    page.on("pageerror",lambda err:push("Error",err))
    page.on("console",lambda msg:push(msg.type.upper(),msg.text) if msg.type in ("error","warning") else None)
    return events

class Dataset(BaseModel):
    rows:list[dict[str,str]]=Field(min_length=1,max_length=20)

sessions={}
lock=Lock()

def record(key,channel,url,viewport,first):
    reply=first
    try:
        with sync_playwright() as pw:
            browser=quality.launch(pw,"msedge")
            try:
                page=browser.new_page(viewport=size(viewport),service_workers="block")
                page.context.route("**/*",lambda r:r.continue_() if urlsplit(r.request.url)[:2]==urlsplit(url)[:2] else r.abort())
                page.context.on('page',lambda popup:popup.close())
                page.set_default_timeout(4000)
                page.goto(url,wait_until="domcontentloaded",timeout=10000)
                steps=[]
                while True:
                    page.wait_for_timeout(220)
                    controls=page.evaluate(studio.FIND.replace("1060",str(SIZES[viewport][0])).replace("680",str(SIZES[viewport][1])))
                    image=page.screenshot(type="jpeg",quality=70,mask=[page.locator('input[type=password]')])
                    reply.put(dict(controls=controls,steps=steps.copy(),image=b64encode(image).decode(),size=size(viewport)))
                    try:
                        cmd,reply=channel.get(timeout=120)
                    except Empty:
                        return
                    if cmd.get("action")=="close":
                        reply.put({"closed":True})
                        return
                    if cmd.get("action")=="refresh":
                        continue
                    action=cmd.get("action")
                    n=cmd.get("index")
                    if type(n)!=int or not 0<=n<len(controls) or action not in ("click","fill","visible","text") or len(steps)>=20:
                        raise ValueError("Select a visible control. A recording allows up to 20 steps.")
                    c=controls[n]
                    selector=c["selector"]
                    el=page.locator(selector)
                    value=""
                    if action=="click":
                        el.click()
                    elif action=="fill":
                        value=str(cmd.get("value",""))
                        if len(value)>300 or any(i in value for i in "|\n\r") or el.get_attribute("type")=="password":
                            raise ValueError("Use a short synthetic text value.")
                        el.fill(value)
                    elif action=="text":
                        value=c["text"]
                        if not value:
                            raise ValueError("Select a short single-line label to check text.")
                    steps.append(dict(action=action,selector=selector,value=value,fallback=""))
            finally:
                browser.close()
    except Exception as e:
        reply.put({"error":str(e).splitlines()[0][:200]})
    finally:
        with lock:
            if sessions.get(key) is channel:
                sessions.pop(key,None)

def install(app,database,Suite,preview):
    @app.post("/record/{project}")
    def recording(project:int,data:dict):
        key=(auth.workspace.get(),project)
        reply=Queue()
        with lock:
            channel=sessions.get(key)
            if data.get("action")=="start":
                with database() as db:
                    row=db.execute("SELECT url FROM projects WHERE id=?",(project,)).fetchone()
                if not row or not row["url"] or data.get("viewport") not in SIZES:
                    raise HTTPException(400,"Select a local app and viewport.")
                if channel:
                    channel.put((dict(action="close"),Queue()))
                if len(sessions)>=4 and not channel:
                    raise HTTPException(409,"Close an existing recording first.")
                channel=sessions[key]=Queue()
                Thread(target=record,args=(key,channel,row["url"],data["viewport"],reply),daemon=True).start()
            elif channel:
                channel.put((data,reply))
            else:
                raise HTTPException(409,"Recording expired. Start again.")
        try:
            result=reply.get(timeout=20)
        except Empty:
            raise HTTPException(408,"Recording timed out.")
        if "error" in result:
            raise HTTPException(400,result["error"])
        return result

    @app.get("/data11/{project}")
    def examples(project:int):
        with database() as db:
            row=db.execute("SELECT items FROM examples11 WHERE project=?",(project,)).fetchone()
        return json.loads(row[0]) if row else []

    @app.post("/data11/{project}")
    def save(project:int,data:Dataset):
        for item in data.rows:
            if not item or len(item)>16 or any(not re.fullmatch(r"[a-zA-Z_]\w{0,39}",k) or len(v)>200 or any(c in v for c in "|\n\r") for k,v in item.items()):
                raise HTTPException(400,"Use short field names and single-line synthetic values.")
        with database() as db:
            db.execute("INSERT OR REPLACE INTO examples11 VALUES(?,?)",(project,json.dumps(data.rows)))
        return True

    @app.post("/variants")
    def variants(suite:Suite,save:bool=False):
        rows=examples(suite.project)
        if not rows:
            raise HTTPException(400,"Save at least one example.")
        plans=[]
        for index,row in enumerate(rows,1):
            def sub(s):
                try:
                    return re.sub(r"{{(\w+)}}",lambda m:row[m[1]],s)
                except KeyError as e:
                    raise HTTPException(400,f"Row {index} needs {e.args[0]}.")
            obj=suite.model_dump()
            obj["title"]=sub(obj["title"])
            for step in obj["steps"]:
                step["value"]=sub(step["value"])
            try:
                variant=Suite.model_validate(obj)
            except ValueError:
                raise HTTPException(400,"Expanded test is too long.")
            checks=preview(variant)["steps"]
            plans.append(dict(name=f"{variant.title[:45]} / {variant.viewport} {index}",steps=len(checks),payload=obj))
        if save:
            import sqlite3
            try:
                with database() as db:
                    for item in plans:
                        db.execute("INSERT INTO library(project,name,payload) VALUES(?,?,?)",(suite.project,item["name"],json.dumps(item["payload"])))
            except sqlite3.IntegrityError:
                raise HTTPException(409,"Suite names already exist. Change the title or remove the previous variants.")
        return plans

