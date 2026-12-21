"""Reproducible, grouped KC1 evaluation. Run python benchmark.py to refresh."""
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.io import arff
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix, precision_score, recall_score, f1_score, roc_auc_score, average_precision_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler, FunctionTransformer
from sklearn.linear_model import LogisticRegression
from xgboost import XGBClassifier

ROOT = Path(__file__).parent
DATA = ROOT / "kc1.arff"


def evaluate():
    if hashlib.md5(DATA.read_bytes()).hexdigest() != "bcc004464934075ecaf54d84e45c427a":
        raise ValueError("Unexpected KC1 file. Restore OpenML dataset 1067 version 1.")
    records, meta = arff.loadarff(str(DATA))
    names = meta.names()[:-1]
    x = np.column_stack([records[k] for k in names])
    y = (records["defects"] == b"true").astype(int)
    assert x.shape == (2109, 21) and np.isfinite(x).all()
    groups = np.unique(x, axis=0, return_inverse=True)[1].ravel()
    splitter = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)
    report = dict(dataset="OpenML KC1 · 1067", rows=len(y), positive=int(y.sum()),
                  groups=len(set(groups)), folds=5, seed=42, models=[])
    for name in ("Random Forest", "XGBoost", "Logistic regression"):
        scores = np.zeros(len(y))
        seen = np.zeros(len(y))
        for train, test in splitter.split(x, y, groups):
            assert not set(groups[train]).intersection(groups[test])
            if name == "Random Forest":
                clf = RandomForestClassifier(n_estimators=150, min_samples_leaf=3,
                    class_weight="balanced", random_state=42, n_jobs=2)
            elif name == "Logistic regression":
                clf = make_pipeline(FunctionTransformer(np.log1p), StandardScaler(),
                    LogisticRegression(C=.1, class_weight="balanced", random_state=42))
            else:
                ratio = (y[train] == 0).sum() / y[train].sum()
                clf = XGBClassifier(n_estimators=100, max_depth=3, learning_rate=.07,
                    scale_pos_weight=float(ratio), random_state=42, n_jobs=2)
            clf.fit(x[train], y[train])
            scores[test] = clf.predict_proba(x[test])[:, 1]
            seen[test] += 1
        assert (seen == 1).all()
        pred = scores >= .5
        report["models"].append(dict(name=name, matrix=confusion_matrix(y, pred).tolist(),
            precision=float(precision_score(y, pred)), recall=float(recall_score(y, pred)),
            f1=float(f1_score(y, pred)), auc=float(roc_auc_score(y, scores)),
            ap=float(average_precision_score(y, scores))))
    return report


if __name__ == "__main__":
    result = json.dumps(evaluate(), indent=2)
    print(result)
    (ROOT / "metrics.json").write_text(result, encoding="utf8")

