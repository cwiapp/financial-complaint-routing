"""Frozen stage-3 comparison of transparent, linear, and nonlinear classifiers.

Only aggregate metrics are exported. The May retrospective set is never used
for tuning or selection; a validation-only selection file is written first.
"""

from __future__ import annotations

import os

for _thread_env in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                    "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_thread_env] = "1"

import argparse
import csv
import hashlib
import json
import platform
import re
import statistics
import sys
import time
import warnings
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn import __version__ as sklearn_version
from sklearn.exceptions import ConvergenceWarning
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.svm import SVC

import phase2_frozen as frozen


HERE = Path(__file__).resolve().parent
FAMILIES = ("naive_bayes", "logistic_regression", "rbf_svc")


def file_sha256(path: Path) -> str:
    return frozen.sha256_file(path)


def load_config(path: Path = HERE / "config.json") -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def verify_frozen_files(config: dict) -> dict:
    checked = {}
    for filename, key in (("phase2_frozen.py", "phase2_frozen_sha256"),
                          ("phase2_reference.json", "phase2_reference_sha256")):
        actual = file_sha256(HERE / filename)
        if actual != config["source"][key]:
            raise ValueError(f"frozen source hash mismatch: {filename}")
        checked[filename] = actual
    return checked


def prepare_dataset(data_path: Path, config: dict) -> dict:
    """Return internal rows and aggregate audits, with no narrative export."""
    data_path = Path(data_path)
    digest = file_sha256(data_path)
    if digest != config["source"]["sha256"]:
        raise ValueError("ZIP SHA-256 differs from frozen protocol")
    audit, candidates = frozen.scan_source(data_path, config["source"]["prefix_rows"])
    kept, dedup = frozen.deduplicate(candidates)
    splits, details = frozen.split_rows(kept)
    actual_counts = {name: len(rows) for name, rows in splits.items()}
    expected = config["split"]["expected_counts"]
    if actual_counts != expected:
        raise ValueError(f"split count drift: expected {expected}, got {actual_counts}")
    if len(set().union(*({r["hash"] for r in rows} for rows in splits.values()))) != sum(actual_counts.values()):
        raise AssertionError("normalized narrative leaked across splits")
    return {"source_sha256": digest, "audit": audit, "dedup": dedup,
            "splits": splits, "split_details": details}


def make_vectorizer(config: dict, ngram_range: tuple[int, int] | None = None) -> TfidfVectorizer:
    spec = config["features"]["tfidf"]
    return TfidfVectorizer(
        tokenizer=frozen.tokenize, token_pattern=None, lowercase=False,
        min_df=spec["min_df"],
        ngram_range=ngram_range or tuple(spec["ngram_range"]),
        max_features=spec["max_features"], sublinear_tf=spec["sublinear_tf"],
        norm=spec["norm"], dtype=np.float32,
    )


def sparse_nbytes(matrix) -> int:
    return int(matrix.data.nbytes + matrix.indices.nbytes + matrix.indptr.nbytes)


def make_estimator(family: str, params: dict, config: dict, seed: int):
    if family == "logistic_regression":
        spec = config["models"][family]
        return LogisticRegression(
            C=params["C"], class_weight=params["class_weight"],
            penalty=spec["penalty"], solver=spec["solver"],
            max_iter=spec["max_iter"], tol=spec["tol"], random_state=seed,
        )
    if family == "rbf_svc":
        return SVC(C=params["C"], gamma=params["gamma"],
                   class_weight=params["class_weight"],
                   probability=False, kernel="rbf", random_state=seed,
                   cache_size=200)
    raise ValueError(f"unsupported estimator family: {family}")


def validation_row(family: str, params: dict, rows: list[dict], pred: list[str],
                   fit_seconds: float, predict_seconds: float,
                   order: int, convergence_warnings: int = 0) -> dict:
    metrics = frozen.evaluate(rows, pred)
    return {
        "family": family, "params": params, "order": order,
        "accuracy": metrics["accuracy"], "macro_f1": metrics["macro_f1"],
        "per_class_recall": {p: metrics["per_class"][p]["recall"] for p in frozen.PRODUCTS},
        "fit_seconds": fit_seconds,
        "prediction_ms_per_doc": 1000 * predict_seconds / len(rows),
        "convergence_warnings": convergence_warnings,
    }


