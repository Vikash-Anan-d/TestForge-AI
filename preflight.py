"""Check Windows deployment without opening a server or reading user accounts."""
from pathlib import Path
import json
import sys
from playwright.sync_api import sync_playwright, Error
from quality import launch, Review, review

root = Path(__file__).resolve().parent
assert json.loads((root/"metrics.json").read_text())["rows"] == 2109
assert review(Review(source="def price(a,b): return a/b"))["functions"][0]["tips"]
assert (root/"index.html").is_file()
with sync_playwright() as pw:
    for name in ("msedge","chrome","firefox"):
        try:
            browser=launch(pw,name)
            page=browser.new_page()
            page.set_content("<h1>TestForge</h1>")
            assert page.locator("h1").inner_text() == "TestForge"
            if name=="msedge":
                assert page.pdf().startswith(b"%PDF")
            browser.close()
            print(name,"OK")
        except Error:
            if name=="msedge":
                sys.exit("Install Microsoft Edge for default tests and PDF export.")
            print(name,"optional browser unavailable")
print("Qwen model present" if (root/"qwen.gguf").exists() else "Optional local AI requires SetupAI.cmd.")

