import hashlib,os,secrets,subprocess,time,socket,sys
from pathlib import Path
import httpx
from playwright.sync_api import sync_playwright,expect

with socket.socket() as sock:
    sock.bind(('127.0.0.1',0))
    port=sock.getsockname()[1]
base=f'http://127.0.0.1:{port}'
key=secrets.token_hex(32)
env=dict(os.environ,PORT=str(port),TF_LOCAL='1',OWNER_HASH=hashlib.sha256(key.encode()).hexdigest())
proc=subprocess.Popen([sys.argv[1],'cloud/index.tsx'],env=env)
try:
    for _ in range(80):
        if proc.poll() is not None: raise RuntimeError('startup')
        try:
            if httpx.get(base+'/health').is_success: break
        except httpx.HTTPError: time.sleep(.15)
    def client():
        return httpx.Client(base_url=base,headers={'Origin':base})
    owner,viewer,editor=client(),client(),client()
    assert owner.post('/team',json={}).status_code==401
    assert owner.post('/login',json={'key':key},headers={'Origin':'https://example.org'}).status_code==403
    assert owner.post('/login',json={'key':key}).status_code==200
    assert owner.post('/checkout',json={}).status_code==403
    for role,c in [('viewer',viewer),('editor',editor)]:
        k=owner.post('/invite',json={'name':role,'role':role}).json()['key']
        assert c.post('/login',json={'key':k}).is_success
        assert c.post('/invite',json={}).status_code==403
    data=dict(title='Sample',browser='msedge',status='Passed',duration=100,steps=2,viewport='phone')
    assert viewer.post('/share',json=data).status_code==403
    assert editor.post('/share',json=data).is_success
    assert viewer.post('/team',json={}).json()['count']==1
    assert owner.post('/revoke',json={'id':2}).is_success
    assert viewer.post('/team',json={}).status_code==401
    for i in range(99): assert editor.post('/share',json=data).is_success
    assert editor.post('/share',json=data).status_code==409
    with sync_playwright() as pw:
        b=pw.chromium.launch(channel='msedge')
        page=b.new_page(viewport=dict(width=390,height=844))
        page.goto(base)
        import json
        expect(page.locator('#verdict')).to_have_text('3 failed checks')
        page.locator('.jump').first.click()
        assert page.evaluate("document.querySelector('#source').selectionStart>0")
        page.click('#repair')
        expect(page.locator('#percent')).to_have_text('100%')
        for sample in ('shop','blog'):
            page.select_option('#preset',sample)
            page.click('#repair')
            expect(page.locator('#percent')).to_have_text('100%')
        fetched=[]
        page.on('request',lambda req:fetched.append(req.url))
        page.set_input_files('#uploadHTML',dict(name='sample.html',mimeType='text/html',buffer=b'<h1>Shop</h1><img src="/unused.jpg"><script>window.bad=1</script><button>Buy</button>'))
        expect(page.locator('#filename')).to_have_text('sample.html')
        expect(page.locator('#findings')).to_contain_text('Image alternatives')
        page.click('#rules summary')
        page.fill('#custom','Button says Buy\nPage contains Checkout')
        page.click('#scan')
        expect(page.locator('#verdict')).to_have_text('2 failed checks')
        assert not page.evaluate('window.bad') and not any('unused.jpg' in url for url in fetched)
        with page.expect_download() as d:
            page.click('#exportReport')
        assert json.loads(d.value.path().read_text())['failed']==2
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.fill('#source','<h1>Checkout</h1><button>Buy</button>')
        page.click('#scan')
        expect(page.locator('#percent')).to_have_text('100%')
        page.click('#personalLink')
        page.click('#reset')
        page.click('#checkoutLink')
        expect(page.locator('#public')).to_be_visible()
        expect(page.locator('#login')).to_be_hidden()
        page.click('#runDemo')
        expect(page.locator('#outcome')).to_have_text('2 of 3 checks passed')
        page.click('#rerun')
        expect(page.locator('#outcome')).to_have_text('3 of 3 checks passed')
        page.click("#personalLink")
        page.set_input_files('#localFiles',dict(name='summary.json',mimeType='application/json',buffer=json.dumps(data).encode()))
        expect(page.locator('#localStats')).to_contain_text('3 shown')
        page.select_option('#show','Failed')
        expect(page.locator('#mine .item')).to_have_count(1)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.click('#reset')
        page.click('#teamLink')
        page.fill('#key',key)
        page.click('#enter button')
        expect(page.locator('#stats')).to_contain_text('100 / 100')
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.click('#logout')
        expect(page.locator('#public')).to_be_visible()
        b.close()
    print('PASS cloud permissions, quota, revocation, origin, payment lock, mobile and logout')
finally:
    proc.terminate()
    proc.wait(timeout=10)

