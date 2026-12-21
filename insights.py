"""Run-level signals calculated only from earlier executions."""
import json
from collections import Counter
from xgboost import XGBClassifier


def explain(steps):
    for i, step in enumerate(steps):
        if step["status"] != "Failed":
            continue
        actual = step["actual"]
        prefix = f"Step {i+1} · "
        if "strict mode violation" in actual:
            return prefix + "Ambiguous selector. Narrow the selector to one element."
        if "Timeout" in actual:
            return prefix + "Timed out. Check the selector, visibility and page readiness."
        if step["action"] == "text":
            if step["selector"] == "#notice" and any(s["selector"] == "#discount" for s in steps[:i]):
                return prefix + "Checkout total mismatch. Compare the discounted cart amount to the final charge."
            return prefix + "Text mismatch. Check the expected value, formatting and asynchronous updates."
        return prefix + "Browser action failed. Inspect the screenshot and the selected control."
    return ""


def insights(db, project):
    rows = [dict(r) for r in db.execute("""SELECT title,build,status,duration,steps,created FROM runs
        WHERE project=? ORDER BY id DESC LIMIT 300""", (project,))][::-1]
    causes = Counter()
    recovered = 0
    for r in rows:
        steps = json.loads(r["steps"])
        recovered += sum(bool(s.get("recovered")) for s in steps)
        if r["status"] == "Failed":
            causes.update(s["selector"] for s in steps if s["status"] == "Failed")
    return {"top": causes.most_common(3), "recovered": recovered, "count": len(rows),
            "durations": [r["duration"] for r in rows[-20:]],
            "trend": [r["status"] for r in rows[-20:]]}


def risk(db, project, build, steps):
    rows = db.execute("""SELECT build,steps,status FROM runs WHERE project=?
        ORDER BY id DESC LIMIT 300""", (project,)).fetchall()[::-1]
    y = [int(r["status"] == "Failed") for r in rows]
    if len(y) < 20 or min(y.count(0), y.count(1)) < 5:
        return {"message": f"XGBoost needs 20 runs with at least 5 of each outcome. {len(y)} runs, {sum(y)} failed."}
    history = {}

    def vector(version, actions):
        key = (version, tuple((a["action"], a["selector"], a["value"]) for a in actions))
        prior = history.setdefault(key, [])
        features = [len(actions), sum(a["action"] == "click" for a in actions),
                    sum(a["action"] == "fill" for a in actions),
                    sum(a["action"] == "text" for a in actions),
                    int(any(a["selector"] == "#discount" for a in actions)),
                    int(any(a["selector"] == "#pay" for a in actions)),
                    int(version == "fixed"), len(prior), (sum(prior)+1)/(len(prior)+2)]
        return features, prior

    x = []
    for row, label in zip(rows, y):
        values, prior = vector(row["build"], json.loads(row["steps"]))
        x.append(values)
        prior.append(label)
    model = XGBClassifier(n_estimators=30, max_depth=3, n_jobs=1, random_state=42)
    model.fit(x, y)
    values, prior = vector(build, [s.model_dump() for s in steps])
    score = float(model.predict_proba([values])[0, 1])
    return {"message": f"Experimental XGBoost failure score {score:.0%} · {len(y)} training runs · {len(prior)} matching runs. Uncalibrated."}

