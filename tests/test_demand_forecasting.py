"""Automated tests for src/demand_forecasting.py (Module 5).

Run from the project root (standard library only):
    venv/bin/python -m unittest discover -s tests -v
The tests are also pytest-compatible (`pytest tests/`) if pytest is installed.
Most tests use a small synthetic frame built here, so they are fast and do not depend on Module 3 files;
the last class runs smoke tests on the real Module 3 dataset when it exists.
"""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import demand_forecasting as df_mod  # noqa: E402

HOLIDAY = pd.Timestamp("2025-02-04")  # a Tuesday


def make_long(n_days: int = 140, seed: int = 0) -> pd.DataFrame:
    """Tiny hierarchy: network total = branch B1 + branch B2. Sundays and one holiday are closed."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2025-01-01", periods=n_days, freq="D")
    closed = (dates.day_of_week == 6) | (dates == HOLIDAY)
    weekday_level = np.array([30, 28, 27, 26, 29, 12, 0])
    rows = []
    b = {}
    for sid, mult in [("B1", 1.0), ("B2", 0.5)]:
        slots = np.where(closed, 0, np.where(dates.day_of_week == 5, 20, 40) * mult).astype(int)
        y = np.where(closed, 0, rng.poisson(weekday_level[dates.day_of_week] * mult))
        b[sid] = (y, slots)
    b["ALL"] = (b["B1"][0] + b["B2"][0], b["B1"][1] + b["B2"][1])
    n_train, n_val = int(n_days * 0.7), int(n_days * 0.15)
    split = np.array(["train"] * n_train + ["validation"] * n_val + ["test"] * (n_days - n_train - n_val))
    for sid, (y, slots) in b.items():
        rows.append(pd.DataFrame({
            "series_level": "total" if sid == "ALL" else "branch", "series_id": sid, "series_name": sid,
            "date": dates.strftime("%Y-%m-%d"), df_mod.TARGET: y, "available_slots": slots,
            "is_operating_day": (slots > 0).astype(int), "is_public_holiday": (dates == HOLIDAY).astype(int),
            "day_of_week": dates.day_of_week, "split": split}))
    return pd.concat(rows, ignore_index=True)


def make_data(**kw):
    return df_mod.to_wide(df_mod.validate_demand_frame(make_long(**kw)))


class TestDataValidation(unittest.TestCase):
    def test_sorting_is_restored(self):
        shuffled = make_long().sample(frac=1, random_state=1)
        out = df_mod.validate_demand_frame(shuffled)
        self.assertTrue(out.equals(out.sort_values(["series_id", "date"]).reset_index(drop=True)))
        for _, g in out.groupby("series_id"):
            self.assertTrue(g["date"].is_monotonic_increasing)

    def test_missing_date_raises(self):
        long = make_long()
        long = long.drop(long[(long.series_id == "B1") & (long.date == "2025-01-10")].index)
        with self.assertRaisesRegex(ValueError, "Missing dates"):
            df_mod.validate_demand_frame(long)

    def test_duplicate_date_raises(self):
        long = make_long()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            df_mod.validate_demand_frame(pd.concat([long, long.iloc[[5]]]))

    def test_negative_demand_raises(self):
        long = make_long()
        long.loc[3, df_mod.TARGET] = -1
        with self.assertRaisesRegex(ValueError, "non-negative"):
            df_mod.validate_demand_frame(long)

    def test_missing_column_raises(self):
        with self.assertRaisesRegex(ValueError, "Missing columns"):
            df_mod.validate_demand_frame(make_long().drop(columns=["available_slots"]))

    def test_hierarchy_check_detects_incoherence(self):
        long = df_mod.validate_demand_frame(make_long())
        self.assertTrue(all(c["passed"] for c in df_mod.hierarchy_checks(long)))
        long.loc[(long.series_id == "B1") & (long.date == "2025-01-06"), df_mod.TARGET] += 5
        self.assertFalse(all(c["passed"] for c in df_mod.hierarchy_checks(long)))


class TestFeatures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = make_data()
        cls.feats = df_mod.build_origin_features(cls.data, np.arange(27, cls.data.n_dates - 1))

    def _row(self, origin, h, sid="B1"):
        f = self.feats
        return f[(f.origin_idx == origin) & (f.horizon == h) & (f.series_id == sid)].iloc[0]

    def test_lag_values_are_correct(self):
        y = self.data.y[:, list(self.data.series.series_id).index("B1")]
        closed = self.data.network_closed
        for origin, h in [(50, 1), (50, 7), (73, 3)]:
            r = self._row(origin, h)
            d = origin + h
            for k in range(1, 5):
                expected = np.nan if closed[d - 7 * k] else y[d - 7 * k]
                np.testing.assert_allclose(r[f"sw_lag_{k}"] * r["scale"], expected, equal_nan=True)
            window = y[origin - 6: origin + 1][~closed[origin - 6: origin + 1]]
            self.assertAlmostEqual(r["raw_rolling_mean_7"], window.mean())
            same_wd = [j for j in range(0, d - 6) if (j % 7) == (d % 7) and not closed[j]]
            self.assertAlmostEqual(r["raw_weekday_history_mean"], y[same_wd].mean())
            open_28 = y[origin - 27: origin + 1][~closed[origin - 27: origin + 1]]
            self.assertAlmostEqual(r["scale"], max(open_28.mean(), 1.0))

    def test_seasonal_naive_skips_holiday(self):
        h_idx = self.data.idx(HOLIDAY)
        target = h_idx + 7                                   # one week after the holiday
        r = self._row(target - 1, 1)
        y = self.data.y[:, list(self.data.series.series_id).index("B1")]
        self.assertEqual(r["raw_seasonal_naive"], y[target - 14])

    def test_features_do_not_use_future_demand(self):
        rng = np.random.default_rng(3)
        for origin in [40, 66, 90]:
            base = df_mod.build_origin_features(self.data, np.array([origin]))
            future = df_mod.DemandData(**{**self.data.__dict__, "y": self.data.y.copy()})
            future.y[origin + 1:] = rng.integers(0, 1000, future.y[origin + 1:].shape)
            pert = df_mod.build_origin_features(future, np.array([origin]))
            cols = [c for c in base.columns if c not in ("actual", "origin_date", "target_date", "series_id", "series_level")]
            np.testing.assert_allclose(base[cols].to_numpy(float), pert[cols].to_numpy(float), equal_nan=True)
            # the label is the only thing allowed to change
            self.assertFalse(np.allclose(base["actual"], pert["actual"]))

    def test_horizon_alignment(self):
        f = self.feats
        self.assertTrue(((f.target_date - f.origin_date).dt.days == f.horizon).all())
        self.assertTrue((f.target_idx - 7 <= f.origin_idx).all())
        self.assertEqual(sorted(f.horizon.unique()), list(df_mod.HORIZONS))

    def test_horizon_above_seven_is_rejected(self):
        with self.assertRaises(ValueError):
            df_mod.build_origin_features(self.data, np.array([40]), horizons=[8])

    def test_origins_need_four_weeks_of_history(self):
        f = df_mod.build_origin_features(self.data, np.arange(0, 40))
        self.assertGreaterEqual(f.origin_idx.min(), df_mod.MIN_HISTORY_DAYS - 1)


class TestSplits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = make_data()
        cls.feats = df_mod.build_origin_features(cls.data, np.arange(27, cls.data.n_dates - 1))

    def test_training_rows_end_before_fit_end(self):
        end = self.data.boundaries["train"][1]
        rows = df_mod.training_rows(self.feats, end, uses_roster=False)
        self.assertLessEqual(rows.target_date.max(), end)
        self.assertEqual(rows.target_network_closed.sum(), 0)

    def test_period_rows_stay_inside_period(self):
        for period in ["validation", "test"]:
            start, end = self.data.boundaries[period]
            rows = df_mod.rows_for_period(self.feats, self.data, period)
            self.assertTrue(rows.target_date.between(start, end).all())
            self.assertTrue((rows.origin_date < rows.target_date).all())

    def test_boundaries_are_ordered(self):
        b = self.data.boundaries
        self.assertLess(b["train"][1], b["validation"][0])
        self.assertLess(b["validation"][1], b["test"][0])


class TestHoltWinters(unittest.TestCase):
    def test_state_does_not_use_future(self):
        y = make_data().y[:, 0]
        _, l1, s1 = df_mod.hw_filter(y, 0.2, 0.1)
        y2 = y.copy()
        y2[70:] = 999
        _, l2, s2 = df_mod.hw_filter(y2, 0.2, 0.1)
        np.testing.assert_allclose(l1[:70], l2[:70])
        np.testing.assert_allclose(s1[:70], s2[:70])

    def test_recovers_pure_weekly_pattern(self):
        pattern = np.array([30, 28, 27, 26, 29, 12, 0], float)
        y = np.tile(pattern, 10)
        params = df_mod.fit_holt_winters(y, np.ones(len(y), bool))
        f = df_mod.hw_forecasts(y, params, np.array([60]), np.array([3]))
        self.assertAlmostEqual(f[0], pattern[63 % 7], places=3)

    def test_holiday_imputation_uses_past_only(self):
        y = np.arange(30, dtype=float)
        closed = np.zeros(30, bool)
        closed[20] = True
        out = df_mod.impute_closures(y, closed)
        self.assertEqual(out[20], y[13])
        np.testing.assert_array_equal(np.delete(out, 20), np.delete(y, 20))


class _NegativeEstimator:
    def predict(self, X):
        return np.full(len(X), -5.0)


class TestModelsAndOutputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = make_data()
        cls.feats = df_mod.build_origin_features(cls.data, np.arange(27, cls.data.n_dates - 1))
        cls.rows = df_mod.rows_for_period(cls.feats, cls.data, "test")
        cls.models = {m.name: m for m in df_mod.candidate_models()}

    def _fit(self, name):
        m = {x.name: x for x in df_mod.candidate_models()}[name]
        if m.name.startswith("random_forest"):
            m.hyperparameters["n_estimators"] = 20
        return m.fit(self.data, self.feats, self.data.boundaries["validation"][1])

    def test_prediction_output_schema(self):
        fc = df_mod.forecast_frame(self._fit("seasonal_naive"), self.data, self.rows)
        self.assertEqual(list(fc.columns), df_mod.PREDICTION_COLUMNS)
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(fc.origin_date))
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(fc.target_date))
        self.assertTrue(fc.horizon.between(1, 7).all())
        self.assertFalse(fc.forecast.isna().any())

    def test_forecasts_are_nonnegative_and_zero_when_closed(self):
        m = df_mod.ForecastModel("neg", "test", "ml", True, 0, "", estimator=_NegativeEstimator(),
                                 features=df_mod.BASE_FEATURES)
        all_rows = self.feats[self.feats.target_date >= self.data.boundaries["test"][0]]
        p = m.predict(self.data, all_rows)
        self.assertTrue((p >= 0).all())
        for name in ["holt_winters", "gradient_boosting_roster", "seasonal_naive", "roster_utilisation_4w"]:
            p = self._fit(name).predict(self.data, all_rows)
            self.assertTrue((p >= 0).all(), name)
            self.assertTrue((p[all_rows.target_network_closed.to_numpy() == 1] == 0).all(), name)

    def test_roster_models_respect_capacity(self):
        p = self._fit("gradient_boosting_roster").predict(self.data, self.rows)
        self.assertTrue((p <= self.rows.raw_target_slots.to_numpy() + 1e-9).all())

    def test_serialization_round_trip(self):
        for name in ["random_forest_roster", "holt_winters", "weekday_historical_average"]:
            m = self._fit(name)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "m.joblib"
                df_mod.save_model(m, path)
                loaded = df_mod.load_model(path)
            np.testing.assert_array_equal(m.predict(self.data, self.rows), loaded.predict(self.data, self.rows))

    def test_reproducibility(self):
        for name in ["random_forest", "gradient_boosting_roster", "holt_winters"]:
            a = self._fit(name).predict(self.data, self.rows)
            b = self._fit(name).predict(self.data, self.rows)
            np.testing.assert_array_equal(a, b)

    def test_ml_fit_uses_only_past_targets(self):
        m = self._fit("gradient_boosting")
        end = self.data.boundaries["validation"][1]
        rows = df_mod.training_rows(self.feats, end, uses_roster=False)
        self.assertEqual(m.estimator.n_features_in_, len(df_mod.BASE_FEATURES))
        self.assertLessEqual(rows.target_date.max(), end)
        # changing demand AFTER the fit end must not change the fitted model's predictions on fixed inputs
        future = df_mod.DemandData(**{**self.data.__dict__, "y": self.data.y.copy()})
        future.y[self.data.idx(end) + 1:] += 50
        feats2 = df_mod.build_origin_features(future, np.arange(27, future.n_dates - 1))
        m2 = {x.name: x for x in df_mod.candidate_models()}["gradient_boosting"].fit(future, feats2, end)
        X = self.rows[df_mod.BASE_FEATURES]
        np.testing.assert_array_equal(m.estimator.predict(X), m2.estimator.predict(X))


class TestMetricsAndIntervals(unittest.TestCase):
    def test_error_metrics(self):
        m = df_mod.error_metrics([10, 0, 10], [12, 1, 7])
        self.assertAlmostEqual(m["mae"], 2.0)
        self.assertAlmostEqual(m["wape_pct"], 30.0)
        self.assertAlmostEqual(m["bias_pct"], 0.0)
        self.assertAlmostEqual(m["rmse"], np.sqrt((4 + 1 + 9) / 3))

    def test_mase_denominator_is_seasonal_naive_mae(self):
        data = make_data()
        end = data.boundaries["train"][1]
        d = df_mod.mase_denominators(data, end)
        e = data.idx(end)
        y, c = data.y[: e + 1, 0], data.network_closed[: e + 1]
        ok = ~c[7:] & ~c[:-7]
        self.assertAlmostEqual(d.iloc[0], np.abs(y[7:] - y[:-7])[ok].mean())

    def test_intervals_bracket_forecast_and_are_nonnegative(self):
        rng = np.random.default_rng(0)
        fc = pd.DataFrame({"series_id": ["A"] * 200, "series_level": "total", "horizon": 1,
                           "actual": rng.poisson(3, 200).astype(float), "forecast": 3.0, "forced_zero": False})
        fc.loc[:4, ["forced_zero", "forecast"]] = [True, 0.0]   # a known closure is forecast as 0
        cal = df_mod.calibrate_intervals(fc)
        out = df_mod.apply_intervals(fc, cal)
        self.assertTrue((out.lower_95 >= 0).all())
        self.assertTrue(((out.lower_95 <= out.lower_80) & (out.lower_80 <= out.forecast + 1e-9)).all())
        self.assertTrue(((out.forecast <= out.upper_80 + 1e-9) & (out.upper_80 <= out.upper_95)).all())
        self.assertTrue((out.loc[out.forced_zero, ["lower_80", "upper_95"]] == 0).all().all())


@unittest.skipUnless(df_mod.DATA_PATH.exists(), "Module 3 dataset not available")
class TestRealDataset(unittest.TestCase):
    def test_real_dataset_shape_and_hierarchy(self):
        long = df_mod.load_demand()
        data = df_mod.to_wide(long)
        self.assertEqual(data.y.shape, (365, 45))
        self.assertEqual(data.series.series_level.value_counts().to_dict(),
                         {"branch_department": 32, "department": 8, "branch": 4, "total": 1})
        self.assertTrue(all(c["passed"] for c in df_mod.hierarchy_checks(long)))
        self.assertEqual(int(data.network_closed.sum()), 52 + 5)   # Sundays + 5 weekday public holidays

    def test_real_leakage_checks_pass(self):
        data = df_mod.to_wide(df_mod.load_demand())
        self.assertTrue(all(c["passed"] for c in df_mod.leakage_checks(data)))


if __name__ == "__main__":
    unittest.main()