def validation_grid(train: list[dict], validation: list[dict], config: dict) -> tuple[list[dict], dict]:
    train_text = [r["text"] for r in train]
    val_text = [r["text"] for r in validation]
    y_train = [r["label"] for r in train]
    rows: list[dict] = []
    start = time.perf_counter()
    nb = frozen.CountNaiveBayes(min_doc_freq=config["models"]["naive_bayes"]["min_doc_freq"])
    nb.fit(train)
    nb_fit = time.perf_counter() - start
    for alpha in config["models"]["naive_bayes"]["alpha"]:
        t = time.perf_counter()
        pred = nb.predict(validation, alpha)
        rows.append(validation_row("naive_bayes", {"alpha": alpha}, validation, pred,
                                   nb_fit, time.perf_counter() - t, len(rows)))
    t = time.perf_counter()
    vectorizer = make_vectorizer(config)
    x_train = vectorizer.fit_transform(train_text)
    vectorizer_fit_seconds = time.perf_counter() - t
    t = time.perf_counter()
    x_val = vectorizer.transform(val_text)
    transform_seconds = time.perf_counter() - t
    for family in ("logistic_regression", "rbf_svc"):
        spec = config["models"][family]
        if family == "logistic_regression":
            param_grid = ({"C": c, "class_weight": weight}
                          for c in spec["C"] for weight in spec["class_weight"])
        else:
            param_grid = ({"C": c, "gamma": gamma, "class_weight": weight}
                          for c in spec["C"] for gamma in spec["gamma"]
                          for weight in spec["class_weight"])
        for params in param_grid:
            model = make_estimator(family, params, config, config["analysis"]["repeat_fit_seeds"][0])
            t = time.perf_counter()
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ConvergenceWarning)
                model.fit(x_train, y_train)
            fit_seconds = time.perf_counter() - t
            t = time.perf_counter()
            pred = model.predict(x_val).tolist()
            predict_seconds = transform_seconds + time.perf_counter() - t
            rows.append(validation_row(
                family, params, validation, pred,
                vectorizer_fit_seconds + fit_seconds, predict_seconds, len(rows),
                sum(issubclass(w.category, ConvergenceWarning) for w in caught),
            ))
    matrix = {"train_shape": list(x_train.shape), "validation_shape": list(x_val.shape),
              "train_csr_bytes": sparse_nbytes(x_train),
              "validation_csr_bytes": sparse_nbytes(x_val),
              "train_dense_float32_bytes": int(x_train.shape[0] * x_train.shape[1] * 4),
              "validation_dense_float32_bytes": int(x_val.shape[0] * x_val.shape[1] * 4),
              "tfidf_vocabulary_size": len(vectorizer.vocabulary_),
              "vectorizer_fit_seconds": vectorizer_fit_seconds,
              "validation_transform_seconds": transform_seconds,
              "idf_fit_on_train_only": True}
    return rows, matrix


def select_model(validation_candidates: list[dict], config: dict) -> dict:
    """Pure April-only selection; no May argument or global test state."""
    if not validation_candidates:
        raise ValueError("no validation candidates")
    best_by_family = {}
    for family in FAMILIES:
        family_rows = [r for r in validation_candidates if r["family"] == family]
        if not family_rows:
            raise ValueError(f"missing family: {family}")
        best_by_family[family] = max(
            family_rows, key=lambda r: (r["macro_f1"], r["accuracy"], -r["order"])
        )
    selection = config["selection"]
    peak = max(r["macro_f1"] for r in best_by_family.values())
    tolerance = selection["shortlist_tolerance_absolute"]
    shortlist = [r for r in best_by_family.values() if r["macro_f1"] >= peak - tolerance - 1e-12]
    recall_floor = selection["min_per_class_validation_recall"]
    latency_ceiling = selection["max_validation_prediction_ms_per_document"]
    eligible = [r for r in shortlist
                if all(v is not None and v >= recall_floor for v in r["per_class_recall"].values())
                and r["prediction_ms_per_doc"] < latency_ceiling]
    if eligible:
        preference = selection["family_preference"]
        chosen = min(eligible, key=lambda r: preference.index(r["family"]))
        reason = "within 0.01 of best April macro-F1; recall and latency gates passed; frozen family preference"
        constraints_passed = True
    else:
        chosen = max(best_by_family.values(),
                     key=lambda r: (r["macro_f1"], r["accuracy"], -r["order"]))
        reason = "fallback to highest April macro-F1; no shortlisted family passed every recall and latency gate"
        constraints_passed = False
    return {
        "selected_family": chosen["family"], "selected_params": chosen["params"],
        "selected_validation": chosen,
        "family_best": best_by_family,
        "global_best_validation_macro_f1": peak,
        "shortlist_families": [r["family"] for r in shortlist],
        "eligible_families": [r["family"] for r in eligible],
        "constraints_passed": constraints_passed, "reason": reason,
    }


