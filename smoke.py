"""Run with the project interpreter. All data is temporary."""
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import uvicorn
from playwright.sync_api import sync_playwright, expect


class Example(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"""<h1>Sample</h1><input id="q"><button onclick="document.querySelector('h1').textContent=document.querySelector('input').value">Go</button>""")


with tempfile.TemporaryDirectory() as temp:
    os.environ["FORGE_DATA"] = temp
    from main import app, plan
    for query, last in [("Apply an invalid coupon", "₹250"), ("Remove all items from the cart", "0 in cart"),
                        ("Add 3 notebooks and verify the cart total", "₹750"),
                        ("Try checkout with an empty cart", "Your cart is empty")]:
        assert plan(query)["steps"][-1].value == last, query
    example = ThreadingHTTPServer(("127.0.0.1", 0), Example)
    threading.Thread(target=example.serve_forever, daemon=True).start()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(.1)
    port = server.servers[0].sockets[0].getsockname()[1]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page()
        page.on("pageerror", lambda e: print("UI error", e))
        page.goto(f"http://127.0.0.1:{port}")
        el = lambda name: page.locator("#" + name)
        def credentials(name):
            el("user").fill(name)
            el("pass").fill("temporary demo only")

        assert page.request.get(f"http://127.0.0.1:{port}/projects").status == 401
        credentials("tester")
        el("register").click()
        expect(el("projects")).to_be_visible(timeout=10000)
        el("labTab").click()
        expect(el("cards")).to_contain_text("Random Forest")
        expect(el("cards")).to_contain_text("XGBoost")
        expect(el("cards").locator("td")).to_have_count(12)
        with page.expect_download() as metrics:
            el("metrics").click()
        assert metrics.value.suggested_filename == "kc1-evaluation.json"
        el("studioTab").click()
        el("run").click()
        expect(el("stop13")).to_be_visible()
        el("stop13").click()
        expect(el("hint")).to_contain_text("No result saved",timeout=20000)
        expect(el("stream")).to_contain_text("Cancelled")
        expect(page.locator("#history button")).to_have_count(0)
        expect(el("run")).to_be_enabled()
        for version, expected in [("bug", "Failed"), ("fixed", "Passed")]:
            el("build").select_option(version)
            el("run").click()
            expect(el("title")).to_contain_text(expected, timeout=30000)
            expect(el("shot")).to_be_visible()
            if version == "bug":
                expect(el("diag")).to_contain_text("Checkout total")
                expect(el("causeText")).to_contain_text("First failure")
                if os.getenv("TEST_QWEN"):
                    el("hypothesis").click()
                    expect(el("causeText")).to_contain_text("Qwen hypothesis",timeout=60000)
                el("bug").click()
                assert "Order placed" in el("bodyText").input_value()
                el("repo").fill("example/demo")
                expect(el("link")).to_have_attribute("href", "https://github.com/example/demo/issues/new")
                with page.expect_download() as issue:
                    el("markdown").click()
                assert issue.value.suggested_filename.endswith(".md")
                el("closeIssue").click()
            else:
                expect(el("bug")).to_be_hidden()
        expect(el("screen")).to_be_visible()
        expect(el("trace")).to_contain_text("Page loaded")
        el("previous").click()
        expect(el("frameTitle")).to_contain_text("click")
        with page.expect_download() as bundle:
            el("exportCI").click()
        import zipfile
        with zipfile.ZipFile(bundle.value.path()) as z:
            assert ".github/workflows/testforge-browser.yml" in z.namelist()
            if os.getenv("BUNDLE_TEST"):
                z.extractall(os.environ["BUNDLE_TEST"])
        page.once("dialog",lambda d:d.accept("Demo check"))
        with page.expect_download() as shared:
            el("teamExport").click()
        import json
        with open(shared.value.path(),encoding="utf-8") as f:
            summary=json.load(f)
        assert set(summary)=={"title","status","duration","browser","viewport","steps"}
        assert summary["title"]=="Demo check" and summary["status"]=="Passed" and isinstance(summary["steps"],int)
        el("open12").click()
        expect(el("summary12")).to_contain_text("1 recovered")
        expect(page.locator("#diff12 img")).to_have_count(2)
        el("swap12").click()
        expect(el("summary12")).to_contain_text("1 regressed")
        el("changes12").click()
        expect(page.locator("#diff12 .same12:visible")).to_have_count(0)
        el("left12").select_option(el("right12").input_value())
        expect(el("summary12")).to_contain_text("two different runs")
        el("close12").click()
        expect(el("title")).to_contain_text("Passed")
        el("pin").click()
        expect(el("difference")).to_contain_text("reference.")
        page.reload()
        page.locator("#history button").last.click()
        expect(el("title")).to_contain_text("Failed")
        expect(el("overlay")).to_be_visible()
        expect(el("difference")).to_contain_text("pixels changed")
        expect(el("diag")).to_contain_text("Assertion mismatch")
        with page.expect_download() as download:
            el("save").click()
        assert download.value.suggested_filename.endswith(".json")
        for title, version in [("Known bug","bug"), ("Fixed","fixed")]:
            el("build").select_option(version)
            el("suiteName").fill(title)
            el("keep").click()
            expect(el("library")).to_contain_text(title)
        boxes = el("library").locator("input")
        boxes.first.check()
        boxes.last.check()
        el("batch").click()
        expect(el("jobTitle")).to_contain_text("2 running", timeout=12000)
        expect(page.locator("#history button")).to_have_count(4, timeout=35000)
        expect(el("stream")).to_contain_text("click #add")
        expect(el("history")).to_contain_text("Visual change")
        expect(el("history")).to_contain_text("Visual match")
        el("library").locator("select").last.select_option("1")
        expect(el("library")).to_contain_text("next")
        import sqlite3
        import pathlib
        testdb = next(p for p in pathlib.Path(temp).glob("*.sqlite") if p.name != "accounts.sqlite")
        with sqlite3.connect(testdb) as db:
            db.execute("UPDATE library SET due=1 WHERE minutes=1")
        db.close()
        expect(page.locator("#history button")).to_have_count(5, timeout=30000)
        el("library").locator("select").last.select_option("0")
        expect(el("library").locator("small").last).to_have_text("Manual")
        el("recommended").click()
        expect(el("order")).to_contain_text("Known bug")
        page.locator("[data-ask]").first.click()
        expect(el("answer")).to_contain_text("passed")
        expect(el("health")).to_contain_text("5 passed")
        el("overviewTab").click()
        expect(el("portfolio")).to_contain_text("Review failure")
        el("backup").click()
        expect(el("copies")).to_contain_text("Restore")
        page.screenshot(path=os.environ.get("OVERVIEW_IMAGE",os.path.join(temp,"overview.png")))
        el("studioTab").click()
        if os.getenv("TEST_QWEN"):
            el("coach").click()
            expect(el("answer")).to_contain_text("Qwen suggestion",timeout=70000)
        el("repoTab").click()
        el("sampleRepo").click()
        expect(el("scanStatus")).to_contain_text("9 generated tests")
        with page.expect_download() as generated:
            el("exportTests").click()
        assert "target(500), 0" in generated.value.path().read_text()
        if os.getenv("TEST_COVERAGE"):
            el("cov").set_input_files(os.environ["TEST_COVERAGE"])
            expect(el("covInfo")).to_contain_text("Lines · 100.0%")
        el("apiTab").click()
        expect(el("origin10")).to_contain_text("demo")
        el("send10").click()
        expect(el("summary10")).to_contain_text("3/3 checks passed")
        el("method10").select_option("POST")
        el("send10").click()
        expect(el("output10")).to_contain_text("450")
        el("bell10").click()
        expect(el("alerts10")).to_contain_text("POST /quote")
        el("dismiss10").click()
        if os.getenv("UI10"):
            page.screenshot(path=os.environ["UI10"])
        el("name10").fill("Quote")
        el("save10").click()
        expect(el("templates").locator("option")).to_have_count(2)
        el("agentTab").click()
        expect(el("tips10")).to_contain_text("Recheck")
        el("memory10").fill("Discount 10 percent")
        el("remember10").click()
        expect(el("saved10")).to_have_text("Saved")
        el("apiTab").click()
        expect(el("templates").locator("option")).to_have_count(2)
        el("agentTab").click()
        expect(el("memory10")).to_have_value("Discount 10 percent")
        el("reviewTab").click()
        if os.getenv("TEST_QWEN"):
            el("aiAdvice").check()
        el("analyze").click()
        expect(el("findings")).to_contain_text("zero divisor",timeout=60000)
        if os.getenv("TEST_QWEN"):
            expect(el("advice")).to_contain_text("Qwen suggestions")
        el("studioTab").click()
        if os.getenv("TEST_CHANNELS"):
            for channel in ("chrome","firefox"):
                el("browser").select_option(channel)
                el("build").select_option("fixed")
                el("run").click()
                expect(el("meta")).to_contain_text(channel, timeout=45000)
                expect(el("title")).to_contain_text("Passed")
                expect(el("difference")).to_contain_text("Choose a passing run")
                print("PASS",channel)
        el("statusFilter").select_option("Failed")
        expect(page.locator("#history button:visible")).to_have_count(2)
        el("statusFilter").select_option("")
        if os.getenv("TEST_CHANNELS"):
            el("compareBrowsers").click()
            expect(page.locator("#matrixRows button")).to_have_count(3,timeout=60000)
            expect(el("hint")).to_contain_text("3 of 3 browsers passed")
        with page.expect_download(timeout=20000) as pdf:
            el("pdf").click()
        assert pdf.value.path().read_bytes().startswith(b"%PDF")
        if os.getenv("TEST_REPORT"):
            pdf.value.save_as(os.environ["TEST_REPORT"])
        el("datasets11").click()
        el("save11").click()
        expect(el("variant11")).to_contain_text("Saved to test suites")
        el("exit11").click()
        expect(el("library").locator("input")).to_have_count(5)
        el("new").click()
        el("name").fill("Example")
        el("address").fill(f"http://127.0.0.1:{example.server_port}/")
        page.get_by_text("Create project").click()
        expect(el("dialog")).not_to_be_visible()
        el("apiTab").click()
        expect(el("origin10")).to_contain_text("127.0.0.1")
        el("contains10").fill("Sample")
        el("send10").click()
        expect(el("summary10")).to_contain_text("3/3 checks passed")
        el("contains10").fill("absent-test-string")
        el("send10").click()
        expect(el("summary10")).to_contain_text("text missing")
        el("agentTab").click()
        expect(el("memory10")).to_have_value("")
        el("build10").click()
        expect(el("use10")).to_be_visible(timeout=90000)
        print(el("proposal10").inner_text()[:140])
        if os.getenv("TEST_QWEN"):
            expect(el("proposal10")).to_contain_text("Qwen draft using detected controls")
        else:
            expect(el("proposal10")).to_contain_text("visibility checks")
        el("use10").click()
        expect(el("flow10")).to_be_visible()
        el("close10").click()
        el("steps").fill("visible | h1")
        el("studioTab").click()
        el("editor10").click()
        el("add10").click()
        page.locator("#rows10 .edit10").last.locator("input").first.fill("#q")
        page.locator("#rows10 .edit10").last.get_by_title("Move up").click()
        el("apply10").click()
        expect(el("steps")).to_have_value(__import__('re').compile("visible .*#q.*\\nh1|visible .*#q.*\\nvisible .*h1"))
        expect(el("nodes11").locator("button")).to_have_count(2)
        page.once("dialog",lambda d:d.accept())
        el("start11").click()
        expect(el("recTargets").locator("button")).to_have_count(3,timeout=20000)
        el("recordMode").select_option("fill")
        el("recValue").fill("Sample value")
        el("recTargets").locator("button").nth(1).click()
        expect(el("recList")).to_contain_text("Sample value")
        el("recordMode").select_option("click")
        el("recTargets").locator("button").nth(2).click()
        expect(el("recList")).to_contain_text("click")
        el("recordMode").select_option("text")
        el("recTargets").locator("button").first.click()
        expect(el("recList")).to_contain_text("text")
        el("recLoad").click()
        expect(el("nodes11").locator("button")).to_have_count(3)
        el("apply10").click()
        el("viewport").select_option("phone")
        el("run").click()
        expect(el("title")).to_contain_text("Passed",timeout=25000)
        expect(el("viewLabel")).to_have_text("phone")
        expect(el("events11")).to_contain_text("HTTP")
        el("viewport").select_option("desktop")
        el("inspect9").click()
        expect(el("picker")).to_be_visible(timeout=18000)
        el("element").select_option(index=0)
        el("action").select_option("visible")
        el("append").click()
        el("apply").click()
        expect(el("steps")).to_have_value(__import__('re').compile('visible .*h1'))
        if os.getenv("TEST_QWEN"):
            el("req").fill("Verify h1 is visible")
            expect(el("req")).to_have_value("Verify h1 is visible")
            el("generate").click()
            expect(el("hint")).to_contain_text("Local Qwen", timeout=90000)
            print("Model generated", el("steps").input_value())
            el("run").click()
            expect(el("title")).to_contain_text("Passed", timeout=30000)
        el("steps").fill("fill | #old | TestForge | #q\nclick | button\ntext | h1 | TestForge")
        el("run").click()
        expect(el("title")).to_contain_text("Passed", timeout=30000)
        expect(el("results")).to_contain_text("TestForge", timeout=30000)
        expect(el("results")).to_contain_text("recovered via #q")
        expect(el("causes")).to_contain_text("1 fallback")
        el("logout").click()
        credentials("second")
        el("register").click()
        expect(el("history")).to_contain_text("first run")
        assert el("projects").locator("option").count() == 1
        assert page.evaluate("async()=> (await fetch('/result/1',{headers:{Authorization:'Bearer '+sessionStorage.token}})).status") == 404
        el("logout").click()
        credentials("tester")
        el("login").click()
        expect(page.locator("#history button")).to_have_count(10 if os.getenv("TEST_CHANNELS") else 5)
        el("overviewTab").click()
        expect(el("portfolio")).to_contain_text("Example")
        page.once("dialog",lambda d:d.accept("RESTORE"))
        with page.expect_navigation():
            page.locator("[data-revert]").first.click()
        el("overviewTab").click()
        expect(page.locator(".projectRow")).to_have_count(1)
        expect(page.locator("[data-revert]")).to_have_count(2)
        browser.close()
    example.shutdown()
    example.server_close()
    server.should_exit = True
    thread.join(5)
    import sqlite3
    from insights import risk
    from unittest.mock import patch
    from main import draft, Draft
    import json
    with patch("main.httpx.Client") as mock:
        reply = mock.return_value.__enter__.return_value.post.return_value
        reply.json.return_value = {"response": json.dumps({"steps": [{"selector":"h1","action":"visible"}]})}
        assert draft(Draft(prompt="Show heading", model="local"))["steps"][0].selector == "h1"
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE runs(id INTEGER PRIMARY KEY, project INTEGER, build TEXT, steps TEXT, status TEXT)")
    steps = plan("Add 2 notebooks, apply SAVE10 and checkout")["steps"]
    assert "needs" in risk(conn, 1, "bug", steps)["message"]
    for i in range(24):
        conn.execute("INSERT INTO runs VALUES(NULL, 1, ?, ?, ?)",
                     ("bug" if i%2 else "fixed", json.dumps([s.model_dump() for s in steps]),
                      "Failed" if i%2 else "Passed"))
    print(risk(conn, 1, "bug", steps))
    assert "score" in risk(conn, 1, "fixed", steps)["message"]
    conn.close()
    print("PASS: assistant, source review, prioritization, PDF, parallel batch, scheduling, visual diff, classifier, lab, reports, plans, both builds, history, download and custom app")

