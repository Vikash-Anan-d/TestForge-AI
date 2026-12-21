"""Ephemeral playback and interactive control discovery for local UI tests."""
import base64
import io
import json
import time
import zipfile
from collections import OrderedDict
from contextvars import ContextVar
from threading import Lock
from urllib.parse import urlsplit
from fastapi import HTTPException,Response
from playwright.sync_api import sync_playwright,Error
import auth
import quality

current=ContextVar("recording",default=None)
frames=OrderedDict()
mutex=Lock()

def start(job):
    key=(auth.workspace.get(),job)
    with mutex:
        frames[key]=(time.monotonic(),[])
        frames.move_to_end(key)
        while len(frames)>16:
            frames.popitem(last=False)
    return current.set(key)

def clear():
    with mutex:
        for key in list(frames):
            if key[0]==auth.workspace.get():
                del frames[key]

def capture(page,index,label,status):
    key=current.get()
    if not key:
        return
    try:
        image=page.screenshot(type="jpeg",quality=46,timeout=1500,mask=[page.locator("input[type=password]")])
    except Error:
        return
    with mutex:
        if key in frames:
            pack=frames[key][1]
            if len(pack)<21 and len(image)<750000:
                pack.append(dict(index=index,label=label,status=status,image=base64.b64encode(image).decode()))

FIND=r"""() => {
 const visible=[]
 for(const el of document.querySelectorAll('button,a[href],input,textarea,h1,h2,h3,select,[role=button],[data-testid],label,output')){
   const r=el.getBoundingClientRect()
   if(r.width<2||r.height<2||r.bottom<=0||r.top>=680||r.left>=1060||r.right<=0||getComputedStyle(el).visibility==='hidden')continue
   if(el.type==='password'||el.type==='file'||el.type==='hidden')continue
   const parts=[]
   for(let e=el;e;e=e.parentElement){
     if(e.id&&document.querySelectorAll('#'+CSS.escape(e.id)).length===1){parts.unshift('#'+CSS.escape(e.id));break}
     parts.unshift(e.localName+':nth-child('+(Array.from(e.parentElement?.children||[e]).indexOf(e)+1)+')')
   }
   const selector=parts.join(' > ')
   if(selector.length>180||selector.includes('|')||document.querySelector(selector)!==el)continue
   const text=(el.innerText||'').trim()
   visible.push({selector,label:(text||el.getAttribute('aria-label')||el.placeholder||el.name||el.id||el.localName).slice(0,65),
   text:text.length<=300&&!/[|\r\n]/.test(text)?text:'',kind:el.localName,
   x:Math.max(0,r.left),y:Math.max(0,r.top),w:Math.min(1060,r.right)-Math.max(0,r.left),h:Math.min(680,r.bottom)-Math.max(0,r.top)})
   if(visible.length>=60)break
 }
 return visible
}"""

def install(app,database,Suite,preview):
    @app.get("/frames/{job}")
    def playback(job:int,offset:int=0):
        with mutex:
            key=(auth.workspace.get(),job)
            for k in list(frames):
                if time.monotonic()-frames[k][0]>900:
                    del frames[k]
            return frames[key][1][max(0,offset):] if key in frames else []

    @app.post("/inspect-ui/{project}")
    def inspect(project:int):
        with database() as db:
            row=db.execute("SELECT url FROM projects WHERE id=?",(project,)).fetchone()
        if not row or not row["url"]:
            raise HTTPException(400,"Select your own local application.")
        url=row["url"]
        try:
            with sync_playwright() as pw:
                browser=quality.launch(pw,"msedge")
                try:
                    page=browser.new_page(viewport={"width":1060,"height":680},service_workers="block")
                    page.context.route("**/*",lambda r:r.continue_() if urlsplit(r.request.url)[:2]==urlsplit(url)[:2] else r.abort())
                    page.goto(url,wait_until="domcontentloaded",timeout=12000)
                    page.wait_for_timeout(400)
                    controls=page.evaluate(FIND)
                    img=page.screenshot(type="jpeg",quality=76,mask=[page.locator("input[type=password]")])
                    return dict(controls=controls,image=base64.b64encode(img).decode())
                finally:
                    browser.close()
        except Error as e:
            raise HTTPException(400,"Could not load the local application. Check the URL and server.") from e

    @app.post("/workflow")
    def workflow(suite:Suite):
        with database() as db:
            project=db.execute("SELECT url FROM projects WHERE id=?",(suite.project,)).fetchone()
        if not project:
            raise HTTPException(404,"Unknown project")
        steps=[s.model_dump() for s in preview(suite)["steps"]]
        archive=io.BytesIO()
        with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED) as z:
            z.writestr(".github/workflows/testforge-browser.yml",WORKFLOW)
            from lab11 import size
            z.writestr("testforge/run.py",RUNNER.replace(str(dict(width=1060,height=680)).replace(" ",""),repr(size(suite.viewport))))
            z.writestr("testforge/steps.json",json.dumps(steps,indent=2))
            if suite.project==1:
                from pathlib import Path
                z.writestr("testforge/site/index.html",Path(__file__).with_name("store.html").read_text(encoding="utf8").replace("__BUILD__",suite.build))
            z.writestr("testforge/USAGE.txt","Review steps.json before committing. It includes literal test values. Use synthetic inputs only. Copy the extracted folders to your repository root. The manual workflow runs Chromium on Windows. For a custom app, place its static build in testforge/site with index.html at the root. For a dynamic app replace the web server startup in run.py with your own local test server on port 4173. No credentials are included by TestForge. Run python testforge/run.py from the repository root after installing Playwright and Chromium.")
        return Response(archive.getvalue(),media_type="application/zip")

WORKFLOW="""name: TestForge browser test
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  verify:
    runs-on: windows-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      - run: python -m pip install playwright==1.66.1
      - run: python -m playwright install chromium
      - run: python testforge/run.py
"""

RUNNER="""import json
import os
import threading
from pathlib import Path
from functools import partial
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from playwright.sync_api import sync_playwright,expect

root=Path(__file__).parent
if not (root/'site/index.html').is_file():
    raise SystemExit('Place a static test build in testforge/site first.')
server=ThreadingHTTPServer(('127.0.0.1',4173),partial(SimpleHTTPRequestHandler,directory=str(root/'site')))
threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel=os.getenv('TESTFORGE_CHANNEL') or None)
        page=browser.new_page(viewport={'width':1060,'height':680})
        page.set_default_timeout(4000)
        page.goto('http://127.0.0.1:4173/')
        for i,s in enumerate(json.loads((root/'steps.json').read_text()),1):
            print(i,s['action'],s['selector'])
            el=page.locator(s['selector'])
            if s['fallback'] and not el.count():
                page.wait_for_timeout(900)
                alt=page.locator(s['fallback'])
                if not el.count() and alt.count()==1 and alt.is_visible():
                    el=alt
            if s['action']=='click': el.click()
            elif s['action']=='fill': el.fill(s['value'])
            else:
                expect(el).to_be_visible()
                if s['action']=='text':
                    expect(el).to_have_text(s['value'],use_inner_text=True)
                    if el.inner_text().strip()!=s['value']: raise AssertionError('Text differs')
        browser.close()
finally:
    server.shutdown()
    server.server_close()
"""