def perturb_every_tenth(text: str) -> str:
    tokens = frozen.tokenize(text)
    return " ".join(token for i, token in enumerate(tokens, 1) if i % 10)


def train_fixed_model(family: str, params: dict, train: list[dict], config: dict, seed: int):
    """Fit vectorizer and estimator afresh; return model, vectorizer, timing, memory."""
    start = time.perf_counter()
    if family == "naive_bayes":
        model = frozen.CountNaiveBayes(min_doc_freq=config["models"][family]["min_doc_freq"])
        model.fit(train)
        elapsed = time.perf_counter() - start
        return model, None, {"vectorizer_seconds": 0.0, "model_fit_seconds": elapsed,
                             "end_to_end_fit_seconds": elapsed}, None
    vectorizer = make_vectorizer(config)
    x_train = vectorizer.fit_transform([r["text"] for r in train])
    vectorizer_seconds = time.perf_counter() - start
    model = make_estimator(family, params, config, seed)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        model.fit(x_train, [r["label"] for r in train])
    elapsed = time.perf_counter() - start
    training_matrix = {"shape": list(x_train.shape), "csr_bytes": sparse_nbytes(x_train),
                       "dense_float32_bytes": int(x_train.shape[0] * x_train.shape[1] * 4),
                       "convergence_warnings": sum(issubclass(w.category, ConvergenceWarning)
                                                    for w in caught)}
    return model, vectorizer, {
        "vectorizer_seconds": vectorizer_seconds,
        "model_fit_seconds": elapsed - vectorizer_seconds,
        "end_to_end_fit_seconds": elapsed,
    }, training_matrix


def predict_texts(family: str, model, vectorizer, texts: list[str], params: dict) -> list[str]:
    if family == "naive_bayes":
        return [model.predict_one(text, params["alpha"]) for text in texts]
    return model.predict(vectorizer.transform(texts)).tolist()


def predict_timed(family: str, model, vectorizer, rows: list[dict], params: dict) -> tuple[list[str], dict]:
    texts = [r["text"] for r in rows]
    start = time.perf_counter()
    pred = predict_texts(family, model, vectorizer, texts, params)
    batch_seconds = time.perf_counter() - start
    individual_ms = []
    for text in texts[: min(100, len(texts))]:
        t = time.perf_counter()
        predict_texts(family, model, vectorizer, [text], params)
        individual_ms.append((time.perf_counter() - t) * 1000)
    return pred, {
        "batch_seconds_including_transform": batch_seconds,
        "batch_ms_per_document": 1000 * batch_seconds / len(rows),
        "individual_sample_n": len(individual_ms),
        "individual_mean_ms": statistics.mean(individual_ms),
        "individual_median_ms": statistics.median(individual_ms),
        "individual_p95_ms": sorted(individual_ms)[int(.95 * (len(individual_ms) - 1))],
    }


