import sqlite3,uuid
from contextlib import closing
from fastapi import HTTPException
from fastapi.responses import FileResponse
import auth
import studio

def folder():
    p=auth.workspace.get()
    d=p.parent/"snapshots"/p.stem
    d.mkdir(parents=True,exist_ok=True)
    return d

def check(db):
    if db.execute("SELECT 1 FROM jobs WHERE state IN ('Queued','Running','Stopping')").fetchone():
        raise HTTPException(409,"Wait for all queued jobs to finish.")

def backup(db):
    key=uuid.uuid4().hex
    tmp=folder()/(key+".tmp")
    with closing(sqlite3.connect(tmp)) as dest:
        db.backup(dest)
        if dest.execute("PRAGMA quick_check").fetchone()[0]!="ok":
            raise HTTPException(409,"Backup check failed")
    tmp.rename(tmp.with_suffix(".db"))
    return key

def path(key):
    if key not in [p.stem for p in folder().glob("*.db")]:
        raise HTTPException(404,"Unknown snapshot")
    return folder()/(key+".db")

def install(app,database,answer):
    @app.get("/overview")
    def overview():
        with database() as db:
            out=[]
            for p in db.execute("SELECT id,name FROM projects ORDER BY id"):
                rows=db.execute("SELECT id,status,created,browser,title FROM runs WHERE project=? ORDER BY id DESC LIMIT 50",(p["id"],)).fetchall()
                out.append(dict(**dict(p),runs=[dict(r) for r in rows],
                  schedules=db.execute("SELECT COUNT(*) FROM library WHERE project=? AND minutes>0",(p["id"],)).fetchone()[0]))
            return out

    @app.get("/snapshots")
    def copies():
        return [dict(key=p.stem,size=p.stat().st_size,created=p.stat().st_mtime)
                for p in sorted(folder().glob("*.db"),key=lambda f:f.stat().st_mtime,reverse=True)]

    @app.post("/snapshots")
    def save():
        with database() as db:
            check(db)
            return backup(db)

    @app.get("/snapshots/{key}")
    def download(key:str):
        return FileResponse(path(key),filename=key+".sqlite",media_type="application/octet-stream")

    @app.post("/restore/{key}")
    def restore(key:str,data:dict):
        if data.get("confirm")!="RESTORE":
            raise HTTPException(400,"Type RESTORE to proceed.")
        with closing(sqlite3.connect(path(key))) as src, database() as db:
            if src.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                raise HTTPException(409,"Invalid snapshot")
            check(src)
            db.execute("BEGIN IMMEDIATE")
            check(db)
            with closing(sqlite3.connect(auth.workspace.get())) as reader:
                fallback=backup(reader)
            for table in ("debug_runs","examples11","memory","api_checks","api_templates","projects","runs","library","jobs","comparisons","baselines","references_v6","sqlite_sequence"):
                if not src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    if table in ("debug_runs","examples11","memory","api_checks","api_templates"):
                        db.execute("DELETE FROM "+table)
                        continue
                    raise HTTPException(409,"Snapshot is missing required data.")
                rows=src.execute("SELECT * FROM "+table)
                marks=",".join("?" for _ in rows.description)
                db.execute("DELETE FROM "+table)
                db.executemany("INSERT INTO "+table+" VALUES ("+marks+")",rows)
            db.execute("UPDATE library SET minutes=0,due=NULL")
            studio.clear()
            return {"recovery":fallback}

    @app.post("/coach/{project}")
    def coach(project:int,data:dict):
        question=str(data.get("question",""))[:300]
        with database() as db:
            rows=db.execute("SELECT id,status,build,browser,duration FROM runs WHERE project=? ORDER BY id DESC LIMIT 12",(project,)).fetchall()
            if not rows:
                raise HTTPException(400,"Run a test first.")
            evidence=answer(db,project,question)
            memory=db.execute("SELECT note FROM memory WHERE project=?",(project,)).fetchone()
            if memory:
                question+="\nProject notes: "+memory[0]
        from local_ai import LOCK,engine,MODEL
        if not MODEL.exists():
            raise HTTPException(503,"Install Qwen with SetupAI.cmd.")
        records=" ".join(f"#{r['id']} {r['browser']} {r['build']} {r['status']} {r['duration']}ms" for r in rows)
        prompt=("<|im_start|>system\nUse the run data to recommend one next test. Use two English sentences. "
                "Do not invent results.<|im_end|>\n<|im_start|>user\n"+question+"\n"+records+"\n"+evidence[:350]+"<|im_end|>\n<|im_start|>assistant\n")
        try:
            with LOCK:
                tip=engine()(prompt,max_tokens=92,temperature=0,stop=["<|im_end|>"])["choices"][0]["text"].strip()
        except (ValueError,ImportError,RuntimeError,OSError):
            raise HTTPException(503,"Check local AI setup or shorten the question.")
        return dict(evidence=evidence,tip=tip,runs=[r["id"] for r in rows])

