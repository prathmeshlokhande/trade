"""M6: Offline Machine Learning Research Baselines (strictly chronological, no leakage).

Never auto-deploys trained models into live trading and never presents uncalibrated
scores as guaranteed trading accuracy.
"""

from typing import Any
import numpy as np
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss
from sklearn.preprocessing import StandardScaler


def run_chronological_ml_benchmarks(
    features: np.ndarray,
    labels: np.ndarray,
    train_ratio: float = 0.6,
    val_ratio: float = 0.2,
) -> dict[str, Any]:
    """Train Logistic Regression, Random Forest, and Gradient Boosting chronologically.

    Compares each model against a simple majority-class rule-based baseline on the
    unseen chronological test split, including Brier calibration error.
    """
    n = len(features)
    if n < 30 or len(labels) != n or len(set(labels.tolist())) < 2:
        return {"status": "INSUFFICIENT_DATA", "models": {}, "auto_deploy": False}

    t_end = int(n * train_ratio)
    v_end = int(n * (train_ratio + val_ratio))

    X_train, y_train = features[:t_end], labels[:t_end]
    X_val, y_val = features[t_end:v_end], labels[t_end:v_end]
    X_test, y_test = features[v_end:], labels[v_end:]

    scaler = StandardScaler()
    X_train_s = scaler.fit_transform(X_train)
    X_val_s = scaler.transform(X_val)
    X_test_s = scaler.transform(X_test)

    majority_class = int(round(float(np.mean(y_train))))
    baseline_preds = np.full(len(y_test), majority_class)
    baseline_acc = round(float(accuracy_score(y_test, baseline_preds)), 4)

    models = {
        "logistic_regression": (LogisticRegression(solver="liblinear", max_iter=300, random_state=42), True),
        "random_forest": (RandomForestClassifier(n_estimators=50, max_depth=4, random_state=42), False),
        "gradient_boosting": (GradientBoostingClassifier(n_estimators=40, max_depth=2, random_state=42), False),
    }

    report: dict[str, Any] = {}
    for name, (clf, scaled) in models.items():
        Xtr = X_train_s if scaled else X_train
        Xv = X_val_s if scaled else X_val
        Xte = X_test_s if scaled else X_test
        clf.fit(Xtr, y_train)
        val_acc = float(accuracy_score(y_val, clf.predict(Xv)))
        test_preds = clf.predict(Xte)
        test_acc = float(accuracy_score(y_test, test_preds))
        probs = clf.predict_proba(Xte)[:, 1]
        brier = float(brier_score_loss(y_test, probs))
        report[name] = {
            "val_accuracy": round(val_acc, 4),
            "test_accuracy": round(test_acc, 4),
            "brier_calibration_error": round(brier, 4),
            "beats_baseline": test_acc > baseline_acc,
            "score_note": "Uncalibrated research metric — NOT guaranteed trading accuracy.",
        }

    return {
        "status": "COMPLETED_OFFLINE",
        "auto_deploy": False,
        "splits": {"train": len(X_train), "val": len(X_val), "test": len(X_test)},
        "baseline_majority_test_accuracy": baseline_acc,
        "models": report,
    }