def subgroup_metrics(rows: list[dict], pred: list[str], min_n: int = 30) -> dict:
    if len(rows) != len(pred):
        raise ValueError("row and prediction counts differ")
    masks = {
        "length_lt500": lambda row: len(row["text"]) < 500,
        "length_500_1999": lambda row: 500 <= len(row["text"]) < 2000,
        "length_ge2000": lambda row: len(row["text"]) >= 2000,
        "redacted": lambda row: bool(re.search(r"\bx{4,}\b", row["text"])),
        "not_redacted": lambda row: not re.search(r"\bx{4,}\b", row["text"]),
        "may_1_15": lambda row: row["date"].day <= 15,
        "may_16_31": lambda row: row["date"].day >= 16,
    }
    output = {}
    for name, match in masks.items():
        ids = [i for i, row in enumerate(rows) if match(row)]
        n = len(ids)
        item = {"n": n, "suppressed_below_min_n": n < min_n}
        if n >= min_n:
            correct = sum(rows[i]["label"] == pred[i] for i in ids)
            item["accuracy"] = correct / n
            item["correct"] = correct
            item["accuracy_95_wilson"] = frozen.wilson(correct, n)
            item["class_support"] = {p: sum(rows[i]["label"] == p for i in ids)
                                     for p in frozen.PRODUCTS}
        output[name] = item
    return output


def validation_perturbation(family: str, model, vectorizer, validation: list[dict],
                            params: dict) -> dict:
    clean = predict_texts(family, model, vectorizer,
                          [r["text"] for r in validation], params)
    disturbed = predict_texts(family, model, vectorizer,
                              [perturb_every_tenth(r["text"]) for r in validation], params)
    clean_score = frozen.evaluate(validation, clean)["macro_f1"]
    disturbed_score = frozen.evaluate(validation, disturbed)["macro_f1"]
    return {"clean_macro_f1": clean_score, "perturbed_macro_f1": disturbed_score,
            "delta_perturbed_minus_clean": disturbed_score - clean_score,
            "changed_prediction_count": sum(a != b for a, b in zip(clean, disturbed))}


def logistic_supplement(train: list[dict], validation: list[dict],
                        params: dict, config: dict) -> dict:
    train_text = [r["text"] for r in train]
    val_text = [r["text"] for r in validation]
    y_train = [r["label"] for r in train]
    unigram = make_vectorizer(config, (1, 1))
    x_train = unigram.fit_transform(train_text)
    x_val = unigram.transform(val_text)
    model = make_estimator("logistic_regression", params, config, 42)
    model.fit(x_train, y_train)
    uni_metrics = frozen.evaluate(validation, model.predict(x_val).tolist())
    curve = []
    for fraction in config["analysis"]["logistic_learning_fractions"]:
        if fraction == 1.0:
            indexes = list(range(len(train)))
        else:
            indexes, _ = train_test_split(
                list(range(len(train))), train_size=fraction,
                random_state=config["analysis"]["repeat_fit_seeds"][0],
                stratify=y_train,
            )
        subset = [train[i] for i in indexes]
        vectorizer = make_vectorizer(config)
        fit_matrix = vectorizer.fit_transform([r["text"] for r in subset])
        classifier = make_estimator("logistic_regression", params, config, 42)
        classifier.fit(fit_matrix, [r["label"] for r in subset])
        predictions = classifier.predict(vectorizer.transform(val_text)).tolist()
        metrics = frozen.evaluate(validation, predictions)
        curve.append({"fraction": fraction, "train_n": len(subset),
                      "validation_accuracy": metrics["accuracy"],
                      "validation_macro_f1": metrics["macro_f1"],
                      "vocabulary_size": len(vectorizer.vocabulary_)})
    return {"unigram_ablation": {"validation_accuracy": uni_metrics["accuracy"],
                                  "validation_macro_f1": uni_metrics["macro_f1"],
                                  "vocabulary_size": len(unigram.vocabulary_),
                                  "not_used_for_selection": True},
            "learning_curve": curve}


def safe_logistic_terms(model, vectorizer, config: dict) -> dict:
    wanted = config["analysis"]["safe_terms_for_logistic_coefficients"]
    vocab = vectorizer.vocabulary_
    output = {}
    for term in wanted:
        if term in vocab:
            index = vocab[term]
            output[term] = {label: float(model.coef_[i, index])
                            for i, label in enumerate(model.classes_)}
    return output


