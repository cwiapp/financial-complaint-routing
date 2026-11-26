"""Synthetic protocol tests. No real complaint narrative is stored here."""

from __future__ import annotations

import csv
import io
import json
import shutil
import tempfile
import unittest
import warnings
import zipfile
from copy import deepcopy
from datetime import date
from pathlib import Path
from unittest.mock import patch

import phase2_frozen as frozen
import phase3


HERE = Path(__file__).resolve().parent
TMP = HERE / "tmp"
TMP.mkdir(exist_ok=True)
HEADERS = ["Date received", "Product", "Consumer complaint narrative",
           "Complaint ID", "Issue", "Company response to consumer"]
WORDS = ("collector", "checking", "card", "remittance", "mortgage", "bureau")
PRIVATE_MARKER = "privateclientalpha"


def complaint(day: str, label: str, narrative: str, identifier: str) -> dict:
    return {"Date received": day, "Product": label,
            "Consumer complaint narrative": narrative, "Complaint ID": identifier,
            "Issue": "issueonlyleak", "Company response to consumer": "responseonlyleak"}


def synthetic_rows(include_cross_date_conflict: bool = False) -> list[dict]:
    rows = []
    for i, (label, word) in enumerate(zip(frozen.PRODUCTS, WORDS)):
        for j in range(2):
            rows.append(complaint(f"2026-03-0{j + 1}", label,
                                  f"{PRIVATE_MARKER} synthetic {word} {word} training item {i} {j}",
                                  f"train-{i}-{j}"))
        rows.append(complaint("2026-04-10", label,
                              f"validationmarker synthetic {word} {word} item {i}",
                              f"val-{i}"))
        rows.append(complaint("2026-05-10", label,
                              f"maymarker synthetic {word} {word} item {i}",
                              f"test-{i}"))
    if include_cross_date_conflict:
        rows.append(complaint("2026-04-21", frozen.PRODUCTS[5],
                              "cross date label conflict synthetic narrative", "val-conflict"))
        rows.append(complaint("2026-05-12", frozen.PRODUCTS[0],
                              "CROSS  date label conflict synthetic narrative", "test-conflict"))
    return rows


def write_zip(path: Path, rows: list[dict]) -> None:
    data = io.StringIO(newline="")
    writer = csv.DictWriter(data, fieldnames=HEADERS)
    writer.writeheader()
    writer.writerows(rows)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("complaints.csv", data.getvalue())


def small_config() -> dict:
    config = deepcopy(phase3.load_config())
    config["features"]["tfidf"]["min_df"] = 1
    config["models"]["naive_bayes"]["min_doc_freq"] = 1
    config["models"]["naive_bayes"]["alpha"] = [1.0]
    config["models"]["logistic_regression"]["C"] = [1.0]
    config["models"]["logistic_regression"]["class_weight"] = [None]
    config["models"]["rbf_svc"]["C"] = [1.0]
    config["models"]["rbf_svc"]["gamma"] = ["scale"]
    config["models"]["rbf_svc"]["class_weight"] = [None]
    config["analysis"]["logistic_learning_fractions"] = [0.5, 1.0]
    config["analysis"]["subgroup_min_n"] = 1
    config["analysis"]["bootstrap_replicates"] = 100
    return config


