import base64
from io import BytesIO
import numpy as np
from PIL import Image
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import make_pipeline
from sklearn.svm import LinearSVC

samples = {
    "Assertion mismatch": ["text expected actual mismatch", "text different amount", "text order placed total", "text incorrect value", "text missing heading"],
    "Timeout": ["Timeout exceeded", "Locator.click timeout exceeded", "Locator.wait_for Timeout 3500ms exceeded", "Locator.fill timeout exceeded"],
    "Ambiguous selector": ["strict mode violation", "locator resolved to 2 elements", "strict mode violation locator resolved to multiple elements"],
    "Selector syntax": ["unexpected token while parsing css selector", "unknown engine", "invalid selector", "error parsing selector"],
    "Interaction blocked": ["element is not editable", "element is disabled", "element is not an input", "element is not visible", "intercepts pointer events"],
}
classifier = make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), LinearSVC(random_state=42))
classifier.fit(*zip(*[(phrase, label) for label, phrases in samples.items() for phrase in phrases]))


def classify(steps):
    for step in steps:
        if step["status"] == "Failed":
            query = step["action"] + " " + step["actual"]
            return str(classifier.predict([query])[0]) if classifier[0].transform([query]).nnz else "Unclassified"
    return ""


def compare(before, after):
    def pixels(data):
        with Image.open(BytesIO(base64.b64decode(data))) as image:
            return np.asarray(image.convert("RGB"), dtype=np.int16)
    a, b = pixels(before), pixels(after)
    if a.shape != b.shape:
        return {"error": "Viewport sizes differ. Capture a new baseline."}
    mask = np.max(np.abs(a-b), axis=-1) > 30
    count = int(mask.sum())
    overlay = (b * .45).astype(np.uint8)
    overlay[mask] = [255, 60, 118]
    out = BytesIO()
    Image.fromarray(overlay).save(out, format="PNG")
    return dict(count=count, total=int(mask.size), percent=round(100*count/mask.size, 4),
                overlay=base64.b64encode(out.getvalue()).decode())