def top_confusions(metrics: dict, count: int = 6) -> list[dict]:
    errors = []
    for truth, predictions in metrics["confusion_matrix"].items():
        for predicted, n in predictions.items():
            if predicted != truth and n:
                errors.append({"true": truth, "predicted": predicted, "n": n})
    return sorted(errors, key=lambda x: (-x["n"], x["true"], x["predicted"]))[:count]


def peak_process_memory() -> dict:
    try:
        import psutil
        info = psutil.Process().memory_info()
        return {"rss_bytes_at_end": info.rss,
                "peak_working_set_bytes": getattr(info, "peak_wset", None),
                "scope": "whole process, not attributable to a single model"}
    except ImportError:
        return {"rss_bytes_at_end": None, "peak_working_set_bytes": None,
                "scope": "psutil unavailable"}


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_validation_csv(path: Path, candidates: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            "family", "params", "accuracy", "macro_f1", "prediction_ms_per_doc",
            "fit_seconds", "min_class_recall", "convergence_warnings",
        ])
        writer.writeheader()
        for item in candidates:
            writer.writerow({"family": item["family"],
                             "params": json.dumps(item["params"], sort_keys=True),
                             "accuracy": item["accuracy"], "macro_f1": item["macro_f1"],
                             "prediction_ms_per_doc": item["prediction_ms_per_doc"],
                             "fit_seconds": item["fit_seconds"],
                             "min_class_recall": min(item["per_class_recall"].values()),
                             "convergence_warnings": item["convergence_warnings"]})


def disagreement_audit(rows: list[dict], selected: list[str], other: list[str],
                       min_pattern_n: int = 5) -> dict:
    if len(rows) != len(selected) or len(rows) != len(other):
        raise ValueError("disagreement audit requires aligned May rows")
    categories = Counter()
    patterns = Counter()
    for row, chosen, alternative in zip(rows, selected, other):
        truth = row["label"]
        chosen_ok = chosen == truth
        other_ok = alternative == truth
        if chosen_ok and other_ok:
            categories["both_correct"] += 1
        elif chosen_ok:
            categories["selected_correct_other_wrong"] += 1
        elif other_ok:
            categories["other_correct_selected_wrong"] += 1
        else:
            categories["both_wrong"] += 1
        if chosen != alternative:
            categories["different_predictions"] += 1
            patterns[(truth, chosen, alternative)] += 1
    ranked = sorted(((truth, chosen, alternative, n)
                     for (truth, chosen, alternative), n in patterns.items()
                     if n >= min_pattern_n), key=lambda x: (-x[3], x[:3]))[:10]
    return {
        "n": len(rows),
        "counts": {name: categories[name] for name in (
            "both_correct", "selected_correct_other_wrong",
            "other_correct_selected_wrong", "both_wrong", "different_predictions")},
        "top_disagreement_patterns_min_n_5": [
            {"true": truth, "selected": chosen, "other": alternative, "n": n}
            for truth, chosen, alternative, n in ranked
        ],
    }


def write_comparison_csv(output_dir: Path, summary: dict) -> None:
    family_best = summary["family_best"]
    models = summary["may_retrospective"]["models"]
    with (output_dir / "comparison.csv").open("w", encoding="utf-8", newline="") as stream:
        fields = ["family", "april_validation_macro_f1", "may_accuracy",
                  "may_macro_f1", "may_macro_f1_ci_low", "may_macro_f1_ci_high",
                  "fit_seconds_seed42", "batch_predict_ms_per_doc_seed42"]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for family in FAMILIES:
            may = models[family]
            ci = may["metrics"]["macro_f1_95_bootstrap"]
            writer.writerow({
                "family": family,
                "april_validation_macro_f1": family_best[family]["macro_f1"],
                "may_accuracy": may["metrics"]["accuracy"],
                "may_macro_f1": may["metrics"]["macro_f1"],
                "may_macro_f1_ci_low": ci[0], "may_macro_f1_ci_high": ci[1],
                "fit_seconds_seed42": may["repeats"][0]["fit_timing"]["end_to_end_fit_seconds"],
                "batch_predict_ms_per_doc_seed42": may["repeats"][0]["prediction_timing"]["batch_ms_per_document"],
            })
        for name, key in (("majority", "majority"), ("stage1_rules", "rules_from_stage1")):
            metrics = summary["may_retrospective"][key]
            ci = metrics["macro_f1_95_bootstrap"]
            writer.writerow({"family": name, "may_accuracy": metrics["accuracy"],
                             "may_macro_f1": metrics["macro_f1"],
                             "may_macro_f1_ci_low": ci[0],
                             "may_macro_f1_ci_high": ci[1]})
    with (output_dir / "recall.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["family", "class", "may_support",
                                                       "may_precision", "may_recall", "may_f1"])
        writer.writeheader()
        for family in FAMILIES:
            for label, metrics in models[family]["metrics"]["per_class"].items():
                writer.writerow({"family": family, "class": label,
                                 "may_support": metrics["support"],
                                 "may_precision": metrics["precision"],
                                 "may_recall": metrics["recall"],
                                 "may_f1": metrics["f1"]})