class Phase3ProtocolTests(unittest.TestCase):
    def test_frozen_first_day_label_does_not_consult_later_label(self):
        candidates = [
            {"hash": "later", "text": "example", "label": frozen.PRODUCTS[5],
             "date": date(2026, 4, 21), "id": "v"},
            {"hash": "later", "text": "example", "label": frozen.PRODUCTS[0],
             "date": date(2026, 5, 12), "id": "e"},
            {"hash": "same-day", "text": "ambiguous", "label": frozen.PRODUCTS[0],
             "date": date(2026, 3, 2), "id": "a"},
            {"hash": "same-day", "text": "ambiguous", "label": frozen.PRODUCTS[1],
             "date": date(2026, 3, 2), "id": "b"},
        ]
        kept, audit = frozen.deduplicate(candidates)
        self.assertEqual([(r["hash"], r["label"]) for r in kept],
                         [("later", frozen.PRODUCTS[5])])
        self.assertEqual(audit["later_label_disagreement_rows_dropped"], 1)
        self.assertEqual(audit["earliest_day_conflicting_groups_excluded"], 1)

    def test_prepare_dataset_verifies_hash_counts_and_text_only_rows(self):
        with tempfile.TemporaryDirectory(dir=TMP) as directory:
            path = Path(directory) / "synthetic.zip"
            rows = synthetic_rows(include_cross_date_conflict=True)
            write_zip(path, rows)
            config = small_config()
            config["source"]["sha256"] = phase3.file_sha256(path)
            config["source"]["prefix_rows"] = len(rows)
            config["split"]["expected_counts"] = {
                "train": 12, "validation": 7, "test": 6}
            prepared = phase3.prepare_dataset(path, config)
            self.assertEqual({k: len(v) for k, v in prepared["splits"].items()},
                             config["split"]["expected_counts"])
            self.assertEqual(prepared["dedup"]["later_label_disagreement_rows_dropped"], 1)
            self.assertTrue(any(r["id"] == "val-conflict"
                                for r in prepared["splits"]["validation"]))
            self.assertFalse(any(r["id"] == "test-conflict"
                                 for r in prepared["splits"]["test"]))
            for split in prepared["splits"].values():
                for row in split:
                    self.assertEqual(set(row), {"text", "label", "date", "id", "hash"})
                    self.assertNotIn("issueonlyleak", row["text"])
                    self.assertNotIn("responseonlyleak", row["text"])
            broken = deepcopy(config)
            broken["source"]["sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                phase3.prepare_dataset(path, broken)
            broken = deepcopy(config)
            broken["split"]["expected_counts"]["validation"] = 6
            with self.assertRaisesRegex(ValueError, "split count drift"):
                phase3.prepare_dataset(path, broken)

    def test_validation_grid_fits_tfidf_only_on_training_text(self):
        config = small_config()
        rows = synthetic_rows()
        with tempfile.TemporaryDirectory(dir=TMP) as directory:
            path = Path(directory) / "synthetic.zip"
            write_zip(path, rows)
            config["source"]["sha256"] = phase3.file_sha256(path)
            config["source"]["prefix_rows"] = len(rows)
            config["split"]["expected_counts"] = {
                "train": 12, "validation": 6, "test": 6}
            splits = phase3.prepare_dataset(path, config)["splits"]
        fitted_documents = []
        vectorizers = []
        original_make = phase3.make_vectorizer

        def watched_make(spec, ngram_range=None):
            vectorizer = original_make(spec, ngram_range)
            original_fit_transform = vectorizer.fit_transform

            def watched_fit_transform(documents, *args, **kwargs):
                docs = list(documents)
                fitted_documents.append(docs)
                return original_fit_transform(docs, *args, **kwargs)

            vectorizer.fit_transform = watched_fit_transform
            vectorizers.append(vectorizer)
            return vectorizer

        with patch.object(phase3, "make_vectorizer", side_effect=watched_make):
            candidates, matrix = phase3.validation_grid(
                splits["train"], splits["validation"], config)
        self.assertEqual(len(candidates), 3)
        self.assertEqual(fitted_documents,
                         [[r["text"] for r in splits["train"]]])
        vectorizer = vectorizers[0]
        self.assertNotIn("validationmarker", vectorizer.vocabulary_)
        self.assertNotIn("maymarker", vectorizer.vocabulary_)
        self.assertNotIn("issueonlyleak", vectorizer.vocabulary_)
        self.assertNotIn("responseonlyleak", vectorizer.vocabulary_)
        self.assertNotIn("debt", vectorizer.vocabulary_)  # Present in a label, absent from narratives.
        self.assertNotIn("collection", vectorizer.vocabulary_)
        idf_before = vectorizer.idf_.copy()
        vectorizer.transform([r["text"] for r in splits["test"]])
        self.assertTrue((vectorizer.idf_ == idf_before).all())
        self.assertEqual(matrix["train_shape"][0], 12)
        self.assertEqual(matrix["validation_shape"][0], 6)

    def test_english_tokenizer_excludes_redaction_and_non_english_text(self):
        vectorizer = phase3.make_vectorizer(small_config())
        tokens = vectorizer.build_tokenizer()("XXXX xxxxx 中文 债务 transfer Transfer 123")
        self.assertEqual(tokens, ["transfer", "transfer"])

    def test_convergence_warnings_are_counted_not_hidden(self):
        config = small_config()
        with tempfile.TemporaryDirectory(dir=TMP) as directory:
            path = Path(directory) / "synthetic.zip"
            rows = synthetic_rows()
            write_zip(path, rows)
            config["source"]["sha256"] = phase3.file_sha256(path)
            config["source"]["prefix_rows"] = len(rows)
            config["split"]["expected_counts"] = {
                "train": 12, "validation": 6, "test": 6}
            splits = phase3.prepare_dataset(path, config)["splits"]

        class WarningEstimator:
            def fit(self, matrix, labels):
                warnings.warn("synthetic convergence warning", phase3.ConvergenceWarning)
                return self

            def predict(self, matrix):
                return phase3.np.array([frozen.PRODUCTS[0]] * matrix.shape[0])

        with patch.object(phase3, "make_estimator", return_value=WarningEstimator()):
            candidates, _ = phase3.validation_grid(
                splits["train"], splits["validation"], config)
            _, _, _, training_matrix = phase3.train_fixed_model(
                "logistic_regression", {"C": 1.0, "class_weight": None},
                splits["train"], config, seed=42)
        self.assertEqual([row["convergence_warnings"] for row in candidates
                          if row["family"] != "naive_bayes"], [1, 1])
        self.assertEqual(training_matrix["convergence_warnings"], 1)

    def test_model_selection_uses_only_family_best_validation_evidence(self):
        config = small_config()
        recall = {p: 0.60 for p in frozen.PRODUCTS}

        def candidate(family, score, order, latency=1.0, low_recall=False,
                      may_score=0.0):
            values = dict(recall)
            if low_recall:
                values[frozen.PRODUCTS[-1]] = 0.20
            return {"family": family, "params": {"order": order},
                    "order": order, "macro_f1": score, "accuracy": 0.70,
                    "per_class_recall": values, "prediction_ms_per_doc": latency,
                    "may_macro_f1": may_score}

        candidates = [candidate("naive_bayes", .745, 0),
                      candidate("logistic_regression", .742, 1),
                      candidate("logistic_regression", .730, 2, may_score=1.0),
                      candidate("rbf_svc", .750, 3)]
        choice = phase3.select_model(candidates, config)
        self.assertEqual(choice["selected_family"], "logistic_regression")
        self.assertEqual(choice["selected_params"], {"order": 1})
        reversed_may = deepcopy(candidates)
        for item in reversed_may:
            item["may_macro_f1"] = 1 - item["may_macro_f1"]
        self.assertEqual(phase3.select_model(reversed_may, config)["selected_params"],
                         choice["selected_params"])
        candidates[1]["per_class_recall"][frozen.PRODUCTS[-1]] = .20
        self.assertEqual(phase3.select_model(candidates, config)["selected_family"],
                         "naive_bayes")
        candidates[0]["prediction_ms_per_doc"] = 6.0
        self.assertEqual(phase3.select_model(candidates, config)["selected_family"],
                         "rbf_svc")
        candidates[3]["prediction_ms_per_doc"] = 6.0
        fallback = phase3.select_model(candidates, config)
        self.assertEqual(fallback["selected_family"], "rbf_svc")
        self.assertFalse(fallback["constraints_passed"])

    def test_paired_delta_is_reproducible_and_subgroups_account_for_rows(self):
        true = list(frozen.PRODUCTS) * 3
        first = true[:]
        second = [frozen.PRODUCTS[0]] * len(true)
        a = frozen.paired_bootstrap_macro_f1_delta(true, first, second,
                                                   draws=100, seed=42)
        b = frozen.paired_bootstrap_macro_f1_delta(true, first, second,
                                                   draws=100, seed=42)
        self.assertEqual(a, b)
        self.assertAlmostEqual(a["delta_macro_f1"],
                               frozen.macro_f1(true, first) - frozen.macro_f1(true, second))
        self.assertLess(a["ci_95_percentile"][0], a["ci_95_percentile"][1])
        rows = [
            {"text": "b" * 100, "label": frozen.PRODUCTS[0], "date": date(2026, 5, 1)},
            {"text": "xxxx " + "a" * 600, "label": frozen.PRODUCTS[1], "date": date(2026, 5, 15)},
            {"text": "a" * 2500, "label": frozen.PRODUCTS[2], "date": date(2026, 5, 16)},
            {"text": "c" * 200, "label": frozen.PRODUCTS[3], "date": date(2026, 5, 31)},
        ]
        subgroups = phase3.subgroup_metrics(rows, [r["label"] for r in rows], min_n=1)
        for partition in (("length_lt500", "length_500_1999", "length_ge2000"),
                          ("redacted", "not_redacted"), ("may_1_15", "may_16_31")):
            self.assertEqual(sum(subgroups[name]["n"] for name in partition), len(rows))
        self.assertEqual(subgroups["redacted"]["n"], 1)
        self.assertEqual(subgroups["length_ge2000"]["n"], 1)
        suppressed = phase3.subgroup_metrics(rows, [r["label"] for r in rows], min_n=30)
        self.assertTrue(suppressed["redacted"]["suppressed_below_min_n"])
        self.assertNotIn("accuracy", suppressed["redacted"])

    def test_fixed_seed_repeated_fits_match_predictions(self):
        config = small_config()
        with tempfile.TemporaryDirectory(dir=TMP) as directory:
            path = Path(directory) / "synthetic.zip"
            rows = synthetic_rows()
            write_zip(path, rows)
            config["source"]["sha256"] = phase3.file_sha256(path)
            config["source"]["prefix_rows"] = len(rows)
            config["split"]["expected_counts"] = {
                "train": 12, "validation": 6, "test": 6}
            splits = phase3.prepare_dataset(path, config)["splits"]
        train, test = splits["train"], splits["test"]
        texts = [r["text"] for r in test]
        settings = (
            ("naive_bayes", {"alpha": 1.0}),
            ("logistic_regression", {"C": 1.0, "class_weight": None}),
            ("rbf_svc", {"C": 1.0, "gamma": "scale", "class_weight": None}),
        )
        for family, params in settings:
            with self.subTest(family=family):
                first_model, first_vectorizer, _, _ = phase3.train_fixed_model(
                    family, params, train, config, seed=42)
                second_model, second_vectorizer, _, _ = phase3.train_fixed_model(
                    family, params, train, config, seed=42)
                self.assertEqual(
                    phase3.predict_texts(family, first_model, first_vectorizer, texts, params),
                    phase3.predict_texts(family, second_model, second_vectorizer, texts, params),
                )
                if first_vectorizer is not None:
                    self.assertEqual(first_vectorizer.vocabulary_,
                                     second_vectorizer.vocabulary_)
                    self.assertTrue((first_vectorizer.idf_ == second_vectorizer.idf_).all())

    def test_synthetic_end_to_end_freezes_selection_and_exports_aggregates(self):
        with tempfile.TemporaryDirectory(dir=TMP) as directory:
            root = Path(directory)
            source_path = root / "synthetic.zip"
            rows = synthetic_rows(include_cross_date_conflict=True)
            write_zip(source_path, rows)
            audit, candidates = frozen.scan_source(source_path, len(rows))
            kept, _ = frozen.deduplicate(candidates)
            splits, _ = frozen.split_rows(kept)
            reference_nb = frozen.CountNaiveBayes(min_doc_freq=1).fit(splits["train"])
            reference_metrics = frozen.evaluate(
                splits["test"], reference_nb.predict(splits["test"], 1.0), True)
            reference_path = root / "phase2_reference.json"
            reference_path.write_text(json.dumps({
                "model": {"selected_alpha": 1.0},
                "test": {"naive_bayes": {"macro_f1": reference_metrics["macro_f1"]}},
            }), encoding="utf-8")
            shutil.copyfile(HERE / "phase2_frozen.py", root / "phase2_frozen.py")
            config = small_config()
            config["source"].update({
                "sha256": phase3.file_sha256(source_path),
                "prefix_rows": len(rows),
                "phase2_frozen_sha256": phase3.file_sha256(root / "phase2_frozen.py"),
                "phase2_reference_sha256": phase3.file_sha256(reference_path),
            })
            config["split"]["expected_counts"] = {
                "train": 12, "validation": 7, "test": 6}
            config_path = root / "config.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            output_dir = root / "results"
            original_predict_timed = phase3.predict_timed
            saw_selection_before_may_prediction = []

            def checked_predict_timed(*args, **kwargs):
                saw_selection_before_may_prediction.append(
                    (output_dir / "selection_basis.json").is_file())
                return original_predict_timed(*args, **kwargs)

            with patch.object(phase3, "HERE", root), \
                    patch.object(phase3, "predict_timed", side_effect=checked_predict_timed):
                summary = phase3.run(source_path, output_dir, config_path)
            self.assertTrue(saw_selection_before_may_prediction)
            self.assertTrue(all(saw_selection_before_may_prediction))
            self.assertEqual(summary["selection_basis"]["candidate_count"], 3)
            self.assertEqual(summary["checks"]["all_models_share_may_rows"], 6)
            self.assertTrue(summary["checks"]["phase2_nb_reproduced"])
            self.assertEqual([r["seed"] for r in summary["may_retrospective"]["models"][
                summary["selection_basis"]["selected_family"]]["repeats"]], [42, 43, 44])
            exported = "\n".join(path.read_text(encoding="utf-8")
                                 for path in output_dir.iterdir() if path.suffix in (".json", ".csv"))
            self.assertNotIn(PRIVATE_MARKER, exported)
            self.assertNotIn("issueonlyleak", exported)
            self.assertNotIn("responseonlyleak", exported)
            self.assertNotIn("val-conflict", exported)


if __name__ == "__main__":
    unittest.main()
