"""MedInsight Analytics - Module 4: no-show prediction.

Uses the Module 3 chronological split files (read-only):
    data/processed/module3/noshow_train.csv       -> fitting (models AND preprocessing)
    data/processed/module3/noshow_validation.csv  -> model selection and threshold tuning
    data/processed/module3/noshow_test.csv        -> loaded and used ONCE, after selection is frozen

Target: no_show (1 = No Show, 0 = Completed). Prediction time: booking date.
Features: the Module 3 "recommended" booking-time features only (see FEATURES below).

Writes:
    models/noshow/   noshow_model.joblib (full pipeline), preprocessor.joblib, model_metadata.json
    reports/noshow/  comparison, thresholds, reports, confusion matrices, importance, subgroups, test metrics

Run from the project root:
    venv/bin/python src/noshow_model.py
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.base import clone
from sklearn.calibration import calibration_curve
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.inspection import partial_dependence, permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, brier_score_loss, classification_report, confusion_matrix,
                             f1_score, log_loss, precision_recall_curve, precision_score, recall_score,
                             roc_auc_score)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

SRC_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
import module3_pipeline as m3  # noqa: E402  (single source of truth for features & leakage lists)

DATA_DIR = PROJECT_ROOT / "data" / "processed" / "module3"
MODEL_DIR = PROJECT_ROOT / "models" / "noshow"
REPORT_DIR = PROJECT_ROOT / "reports" / "noshow"
SEED = 42
TARGET = m3.NOSHOW_TARGET

NUMERIC = list(m3.NOSHOW_NUMERIC_FEATURES)
CATEGORICAL = list(m3.NOSHOW_CATEGORICAL_FEATURES)
BINARY = list(m3.NOSHOW_BINARY_FEATURES)
FEATURES = NUMERIC + CATEGORICAL + BINARY
EXCLUDED_FEATURES = {
    **{c: "post-appointment / outcome information (leakage)" for c in m3.LEAKAGE_COLUMNS},
    "appointment_month": "test months are unseen in training under a chronological split (documented caution in Module 3)",
    "observable_history_days": "proxy for calendar time; encodes the split rather than patient behaviour",
    "appointment_id": "identifier", "patient_id": "identifier (would let a model memorise patients)",
    "appointment_date": "time key used for splitting", "booked_date": "time key (prediction date)",
    "split": "partition label",
}

try:  # XGBoost is optional: it needs the system OpenMP runtime on macOS (brew install libomp)
    from xgboost import XGBClassifier  # type: ignore
    XGBOOST_AVAILABLE, XGBOOST_ERROR = True, ""
except Exception as exc:  # ImportError or XGBoostError (library cannot load)
    XGBClassifier, XGBOOST_AVAILABLE = None, False
    XGBOOST_ERROR = f"{type(exc).__name__}: {str(exc).strip().splitlines()[0][:160]}"


# ============================================================================ data
def load_split(name: str, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """Load one Module 3 split file. name in {'train', 'validation', 'test'}."""
    df = pd.read_csv(data_dir / f"noshow_{name}.csv", parse_dates=["appointment_date", "booked_date"])
    expected = m3.NOSHOW_KEY_COLUMNS + m3.NOSHOW_RECOMMENDED_FEATURES + m3.NOSHOW_CAUTION_FEATURES + [TARGET, "split"]
    if list(df.columns) != expected:
        raise ValueError(f"{name}: unexpected schema. Missing {set(expected) - set(df.columns)}, "
                         f"extra {set(df.columns) - set(expected)}")
    if not df["split"].eq(name).all():
        raise ValueError(f"{name}: split column does not match the file")
    return df


def describe_split(df: pd.DataFrame) -> dict:
    return {"rows": len(df), "start": str(df["appointment_date"].min().date()),
            "end": str(df["appointment_date"].max().date()), "no_shows": int(df[TARGET].sum()),
            "no_show_rate_pct": round(df[TARGET].mean() * 100, 2),
            "first_time_share_pct": round(df["is_first_time_patient"].mean() * 100, 2)}


def leakage_feature_checks(features=FEATURES) -> list[dict]:
    checks = []
    add = lambda name, ok, detail="": checks.append({"check": name, "passed": bool(ok), "detail": str(detail)})
    add("no Module 3 leakage column used as a feature", not (set(features) & set(m3.LEAKAGE_COLUMNS)),
        sorted(set(features) & set(m3.LEAKAGE_COLUMNS)))
    add("caution features (appointment_month, observable_history_days) not used",
        not (set(features) & set(m3.NOSHOW_CAUTION_FEATURES)))
    add("identifiers and dates not used as features",
        not (set(features) & {"appointment_id", "patient_id", "appointment_date", "booked_date", "split", TARGET}))
    keywords = ["status", "wait", "consult", "arrival", "pay", "billed", "collect", "satisf", "feedback", "sms"]
    add("no feature name suggests post-appointment information",
        not [f for f in features if any(k in f for k in keywords)])
    add("features are exactly the Module 3 recommended set", set(features) == set(m3.NOSHOW_RECOMMENDED_FEATURES))
    return checks


# ============================================================================ models
def make_preprocessor(numeric=NUMERIC, categorical=CATEGORICAL, binary=BINARY) -> ColumnTransformer:
    """Unfitted preprocessing (median impute + scale numeric, one-hot categorical, pass binary).
    Reuses the Module 3 definition so the documented preprocessing is the one actually used."""
    return m3.build_preprocessor(numeric, categorical, binary)


def candidate_specs() -> list[dict]:
    """Every model configuration compared on the validation set.
    imbalance: 'none' | 'class_weight' (cost-sensitive learning) | 'undersample' (1:1 majority undersampling
    of the TRAINING data only). SMOTE is deliberately not used: synthetic minority rows interpolated across
    one-hot encoded categories create impossible patients, and class weighting achieves the same re-balancing
    without inventing data."""
    specs = [
        {"name": "baseline_prior", "family": "Baseline (no-skill)", "imbalance": "none",
         "estimator": DummyClassifier(strategy="prior"), "features": FEATURES},
        {"name": "baseline_lead_time_only", "family": "Baseline (lead time only)", "imbalance": "none",
         "estimator": LogisticRegression(max_iter=1000), "features": ["lead_time_days"]},
    ]
    for C in [0.1, 1.0]:
        for imb, cw in [("none", None), ("class_weight", "balanced")]:
            specs.append({"name": f"logreg_C{C}_{imb}", "family": "Logistic Regression", "imbalance": imb,
                          "estimator": LogisticRegression(C=C, class_weight=cw, max_iter=2000), "features": FEATURES})
    specs.append({"name": "logreg_C1.0_undersample", "family": "Logistic Regression", "imbalance": "undersample",
                  "estimator": LogisticRegression(C=1.0, max_iter=2000), "features": FEATURES})
    for depth in [4, 6]:
        for imb, cw in [("none", None), ("class_weight", "balanced")]:
            specs.append({"name": f"tree_depth{depth}_{imb}", "family": "Decision Tree", "imbalance": imb,
                          "estimator": DecisionTreeClassifier(max_depth=depth, min_samples_leaf=200, class_weight=cw,
                                                              random_state=SEED), "features": FEATURES})
    specs.append({"name": "tree_depth6_undersample", "family": "Decision Tree", "imbalance": "undersample",
                  "estimator": DecisionTreeClassifier(max_depth=6, min_samples_leaf=50, random_state=SEED),
                  "features": FEATURES})
    for imb, cw in [("none", None), ("class_weight", "balanced_subsample"), ("undersample", None)]:
        specs.append({"name": f"random_forest_{imb}", "family": "Random Forest", "imbalance": imb,
                      "estimator": RandomForestClassifier(n_estimators=300, min_samples_leaf=25, max_features="sqrt",
                                                          class_weight=cw, n_jobs=-1, random_state=SEED),
                      "features": FEATURES})
    if XGBOOST_AVAILABLE:
        for imb in ["none", "class_weight", "undersample"]:
            specs.append({"name": f"xgboost_{imb}", "family": "XGBoost", "imbalance": imb,
                          "estimator": XGBClassifier(n_estimators=300, learning_rate=0.05, max_depth=3,
                                                     subsample=0.8, colsample_bytree=0.8, random_state=SEED,
                                                     eval_metric="logloss", n_jobs=1),
                          "features": FEATURES})
    else:
        for lr in [0.05]:
            for imb, cw in [("none", None), ("class_weight", "balanced"), ("undersample", None)]:
                specs.append({"name": f"hist_gradient_boosting_{imb}", "family": "Gradient Boosting (HistGB)",
                              "imbalance": imb,
                              "estimator": HistGradientBoostingClassifier(learning_rate=lr, max_iter=300,
                                                                          max_leaf_nodes=15, min_samples_leaf=100,
                                                                          l2_regularization=1.0, class_weight=cw,
                                                                          early_stopping=False, random_state=SEED),
                              "features": FEATURES})
    return specs


def make_pipeline(spec: dict) -> Pipeline:
    feats = spec["features"]
    pre = make_preprocessor([f for f in NUMERIC if f in feats], [f for f in CATEGORICAL if f in feats],
                            [f for f in BINARY if f in feats])
    return Pipeline([("preprocess", pre), ("model", clone(spec["estimator"]))])


def undersample(train: pd.DataFrame, seed: int = SEED) -> pd.DataFrame:
    """Keep every no-show and an equal-size random sample of completed appointments (training data only)."""
    pos = train[train[TARGET] == 1]
    neg = train[train[TARGET] == 0].sample(n=len(pos), random_state=seed)
    return pd.concat([pos, neg]).sort_values(["appointment_date", "appointment_id"])


def fit_candidate(spec: dict, train: pd.DataFrame) -> tuple[Pipeline, pd.DataFrame]:
    """Fit one candidate on TRAINING data. Returns the fitted pipeline and the exact rows it was fitted on."""
    fit_rows = undersample(train) if spec["imbalance"] == "undersample" else train
    pipe = make_pipeline(spec)
    model = pipe.named_steps["model"]
    if XGBOOST_AVAILABLE and isinstance(model, XGBClassifier) and spec["imbalance"] == "class_weight":
        model.set_params(scale_pos_weight=float((fit_rows[TARGET] == 0).sum() / (fit_rows[TARGET] == 1).sum()))
    pipe.fit(fit_rows[spec["features"]], fit_rows[TARGET])
    return pipe, fit_rows


def predict_proba(pipe: Pipeline, df: pd.DataFrame, features=None) -> np.ndarray:
    feats = features or list(pipe.feature_names_in_)
    return pipe.predict_proba(df[feats])[:, 1]


# ============================================================================ metrics
def threshold_metrics(y, p, threshold: float) -> dict:
    y = np.asarray(y)
    pred = (np.asarray(p) >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {"threshold": round(float(threshold), 4), "flagged_pct": round(pred.mean() * 100, 2),
            "precision": precision_score(y, pred, zero_division=0), "recall": recall_score(y, pred, zero_division=0),
            "f1": f1_score(y, pred, zero_division=0), "specificity": tn / (tn + fp) if (tn + fp) else 0.0,
            "accuracy": (tp + tn) / len(y), "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn)}


def ranking_metrics(y, p) -> dict:
    y = np.asarray(y)
    single_class = len(np.unique(y)) < 2
    return {"n": int(len(y)), "positives": int(y.sum()), "prevalence_pct": round(y.mean() * 100, 2),
            "roc_auc": np.nan if single_class else roc_auc_score(y, p),
            "pr_auc": np.nan if single_class else average_precision_score(y, p),
            "brier": brier_score_loss(y, p), "log_loss": log_loss(y, np.clip(p, 1e-6, 1 - 1e-6), labels=[0, 1]),
            "mean_predicted_pct": round(float(np.mean(p)) * 100, 2)}


def best_f1_threshold(y, p) -> float:
    """Threshold that maximises F1 (used on VALIDATION data only)."""
    precision, recall, thresholds = precision_recall_curve(y, p)
    denom = precision + recall
    f1 = np.divide(2 * precision * recall, denom, out=np.zeros_like(denom), where=denom > 0)[:-1]
    if len(thresholds) == 0:
        return 0.5
    return float(thresholds[int(np.argmax(f1))])


def threshold_table(y, p, thresholds=None, capacity_pcts=(5, 10, 20, 30, 40)) -> pd.DataFrame:
    """Metrics at fixed probability thresholds and at 'flag the top k% riskiest bookings' cut-offs."""
    rows = []
    for t in (thresholds if thresholds is not None else np.round(np.arange(0.05, 0.96, 0.05), 2)):
        rows.append({"rule": f"p >= {t:.2f}", **threshold_metrics(y, p, t)})
    for k in capacity_pcts:
        t = float(np.quantile(p, 1 - k / 100))
        rows.append({"rule": f"top {k}% risk", **threshold_metrics(y, p, t)})
    return pd.DataFrame(rows).round(4)


# ============================================================================ comparison & selection
def compare_models(train: pd.DataFrame, validation: pd.DataFrame, specs=None, verbose=True):
    """Fit every candidate on TRAIN, score on VALIDATION. The test set is not touched here."""
    results, fitted = [], {}
    for spec in specs or candidate_specs():
        start = time.perf_counter()
        pipe, fit_rows = fit_candidate(spec, train)
        p_val = predict_proba(pipe, validation, spec["features"])
        p_train = predict_proba(pipe, train, spec["features"])
        thr = best_f1_threshold(validation[TARGET], p_val)
        row = {"model": spec["name"], "family": spec["family"], "imbalance": spec["imbalance"],
               "n_features_in": len(spec["features"]), "train_rows_used": len(fit_rows),
               "train_roc_auc": roc_auc_score(train[TARGET], p_train),
               **{f"val_{k}": v for k, v in ranking_metrics(validation[TARGET], p_val).items()
                  if k in ("roc_auc", "pr_auc", "brier", "log_loss", "mean_predicted_pct")},
               "val_best_f1_threshold": thr,
               **{f"val_{k}_at_best_f1": v for k, v in threshold_metrics(validation[TARGET], p_val, thr).items()
                  if k in ("precision", "recall", "f1", "flagged_pct")},
               "fit_seconds": round(time.perf_counter() - start, 1)}
        results.append(row)
        fitted[spec["name"]] = {"spec": spec, "pipeline": pipe, "fit_rows": fit_rows, "p_val": p_val}
        if verbose:
            print(f"  {spec['name']:<34} val ROC-AUC {row['val_roc_auc']:.4f}  PR-AUC {row['val_pr_auc']:.4f}"
                  f"  ({row['fit_seconds']}s)")
    table = pd.DataFrame(results)
    table["train_minus_val_roc_auc"] = table["train_roc_auc"] - table["val_roc_auc"]
    return table.sort_values(["val_pr_auc", "val_roc_auc"], ascending=False).reset_index(drop=True), fitted


def pr_auc_standard_error(y, p, n_boot: int = 300, seed: int = SEED) -> float:
    """Bootstrap standard error of PR-AUC on a fixed set of predictions."""
    rng = np.random.default_rng(seed)
    y, p = np.asarray(y), np.asarray(p)
    values = [average_precision_score(y[b], p[b]) for b in (rng.integers(0, len(y), len(y)) for _ in range(n_boot))]
    return float(np.std(values, ddof=1))


def select_model(comparison: pd.DataFrame, fitted: dict, validation: pd.DataFrame) -> tuple[str, dict]:
    """One-standard-error rule on validation data only.
    1. Primary metric: validation PR-AUC (the informative metric at ~8% prevalence).
    2. Every non-baseline candidate within one bootstrap standard error of the best PR-AUC is treated as
       statistically tied.
    3. Among tied candidates, choose the best-calibrated one (lowest validation Brier score), because the
       probabilities are meant to be used directly by staff; ROC-AUC breaks any remaining tie.
    Baselines cannot be selected (they are reference points)."""
    eligible = comparison[~comparison["family"].str.startswith("Baseline")]
    top = eligible.sort_values(["val_pr_auc", "val_roc_auc"], ascending=False).iloc[0]
    se = pr_auc_standard_error(validation[TARGET], fitted[top["model"]]["p_val"])
    tied = eligible[eligible["val_pr_auc"] >= top["val_pr_auc"] - se]
    chosen = tied.sort_values(["val_brier", "val_roc_auc"], ascending=[True, False]).iloc[0]
    info = {"best_val_pr_auc_model": str(top["model"]), "best_val_pr_auc": float(top["val_pr_auc"]),
            "pr_auc_bootstrap_se": se, "tied_within_1se": tied["model"].tolist(),
            "chosen": str(chosen["model"]), "rule": "one-standard-error rule on validation PR-AUC, "
            "then lowest validation Brier score"}
    return str(chosen["model"]), info


# ============================================================================ subgroups
def subgroup_metrics(df: pd.DataFrame, p: np.ndarray, threshold: float, group_col: str,
                     n_boot: int = 500, seed: int = SEED) -> pd.DataFrame:
    """Per-group ranking and threshold metrics with bootstrap 95% CIs for ROC-AUC and PR-AUC."""
    rng = np.random.default_rng(seed)
    rows = []
    y_all = df[TARGET].to_numpy()
    for group, idx in df.groupby(group_col, observed=True).indices.items():
        y, pg = y_all[idx], p[idx]
        row = {"group_by": group_col, "group": group, **ranking_metrics(y, pg)}
        row.update({k: v for k, v in threshold_metrics(y, pg, threshold).items() if k != "threshold"})
        aucs, aps = [], []
        for _ in range(n_boot):
            b = rng.integers(0, len(y), len(y))
            if 0 < y[b].sum() < len(b):
                aucs.append(roc_auc_score(y[b], pg[b]))
                aps.append(average_precision_score(y[b], pg[b]))
        row.update({"roc_auc_ci_low": np.percentile(aucs, 2.5), "roc_auc_ci_high": np.percentile(aucs, 97.5),
                    "pr_auc_ci_low": np.percentile(aps, 2.5), "pr_auc_ci_high": np.percentile(aps, 97.5),
                    "pr_auc_lift_over_prevalence": row["pr_auc"] / y.mean() if y.mean() else np.nan})
        rows.append(row)
    return pd.DataFrame(rows)


def all_subgroups(df: pd.DataFrame, p: np.ndarray, threshold: float, split_name: str) -> pd.DataFrame:
    frame = df.assign(patient_type=np.where(df["is_first_time_patient"] == 1, "First-time", "Returning"),
                      overall="All appointments")
    parts = [subgroup_metrics(frame, p, threshold, col) for col in
             ["overall", "patient_type", "branch_id", "department_id", "age_group", "appointment_weekday"]]
    out = pd.concat(parts, ignore_index=True)
    out.insert(0, "split", split_name)
    return out


# ============================================================================ explainability
def permutation_importance_table(pipe: Pipeline, df: pd.DataFrame, n_repeats: int = 5, seed: int = SEED) -> pd.DataFrame:
    """Drop in validation PR-AUC when each ORIGINAL feature is shuffled (model-agnostic)."""
    feats = list(pipe.feature_names_in_)
    result = permutation_importance(pipe, df[feats], df[TARGET], scoring="average_precision",
                                    n_repeats=n_repeats, random_state=seed, n_jobs=1)
    roc = permutation_importance(pipe, df[feats], df[TARGET], scoring="roc_auc",
                                 n_repeats=n_repeats, random_state=seed, n_jobs=1)
    return (pd.DataFrame({"feature": feats, "pr_auc_drop_mean": result.importances_mean,
                          "pr_auc_drop_std": result.importances_std, "roc_auc_drop_mean": roc.importances_mean,
                          "roc_auc_drop_std": roc.importances_std})
            .sort_values("roc_auc_drop_mean", ascending=False).reset_index(drop=True))


def logistic_coefficients(pipe: Pipeline) -> pd.DataFrame:
    """Standardised coefficients of a fitted logistic-regression pipeline (log-odds per 1 SD / per category)."""
    names = pipe.named_steps["preprocess"].get_feature_names_out()
    coef = pipe.named_steps["model"].coef_.ravel()
    return (pd.DataFrame({"encoded_feature": names, "coefficient": coef, "odds_ratio": np.exp(coef)})
            .assign(abs_coefficient=lambda t: t["coefficient"].abs())
            .sort_values("abs_coefficient", ascending=False).reset_index(drop=True))


def partial_dependence_table(pipe: Pipeline, df: pd.DataFrame, features=("lead_time_days", "age", "appointment_hour")):
    rows = []
    X = df[list(pipe.feature_names_in_)].astype({f: float for f in NUMERIC})  # PDP needs float columns
    for f in features:
        pdp = partial_dependence(pipe, X, [f], kind="average", grid_resolution=25)
        for v, a in zip(pdp["grid_values"][0], pdp["average"][0]):
            rows.append({"feature": f, "value": float(v), "average_predicted_probability": float(a)})
    return pd.DataFrame(rows)


# ============================================================================ validation checks
def preprocessing_fit_checks(pipe: Pipeline, fit_rows: pd.DataFrame, validation: pd.DataFrame) -> list[dict]:
    """Prove the preprocessing statistics come from the training rows only."""
    checks = []
    add = lambda name, ok, detail="": checks.append({"check": name, "passed": bool(ok), "detail": str(detail)})
    pre = pipe.named_steps["preprocess"]
    num = pre.named_transformers_["numeric"]
    medians = num.named_steps["impute"].statistics_
    add("imputer medians equal TRAINING medians", np.allclose(medians, fit_rows[NUMERIC].median().to_numpy()))
    imputed = fit_rows[NUMERIC].fillna(fit_rows[NUMERIC].median())
    add("scaler means equal TRAINING means", np.allclose(num.named_steps["scale"].mean_, imputed.mean().to_numpy()))
    cats = pre.named_transformers_["categorical"].categories_
    add("one-hot categories learned from TRAINING rows only",
        all(set(c) == set(fit_rows[col].unique()) for c, col in zip(cats, CATEGORICAL)))
    differs = not np.allclose(medians, validation[NUMERIC].median().to_numpy()) or \
        not np.allclose(num.named_steps["scale"].mean_, validation[NUMERIC].fillna(validation[NUMERIC].median()).mean())
    add("fitted statistics differ from validation statistics (sanity: not refitted on validation)", differs)
    return checks


def chronology_checks(train, validation, test=None) -> list[dict]:
    checks = []
    add = lambda name, ok, detail="": checks.append({"check": name, "passed": bool(ok), "detail": str(detail)})
    add("train ends before validation starts", train["appointment_date"].max() < validation["appointment_date"].min(),
        f"{train['appointment_date'].max().date()} < {validation['appointment_date'].min().date()}")
    add("no appointment shared by train and validation",
        not set(train["appointment_id"]) & set(validation["appointment_id"]))
    if test is not None:
        add("validation ends before test starts", validation["appointment_date"].max() < test["appointment_date"].min(),
            f"{validation['appointment_date'].max().date()} < {test['appointment_date'].min().date()}")
        add("no appointment shared with test",
            not (set(test["appointment_id"]) & (set(train["appointment_id"]) | set(validation["appointment_id"]))))
    return checks


def label_permutation_check(spec: dict, train: pd.DataFrame, validation: pd.DataFrame, seed: int = SEED) -> dict:
    """Fit the selected configuration on SHUFFLED training labels. With no leakage, validation ROC-AUC
    must be close to 0.5 (if features secretly encoded the target, it would stay high)."""
    shuffled = train.copy()
    shuffled[TARGET] = np.random.default_rng(seed).permutation(shuffled[TARGET].to_numpy())
    pipe, _ = fit_candidate(spec, shuffled)
    auc = roc_auc_score(validation[TARGET], predict_proba(pipe, validation, spec["features"]))
    return {"check": "selected model trained on shuffled labels scores ~0.5 ROC-AUC on validation",
            "passed": bool(abs(auc - 0.5) < 0.03), "detail": f"ROC-AUC = {auc:.4f}"}


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ============================================================================ persistence
def save_model(pipe: Pipeline, metadata: dict, model_dir: Path = MODEL_DIR) -> dict:
    model_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipe, model_dir / "noshow_model.joblib")
    joblib.dump(pipe.named_steps["preprocess"], model_dir / "preprocessor.joblib")
    (model_dir / "model_metadata.json").write_text(json.dumps(metadata, indent=2, default=str))
    return {f.name: file_sha256(f) for f in sorted(model_dir.glob("*.joblib"))}


def load_model(model_dir: Path = MODEL_DIR) -> tuple[Pipeline, dict]:
    pipe = joblib.load(model_dir / "noshow_model.joblib")
    metadata = json.loads((model_dir / "model_metadata.json").read_text())
    return pipe, metadata


def predict_noshow(df: pd.DataFrame, model_dir: Path = MODEL_DIR) -> pd.DataFrame:
    """Score new bookings with the saved model. Returns probability and flag at the saved threshold."""
    pipe, meta = load_model(model_dir)
    missing = set(meta["features"]) - set(df.columns)
    if missing:
        raise ValueError(f"Missing features: {sorted(missing)}")
    p = pipe.predict_proba(df[meta["features"]])[:, 1]
    return pd.DataFrame({"appointment_id": df.get("appointment_id"), "no_show_probability": p,
                         "flag_high_risk": (p >= meta["threshold"]).astype(int)})


# ============================================================================ orchestration
def run(data_dir=DATA_DIR, model_dir=MODEL_DIR, report_dir=REPORT_DIR, verbose=True) -> dict:
    report_dir.mkdir(parents=True, exist_ok=True)
    inputs_before = {f.name: file_sha256(f) for f in sorted(data_dir.glob("noshow_*.csv"))}
    checks = [{"stage": "features", **c} for c in leakage_feature_checks()]

    # ---- 1. train + validation only: compare, select, choose threshold
    train, validation = load_split("train", data_dir), load_split("validation", data_dir)
    checks += [{"stage": "chronology", **c} for c in chronology_checks(train, validation)]
    if verbose:
        print("Comparing models (fit on train, scored on validation):")
    comparison, fitted = compare_models(train, validation, verbose=verbose)
    best_name, selection_info = select_model(comparison, fitted, validation)
    best = fitted[best_name]
    threshold = best_f1_threshold(validation[TARGET], best["p_val"])
    checks += [{"stage": "preprocessing", **c} for c in
               preprocessing_fit_checks(best["pipeline"], best["fit_rows"], validation)]
    checks.append({"stage": "leakage", **label_permutation_check(best["spec"], train, validation)})

    # reproducibility: refitting the selected configuration gives identical validation predictions
    refit, _ = fit_candidate(best["spec"], train)
    same = np.array_equal(predict_proba(refit, validation), best["p_val"])
    checks.append({"stage": "reproducibility", "check": "refitting the selected model reproduces validation predictions",
                   "passed": bool(same), "detail": ""})

    val_thresholds = threshold_table(validation[TARGET], best["p_val"])
    val_metrics = {**ranking_metrics(validation[TARGET], best["p_val"]),
                   **threshold_metrics(validation[TARGET], best["p_val"], threshold)}
    importance = permutation_importance_table(best["pipeline"], validation)
    pdp = partial_dependence_table(best["pipeline"], validation)
    lr_name = comparison[comparison["family"] == "Logistic Regression"].iloc[0]["model"]
    coefficients = logistic_coefficients(fitted[lr_name]["pipeline"])
    frac_pos, mean_pred = calibration_curve(validation[TARGET], best["p_val"], n_bins=10, strategy="quantile")
    calibration = pd.DataFrame({"mean_predicted": mean_pred, "observed_rate": frac_pos})

    # ---- 2. freeze the selection BEFORE the test set is loaded
    selection = {"model": best_name, "family": best["spec"]["family"], "imbalance": best["spec"]["imbalance"],
                 "threshold": threshold, "threshold_rule": "maximum F1 on the validation set",
                 "selection_metric": "validation PR-AUC with one-standard-error rule; ties -> lowest Brier",
                 "selection_details": selection_info}
    frozen_hash = hashlib.sha256(json.dumps(selection, sort_keys=True).encode()).hexdigest()

    # ---- 3. test: loaded and evaluated once
    test = load_split("test", data_dir)
    checks += [{"stage": "chronology", **c} for c in chronology_checks(train, validation, test)]
    p_test = predict_proba(best["pipeline"], test)
    test_pred = (p_test >= threshold).astype(int)
    test_metrics = {**ranking_metrics(test[TARGET], p_test), **threshold_metrics(test[TARGET], p_test, threshold)}
    rng = np.random.default_rng(SEED)
    boot = [(roc_auc_score(test[TARGET].iloc[b], p_test[b]), average_precision_score(test[TARGET].iloc[b], p_test[b]))
            for b in (rng.integers(0, len(test), len(test)) for _ in range(1000))]
    test_metrics.update({"roc_auc_ci95": [float(np.percentile([b[0] for b in boot], q)) for q in (2.5, 97.5)],
                         "pr_auc_ci95": [float(np.percentile([b[1] for b in boot], q)) for q in (2.5, 97.5)]})
    baseline_rows = {name: ranking_metrics(test[TARGET], predict_proba(fitted[name]["pipeline"], test))
                     for name in ["baseline_prior", "baseline_lead_time_only"]}
    subgroups = pd.concat([all_subgroups(validation, best["p_val"], threshold, "validation"),
                           all_subgroups(test, p_test, threshold, "test")], ignore_index=True)
    test_thresholds = threshold_table(test[TARGET], p_test)

    # ---- 4. persist model, then reload and verify
    metadata = {
        "model_name": best_name, "family": best["spec"]["family"], "imbalance_strategy": best["spec"]["imbalance"],
        "threshold": threshold, "threshold_rule": selection["threshold_rule"],
        "selection_metric": selection["selection_metric"], "selection_frozen_sha256": frozen_hash,
        "features": list(best["pipeline"].feature_names_in_), "numeric_features": NUMERIC,
        "categorical_features": CATEGORICAL, "binary_features": BINARY,
        "excluded_features": EXCLUDED_FEATURES, "target": "no_show (1 = No Show, 0 = Completed)",
        "prediction_time": "booking date", "trained_on": describe_split(train),
        "training_rows_used": len(best["fit_rows"]), "validated_on": describe_split(validation),
        "tested_on": describe_split(test), "random_seed": SEED, "sklearn_version": sklearn.__version__,
        "xgboost_available": XGBOOST_AVAILABLE, "xgboost_note": XGBOOST_ERROR,
        "data_note": "SYNTHETIC data (Module 1 simulation). Metrics do not represent real hospital performance.",
        "input_file_sha256": inputs_before,
    }
    model_hashes = save_model(best["pipeline"], metadata, model_dir)
    loaded, _ = load_model(model_dir)
    test_from_disk = pd.read_csv(data_dir / "noshow_test.csv", parse_dates=["appointment_date", "booked_date"])
    p_loaded = predict_proba(loaded, test_from_disk)
    checks.append({"stage": "serialization", "check": "reloaded model reproduces test probabilities exactly",
                   "passed": bool(np.array_equal(p_loaded, p_test)), "detail": ""})
    checks.append({"stage": "serialization", "check": "predictions on unseen test data are valid probabilities",
                   "passed": bool(len(p_loaded) == len(test) and np.all((p_loaded >= 0) & (p_loaded <= 1))),
                   "detail": f"{len(p_loaded):,} rows"})
    scored = predict_noshow(test_from_disk, model_dir)
    checks.append({"stage": "serialization", "check": "predict_noshow() flags match the saved threshold",
                   "passed": bool(np.array_equal(scored["flag_high_risk"].to_numpy(), test_pred)), "detail": ""})
    overall_test = subgroups[(subgroups["split"] == "test") & (subgroups["group_by"] == "overall")].iloc[0]
    checks.append({"stage": "subgroups", "check": "overall subgroup row equals the headline test metrics",
                   "passed": bool(np.isclose(overall_test["roc_auc"], test_metrics["roc_auc"])
                                  and overall_test["tp"] == test_metrics["tp"]), "detail": ""})
    pt = subgroups[(subgroups["split"] == "test") & (subgroups["group_by"] == "patient_type")]
    checks.append({"stage": "subgroups", "check": "first-time + returning counts add up to the test set",
                   "passed": bool(pt["n"].sum() == len(test) and pt["tp"].sum() == test_metrics["tp"]
                                  and pt["fp"].sum() == test_metrics["fp"]), "detail": ""})
    for c in ["branch_id", "department_id"]:
        g = subgroups[(subgroups["split"] == "test") & (subgroups["group_by"] == c)]
        checks.append({"stage": "subgroups", "check": f"{c} subgroup counts add up to the test set",
                       "passed": bool(g["n"].sum() == len(test) and g["positives"].sum() == test[TARGET].sum()),
                       "detail": ""})
    inputs_after = {f.name: file_sha256(f) for f in sorted(data_dir.glob("noshow_*.csv"))}
    checks.append({"stage": "inputs", "check": "Module 3 input files unchanged", "passed": inputs_before == inputs_after,
                   "detail": ""})

    # ---- 5. reports
    comparison.drop(columns=["fit_seconds"]).round(4).to_csv(report_dir / "model_comparison.csv", index=False)
    val_thresholds.to_csv(report_dir / "threshold_comparison_validation.csv", index=False)
    test_thresholds.to_csv(report_dir / "threshold_comparison_test.csv", index=False)
    subgroups.round(4).to_csv(report_dir / "subgroup_evaluation.csv", index=False)
    importance.round(5).to_csv(report_dir / "feature_importance_permutation.csv", index=False)
    coefficients.round(5).to_csv(report_dir / "logistic_regression_coefficients.csv", index=False)
    pdp.round(5).to_csv(report_dir / "partial_dependence.csv", index=False)
    calibration.round(5).to_csv(report_dir / "calibration_validation.csv", index=False)
    for name, y, p in [("validation", validation[TARGET], best["p_val"]), ("test", test[TARGET], p_test)]:
        pred = (p >= threshold).astype(int)
        pd.DataFrame(confusion_matrix(y, pred, labels=[0, 1]), index=["actual_completed", "actual_no_show"],
                     columns=["predicted_completed", "predicted_no_show"]).to_csv(report_dir / f"confusion_matrix_{name}.csv")
        rep = classification_report(y, pred, labels=[0, 1], target_names=["Completed", "No Show"], output_dict=True,
                                    zero_division=0)
        pd.DataFrame(rep).T.round(4).to_csv(report_dir / f"classification_report_{name}.csv")
    final = {"selection": selection, "selection_frozen_sha256": frozen_hash, "validation_metrics": val_metrics,
             "test_metrics": test_metrics, "test_baselines": baseline_rows,
             "data_note": metadata["data_note"], "model_file_sha256": model_hashes}
    (report_dir / "final_test_metrics.json").write_text(json.dumps(final, indent=2, default=float))
    (report_dir / "validation_checks.json").write_text(json.dumps(checks, indent=2, default=str))

    return {"train": train, "validation": validation, "test": test, "comparison": comparison, "fitted": fitted,
            "best_name": best_name, "best": best, "threshold": threshold, "p_test": p_test,
            "val_thresholds": val_thresholds, "test_thresholds": test_thresholds, "val_metrics": val_metrics,
            "test_metrics": test_metrics, "baselines": baseline_rows, "subgroups": subgroups,
            "importance": importance, "coefficients": coefficients, "pdp": pdp, "calibration": calibration,
            "checks": checks, "metadata": metadata, "selection": selection, "selection_info": selection_info}


def main() -> int:
    out = run()
    failed = [c for c in out["checks"] if not c["passed"]]
    tm = out["test_metrics"]
    print(f"\nSelected model: {out['best_name']}  threshold {out['threshold']:.4f}")
    print(f"TEST  ROC-AUC {tm['roc_auc']:.4f}  PR-AUC {tm['pr_auc']:.4f} (prevalence {tm['prevalence_pct']}%)  "
          f"precision {tm['precision']:.3f}  recall {tm['recall']:.3f}  F1 {tm['f1']:.3f}  flagged {tm['flagged_pct']}%")
    print(f"Checks passed: {len(out['checks']) - len(failed)}/{len(out['checks'])}")
    for c in failed:
        print(f"  FAIL [{c['stage']}] {c['check']}: {c['detail']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