def augment_existing_summary(data_path: Path, output_dir: Path,
                             config_path: Path = HERE / "config.json") -> dict:
    """Add only descriptive May diagnostics to an already frozen run.

    No validation grid is repeated and no model selection is changed.
    """
    output_dir = Path(output_dir)
    summary_path = output_dir / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    config = load_config(config_path)
    if summary["protocol"]["config_sha256"] != file_sha256(Path(config_path)):
        raise ValueError("summary/config hash mismatch")
    if summary["selection_basis_file_sha256"] != file_sha256(output_dir / "selection_basis.json"):
        raise ValueError("frozen selection file changed")
    prepared = prepare_dataset(data_path, config)
    train = prepared["splits"]["train"]
    test = prepared["splits"]["test"]
    predictions = {}
    for family in FAMILIES:
        params = summary["family_best"][family]["params"]
        model, vectorizer, _, _ = train_fixed_model(family, params, train, config, 42)
        pred = predict_texts(family, model, vectorizer, [r["text"] for r in test], params)
        expected = summary["may_retrospective"]["models"][family]["metrics"]
        reproduced = frozen.evaluate(test, pred)
        if (abs(reproduced["macro_f1"] - expected["macro_f1"]) > 1e-12
                or reproduced["confusion_matrix"] != expected["confusion_matrix"]):
            raise AssertionError(f"May aggregate metrics drifted for {family}")
        predictions[family] = pred
    selected_family = summary["selection_basis"]["selected_family"]
    selected = predictions[selected_family]
    summary["may_retrospective"]["subgroups_selected"] = subgroup_metrics(
        test, selected, config["analysis"]["subgroup_min_n"])
    summary["may_retrospective"]["selected_vs_each"] = {
        family: disagreement_audit(test, selected, pred)
        for family, pred in predictions.items() if family != selected_family
    }
    import scipy
    import joblib
    import psutil
    import threadpoolctl
    summary["environment"].update({
        "scipy": scipy.__version__, "joblib": joblib.__version__,
        "psutil": psutil.__version__, "threadpoolctl": threadpoolctl.__version__,
        "cpu_logical_count": psutil.cpu_count(logical=True),
        "cpu_physical_count": psutil.cpu_count(logical=False),
        "system_memory_total_bytes": psutil.virtual_memory().total,
        "numeric_thread_limits_requested": 1,
        "numeric_threadpool_observed": [
            {"internal_api": x.get("internal_api"), "num_threads": x.get("num_threads")}
            for x in threadpoolctl.threadpool_info()
        ],
    })
    summary["checks"].update({"posthoc_selection_unchanged": True,
                               "posthoc_may_metrics_reproduce": True})
    summary["checks"].pop("posthoc_may_predictions_reproduce", None)
    summary["posthoc_descriptive_added_utc"] = datetime.now(timezone.utc).isoformat()
    write_json(summary_path, summary)
    write_comparison_csv(output_dir, summary)
    return summary


def run(data_path: Path, output_dir: Path, config_path: Path = HERE / "config.json") -> dict:
    config_path = Path(config_path)
    config = load_config(config_path)
    config_hash = file_sha256(config_path)
    frozen_hashes = verify_frozen_files(config)
    start = time.perf_counter()
    prepared = prepare_dataset(data_path, config)
    train, validation, test = (prepared["splits"][name]
                               for name in ("train", "validation", "test"))
    data_seconds = time.perf_counter() - start
    candidates, matrix = validation_grid(train, validation, config)
    choice = select_model(candidates, config)
    selection_basis = {
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "config_sha256": config_hash,
        "source_sha256": prepared["source_sha256"],
        "validation_only": True,
        "may_outcomes_consulted_for_this_selection": False,
        "may_previously_inspected_in_stage2": True,
        "candidate_count": len(candidates),
        **choice,
    }
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    selection_path = output_dir / "selection_basis.json"
    write_json(selection_path, selection_basis)
    selection_file_hash = file_sha256(selection_path)
    # Only after the frozen validation-only selection file exists may May be scored.
    family_best = choice["family_best"]
    supplement = logistic_supplement(train, validation,
                                     family_best["logistic_regression"]["params"], config)
    family_results = {}
    first_predictions = {}
    robustness = {}
    safe_terms = {}
    for family in FAMILIES:
        params = family_best[family]["params"]
        repetitions = []
        for seed in config["analysis"]["repeat_fit_seeds"]:
            model, vectorizer, fit_timing, training_matrix = train_fixed_model(
                family, params, train, config, seed)
            if seed == config["analysis"]["repeat_fit_seeds"][0]:
                robustness[family] = validation_perturbation(
                    family, model, vectorizer, validation, params)
                if family == "logistic_regression":
                    safe_terms = safe_logistic_terms(model, vectorizer, config)
            predictions, predict_timing = predict_timed(family, model, vectorizer, test, params)
            metrics = frozen.evaluate(test, predictions,
                                      with_interval=(seed == config["analysis"]["repeat_fit_seeds"][0]))
            if seed == config["analysis"]["repeat_fit_seeds"][0]:
                first_predictions[family] = predictions
                primary_metrics = metrics
            repetitions.append({"seed": seed, "accuracy": metrics["accuracy"],
                                "macro_f1": metrics["macro_f1"],
                                "fit_timing": fit_timing,
                                "prediction_timing": predict_timing,
                                "training_matrix": training_matrix})
        family_results[family] = {
            "params": params, "primary_seed": config["analysis"]["repeat_fit_seeds"][0],
            "metrics": primary_metrics, "repeats": repetitions,
            "repeat_macro_f1_range": [min(r["macro_f1"] for r in repetitions),
                                      max(r["macro_f1"] for r in repetitions)],
            "repeat_accuracy_range": [min(r["accuracy"] for r in repetitions),
                                      max(r["accuracy"] for r in repetitions)],
        }
    majority = max(frozen.PRODUCTS, key=lambda p: sum(r["label"] == p for r in train))
    majority_pred = [majority] * len(test)
    rule_routes = [frozen.rule_route(r["text"]) for r in test]
    rule_pred = [item[0] for item in rule_routes]
    rule_reasons = dict(sorted(Counter(item[1] for item in rule_routes if item[0] is None).items()))
    nb_ref_alpha = json.loads((HERE / "phase2_reference.json").read_text(encoding="utf-8"))["model"]["selected_alpha"]
    if nb_ref_alpha != family_best["naive_bayes"]["params"]["alpha"]:
        nb_reference = frozen.CountNaiveBayes().fit(train)
        nb_ref_pred = nb_reference.predict(test, nb_ref_alpha)
    else:
        nb_ref_pred = first_predictions["naive_bayes"]
    nb_ref_metrics = frozen.evaluate(test, nb_ref_pred, True)
    phase2_reference = json.loads((HERE / "phase2_reference.json").read_text(encoding="utf-8"))
    if abs(nb_ref_metrics["macro_f1"] - phase2_reference["test"]["naive_bayes"]["macro_f1"]) > 1e-12:
        raise AssertionError("phase2 frozen NB baseline no longer reproduces")
    selected_family = choice["selected_family"]
    selected_pred = first_predictions[selected_family]
    selected_metrics = family_results[selected_family]["metrics"]
    paired = frozen.paired_bootstrap_macro_f1_delta(
        [r["label"] for r in test], selected_pred, nb_ref_pred,
        draws=config["analysis"]["bootstrap_replicates"],
        seed=config["analysis"]["bootstrap_seed"],
    )
    disagreements = {family: sum(a != b for a, b in zip(selected_pred, pred))
                     for family, pred in first_predictions.items() if family != selected_family}
    result = {
        "protocol": {"version": config["protocol_version"],
                     "config_sha256": config_hash,
                     "phase2_frozen_hashes": frozen_hashes,
                     "may_status": "retrospective; May was viewed in stage2; no May-based model or hyperparameter choice",
                     "no_train_validation_refit": True,
                     "input_feature": "narrative text only; English tokens extracted without language filtering"},
        "source": {"archive": Path(data_path).name,
                   "sha256": prepared["source_sha256"],
                   "rows_read": prepared["audit"]["rows_read"],
                   "nonempty_narratives": prepared["audit"]["nonempty_narratives"],
                   "six_class_narratives": prepared["audit"]["selected_six_narratives"]},
        "deduplication": prepared["dedup"],
        "splits": prepared["split_details"]["splits"],
        "validation_candidates": candidates,
        "family_best": family_best,
        "tfidf_matrix": matrix,
        "selection_basis": selection_basis,
        "selection_basis_file_sha256": selection_file_hash,
        "validation_robustness": robustness,
        "logistic_ablation": supplement["unigram_ablation"],
        "logistic_learning_curve": supplement["learning_curve"],
        "safe_predeclared_logistic_terms": safe_terms,
        "may_retrospective": {
            "models": family_results,
            "majority": frozen.evaluate(test, majority_pred, True),
            "rules_from_stage1": frozen.evaluate(test, rule_pred, True),
            "rules_review_reasons": rule_reasons,
            "phase2_nb_reference": nb_ref_metrics,
            "selected_family": selected_family,
            "selected_confusion_matrix": selected_metrics["confusion_matrix"],
            "paired_delta_selected_minus_nb": paired,
            "subgroups_selected": subgroup_metrics(
                test, selected_pred, config["analysis"]["subgroup_min_n"]),
            "top_off_diagonal_selected": top_confusions(selected_metrics),
            "selected_disagreement_counts": disagreements,
        },
        "resources": {"process_memory": peak_process_memory(),
                      "data_read_seconds": data_seconds,
                      "total_run_seconds": time.perf_counter() - start,
                      "single_thread_numeric_libraries": True},
        "environment": {"python": platform.python_version(),
                        "numpy": np.__version__, "scikit_learn": sklearn_version,
                        "platform": platform.platform()},
        "checks": {"selection_file_written_before_may_predictions": True,
                   "may_used_for_selection": False,
                   "raw_text_exported": False,
                   "phase2_nb_reproduced": True,
                   "all_models_share_may_rows": len(test)},
    }
    write_json(output_dir / "summary.json", result)
    write_validation_csv(output_dir / "tuning.csv", candidates)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True,
                        help="Path to the user-provided historical complaints.csv.zip outside the repository")
    parser.add_argument("--output-dir", type=Path, default=HERE / "results")
    parser.add_argument("--config", type=Path, default=HERE / "config.json")
    parser.add_argument("--augment-existing", action="store_true",
                        help="Add aggregate diagnostics to an existing frozen run without redoing the grid")
    args = parser.parse_args()
    summary = (augment_existing_summary(args.data, args.output_dir, args.config)
               if args.augment_existing else run(args.data, args.output_dir, args.config))
    print(json.dumps({
        "output": str(args.output_dir / "summary.json"),
        "train_validation_may": [summary["splits"][k]["n"]
                                 for k in ("train", "validation", "test")],
        "selected": summary["selection_basis"]["selected_family"],
        "may_macro_f1": summary["may_retrospective"]["models"][
            summary["selection_basis"]["selected_family"]]["metrics"]["macro_f1"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
