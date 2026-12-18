"""Unit, edge-case and mutation tests for Module 6 (src/operations_optimization.py).

Run from the project root:  venv/bin/python -m unittest tests.test_operations_optimization -v
Small hand-made problems test the mathematics; the real (synthetic) inputs are used to prove that the
independent validator catches every kind of constraint violation (mutation tests).
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
from scipy.optimize import Bounds

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import operations_optimization as oo  # noqa: E402

D = pd.to_datetime(["2025-12-01", "2025-12-02", "2025-12-03"])   # Mon, Tue, Wed


def clinic(doctors=("A", "B"), dates=D[:2], K=16):
    return pd.DataFrame([{"doctor_id": d, "date": t, "K": K} for t in dates for d in doctors])


def failed(checks):
    return [c["check"] for c in checks if not c["passed"]]


# ---------------------------------------------------------------------------- lexicographic solver
class TestLexicographic(unittest.TestCase):
    def test_second_stage_preserves_first_optimum(self):
        # x0 + x1 = 4 ; stage 1 min x0 (-> 0); stage 2 max x0 would like 4 but must keep x0 = 0
        A = np.array([[1.0, 1.0]])
        res = oo.solve_lexicographic([np.array([1.0, 0.0]), np.array([-1.0, 0.0])], A, np.array([4.0]),
                                     np.array([4.0]), np.ones(2), Bounds([0, 0], [10, 10]))
        self.assertEqual(res["status"], "optimal")
        self.assertEqual(res["stage_values"][0], 0)
        self.assertAlmostEqual(res["x"][0], 0)
        self.assertTrue(res["priorities_preserved"])

    def test_infeasible_returns_explicit_status(self):
        A = np.array([[1.0]])
        res = oo.solve_lexicographic([np.array([1.0])], A, np.array([5.0]), np.array([5.0]), np.ones(1),
                                     Bounds([0], [3]))
        self.assertEqual(res["status"], "infeasible")
        self.assertIsNone(res["x"])


# ---------------------------------------------------------------------------- S2 / S4 roster model
class TestRosterModel(unittest.TestCase):
    def test_low_demand_releases_capacity_without_unserved(self):
        r = oo.roster_model(clinic(), pd.Series([10, 10], index=D[:2]))
        self.assertEqual(r["status"], "optimal")
        self.assertEqual(r["days"]["unserved_planned"].sum(), 0)
        self.assertEqual(r["doctor_days"]["keep"].sum(), 2)              # one doctor per day suffices
        self.assertTrue(r["priorities_preserved"])

    def test_capacity_and_integrality_constraints(self):
        r = oo.roster_model(clinic(), pd.Series([20, 5], index=D[:2]))
        p = r["doctor_days"]
        self.assertTrue((p["planned"] <= p["K"] * p["keep"]).all())
        self.assertTrue(pd.api.types.is_integer_dtype(p["planned"]))
        self.assertEqual(p.groupby("date")["planned"].sum().tolist(), [20, 5])

    def test_demand_above_capacity_is_reported_as_unserved(self):
        r = oo.roster_model(clinic(), pd.Series([40, 0], index=D[:2]))
        self.assertEqual(r["days"]["unserved_planned"].tolist(), [8, 0])   # 2 doctors x 16 slots = 32
        self.assertEqual(r["days"]["kept_capacity"].iloc[0], 32)

    def test_must_serve_all_is_infeasible_when_demand_exceeds_capacity(self):
        r = oo.roster_model(clinic(), pd.Series([40, 0], index=D[:2]), allow_unserved=False)
        self.assertEqual(r["status"], "infeasible")
        self.assertIsNone(r["doctor_days"])

    def test_extra_capacity_is_used_only_after_roster_is_full(self):
        r = oo.roster_model(clinic(), pd.Series([40, 3], index=D[:2]), allow_extra=True)
        d = r["days"]
        self.assertEqual(d["unserved_planned"].sum(), 0)
        self.assertEqual(d["extra_capacity"].tolist(), [8, 0])

    def test_zero_demand_keeps_minimum_coverage_only(self):
        r = oo.roster_model(clinic(), pd.Series([0, 0], index=D[:2]))
        self.assertEqual(r["doctor_days"]["keep"].sum(), 2)
        self.assertEqual(r["doctor_days"]["planned"].sum(), 0)
        r2 = oo.roster_model(clinic(), pd.Series([0, 0], index=D[:2]), keep_coverage=False)
        self.assertEqual(r2["doctor_days"]["keep"].sum(), 0)

    def test_no_capacity_means_all_demand_unserved(self):
        empty = pd.DataFrame({"doctor_id": pd.Series(dtype=str), "date": pd.Series(dtype="datetime64[ns]"),
                              "K": pd.Series(dtype=int)})
        r = oo.roster_model(empty, pd.Series([7, 0], index=D[:2]))
        self.assertEqual(r["status"], "optimal")
        self.assertEqual(r["days"]["unserved_planned"].tolist(), [7, 0])
        self.assertTrue(r["days"]["no_roster_day"].all())

    def test_only_given_doctor_days_can_be_used(self):
        # doctor B is not rostered on day 2: the plan cannot put B there (eligibility by construction)
        dd = pd.concat([clinic(("A", "B"), D[:1]), clinic(("A",), D[1:2])], ignore_index=True)
        r = oo.roster_model(dd, pd.Series([20, 20], index=D[:2]))
        p = r["doctor_days"]
        self.assertEqual(set(zip(p["doctor_id"], p["date"])), set(zip(dd["doctor_id"], dd["date"])))
        self.assertEqual(r["days"]["unserved_planned"].tolist(), [0, 4])

    def test_workload_balance_is_lowest_priority(self):
        r = oo.roster_model(clinic(dates=D), pd.Series([20, 20, 20], index=D))
        load = r["doctor_days"].groupby("doctor_id")["planned"].sum()
        self.assertEqual(r["stage_values"][0], 0)                         # nothing unserved
        self.assertEqual(r["stage_values"][1], 96)                        # all 6 doctor-days needed (20 > 16)
        self.assertEqual(load.max(), 30)                                  # 60 split evenly


# ---------------------------------------------------------------------------- S3 workload targets
class TestBalancing(unittest.TestCase):
    def test_proportional_targets(self):
        t = oo.proportional_targets(10, np.array([16, 16, 10]))
        self.assertEqual(t.sum(), 10)
        self.assertTrue((t <= [16, 16, 10]).all())
        np.testing.assert_array_equal(oo.proportional_targets(3, np.array([10, 10])), [2, 1])   # tie -> lower index
        np.testing.assert_array_equal(oo.proportional_targets(0, np.array([10, 10])), [0, 0])
        np.testing.assert_array_equal(oo.proportional_targets(4, np.array([0, 10])), [0, 4])
        with self.assertRaises(ValueError):
            oo.proportional_targets(30, np.array([10, 10]))

    def test_balancing_follows_capacity_shares(self):
        dd = pd.DataFrame({"doctor_id": ["A", "B", "A", "B"], "date": [D[0], D[0], D[1], D[1]], "K": [16, 16, 16, 10]})
        r = oo.balancing_model(dd, pd.Series({D[0]: 9, D[1]: 13}))
        a = r["allocation"]
        self.assertEqual(r["status"], "optimal")
        self.assertEqual(a.groupby("date")["allocated"].sum().tolist(), [9, 13])
        self.assertTrue((a["allocated"] <= a["K"]).all())
        self.assertTrue((a["allocated"] >= np.floor(a["target_daily"] + 1e-9)).all())
        self.assertTrue((a["allocated"] <= np.ceil(a["target_daily"] - 1e-9)).all())
        self.assertAlmostEqual(r["period_targets"]["A"], 4.5 + 13 * 16 / 26)
        load = a.groupby("doctor_id")["allocated"].sum()
        self.assertLessEqual(abs(load["A"] - r["period_targets"]["A"]), 1)

    def test_balancing_rejects_bookings_above_slots(self):
        with self.assertRaises(ValueError):
            oo.balancing_model(clinic(dates=D[:1]), pd.Series({D[0]: 40}))


# ---------------------------------------------------------------------------- slot assignment
def appts(minutes, doctor="A", booked=None):
    n = len(minutes)
    return pd.DataFrame({"appointment_id": [f"X{i:02d}" for i in range(n)], "doctor_id": doctor, "minute": minutes,
                         "booked_date": pd.to_datetime(booked or ["2025-11-01"] * n)})


class TestAssignment(unittest.TestCase):
    def test_keeps_original_slot_and_never_double_books(self):
        a = appts([480, 480, 510], doctor=["A", "B", "A"])
        out, lost = oo.assign_appointments(a, {"A": [480, 510], "B": [480, 510]}, {"A": 2, "B": 1})
        self.assertEqual(lost, [])
        self.assertFalse(out.duplicated(["doctor_id", "minute"]).any())
        self.assertEqual(out.set_index("appointment_id").loc["X00", "minute"], 480)
        self.assertEqual(out["doctor_id"].value_counts().to_dict(), {"A": 2, "B": 1})

    def test_overflow_drops_last_booked(self):
        a = appts([480, 480, 480], booked=["2025-11-01", "2025-11-03", "2025-11-02"])
        out, lost = oo.assign_appointments(a, {"A": [480, 510]})
        self.assertEqual(lost, ["X01"])
        self.assertEqual(sorted(out["minute"]), [480, 510])

    def test_invalid_quotas_raise(self):
        with self.assertRaises(ValueError):
            oo.assign_appointments(appts([480]), {"A": [480]}, {"A": 2})


# ---------------------------------------------------------------------------- capacity-gap rules
class TestClassification(unittest.TestCase):
    def test_rules(self):
        got = oo.classify_capacity([0, 10, 10, 32, 20], [3, 12, 8, 10, 10], [5, 14, 11, 12, 15], [16, 10, 10, 16, 16])
        self.assertEqual(list(got), ["no_roster_but_demand_forecast", "likely_shortage", "shortage_risk",
                                     "releasable_surplus", "adequate"])


# ---------------------------------------------------------------------------- missing / bad forecasts
class TestForecastInputs(unittest.TestCase):
    def _write(self, folder, frame):
        for n in oo.FORECAST_FILES:
            frame.to_csv(Path(folder) / n, index=False)

    def _frame(self):
        return pd.DataFrame([{"model": oo.FORECAST_MODEL, "series_id": "ALL", "series_level": "total",
                              "origin_date": "2025-11-30", "target_date": "2025-12-01", "horizon": 1, "actual": 5,
                              "forecast": 4.0, "forced_zero": False, "lower_80": 3, "upper_80": 5, "lower_95": 2,
                              "upper_95": 6}])

    def test_missing_files_raise(self):
        with tempfile.TemporaryDirectory() as t, self.assertRaises(FileNotFoundError):
            oo.load_forecasts(Path(t))

    def test_missing_values_raise(self):
        with tempfile.TemporaryDirectory() as t:
            f = self._frame()
            f.loc[0, "upper_95"] = np.nan
            self._write(t, f)
            with self.assertRaises(ValueError):
                oo.load_forecasts(Path(t))

    def test_wrong_schema_raises(self):
        with tempfile.TemporaryDirectory() as t:
            self._write(t, self._frame().drop(columns=["upper_95"]))
            with self.assertRaises(ValueError):
                oo.load_forecasts(Path(t))

    def test_non_sunday_origins_are_ignored(self):
        with tempfile.TemporaryDirectory() as t:
            f = pd.concat([self._frame(), self._frame().assign(origin_date="2025-11-29", target_date="2025-12-02")])
            for n in oo.FORECAST_FILES:
                f.iloc[[0, 1]].to_csv(Path(t) / n, index=False)
            with self.assertRaises(ValueError):                 # same Sunday forecast twice -> duplicate
                oo.load_forecasts(Path(t))
            f.iloc[[1]].to_csv(Path(t) / oo.FORECAST_FILES[1], index=False)
            self.assertEqual(len(oo.load_forecasts(Path(t))), 1)


# ---------------------------------------------------------------------------- waiting-time simulation
class TestSimulation(unittest.TestCase):
    def setUp(self):
        self.inp = SimpleNamespace(
            departments=pd.DataFrame({"department_id": ["DEP"], "standard_duration_min": [40]}),
            doctor_days=pd.DataFrame({"doctor_id": ["A"], "date": [D[0]], "close_minute": [540]}))
        self.a = pd.DataFrame({"appointment_id": ["P1", "P2"], "doctor_id": "A", "date": D[0], "minute": [480, 510],
                               "status": "Completed", "department_id": "DEP"})
        self.draws = oo.make_draws(self.a["appointment_id"], n_rep=2)
        self.det = {"arrival_mean": 0, "arrival_sd": 0, "duration_sd": 0, "buffer_min": 5, "buffer_max": 5}

    def test_hand_computed_queue(self):
        w, o = oo.simulate_waits(self.a, self.inp, self.draws[0], self.det)
        # P1: arrives 480, served 480-520; doctor free at 525. P2 arrives 510 -> waits 15, ends 565 (close 540)
        self.assertEqual(w.set_index("appointment_id")["simulated_wait"].to_dict(), {"P1": 0, "P2": 15})
        self.assertEqual(o["overrun"].iloc[0], 25)

    def test_common_random_numbers_and_reproducibility(self):
        w1, _ = oo.simulate_waits(self.a, self.inp, self.draws[0])
        w2, _ = oo.simulate_waits(self.a.iloc[::-1], self.inp, oo.make_draws(["P2", "P1"], n_rep=2)[0])
        pd.testing.assert_frame_equal(w1.sort_values("appointment_id").reset_index(drop=True),
                                      w2.sort_values("appointment_id").reset_index(drop=True))

    def test_non_completed_visits_are_not_simulated(self):
        w, _ = oo.simulate_waits(self.a.assign(status=["Completed", "No Show"]), self.inp, self.draws[0], self.det)
        self.assertEqual(list(w["appointment_id"]), ["P1"])


# ---------------------------------------------------------------------------- real data: validator + mutations
class TestRealInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inp = oo.load_inputs()
        cls.week = pd.date_range("2025-12-01", "2025-12-06")
        cls.base = oo.baseline_assignment(cls.inp, cls.week)
        cls.none = cls.base.iloc[:0]

    def check(self, assigned, unserved=None, kept=None):
        return failed(oo.validate_assignment(assigned, self.none if unserved is None else unserved, kept, self.inp,
                                             self.week, "t"))

    def test_input_facts_hold(self):
        self.assertEqual(failed(oo.input_checks(self.inp)), [])

    def test_baseline_is_valid(self):
        self.assertEqual(self.check(self.base), [])

    def test_mutation_double_booking_is_caught(self):
        m = self.base.copy()
        i, j = m.index[m["doctor_id"] == m["doctor_id"].iloc[0]][:2]
        m.loc[j, ["date", "minute"]] = m.loc[i, ["date", "minute"]].to_numpy()
        self.assertIn("no slot is double-booked", self.check(m))

    def test_mutation_wrong_clinic_is_caught(self):
        m = self.base.copy()
        other = self.inp.doctors.loc[self.inp.doctors["department_id"] != m["department_id"].iloc[0], "doctor_id"].iloc[0]
        m.loc[m.index[0], "doctor_id"] = other
        self.assertIn("every appointment stays with a doctor of its own branch and department", self.check(m))

    def test_mutation_off_roster_slot_is_caught(self):
        m = self.base.copy()
        m.loc[m.index[0], "minute"] = 7 * 60                    # 07:00, before any rostered slot
        self.assertIn("every assignment uses a rostered slot of that doctor", self.check(m))

    def test_mutation_sunday_is_caught(self):
        m = self.base.copy()
        m.loc[m.index[0], "date"] = pd.Timestamp("2025-12-07")
        f = self.check(m)
        self.assertIn("no appointment on a Sunday or public holiday", f)

    def test_mutation_lost_appointment_is_caught(self):
        self.assertIn("every actual appointment is either assigned once or reported unserved",
                      self.check(self.base.iloc[1:]))

    def test_mutation_unrostered_doctor_day_is_caught(self):
        week = oo.run_roster_scenario(self.inp, "upper_95", "test")[0]
        plan = week[week["date"].isin(self.week)].copy()
        assigned, unserved = oo.realise(self.inp, plan, self.week)
        self.assertEqual(self.check(assigned, unserved, plan), [])
        dropped = plan[(plan["keep"] == 1)].index[0]
        mut = plan.copy()
        mut.loc[dropped, "keep"] = 0                            # validator must notice bookings on a released day
        self.assertIn("only kept doctor-days receive appointments", self.check(assigned, unserved, mut))
        mut2 = plan.copy()
        mut2.loc[dropped, "K"] = mut2.loc[dropped, "K"] + 5     # claims more slots than rostered
        self.assertIn("kept doctor-days are real roster entries with their rostered slot count",
                      self.check(assigned, unserved, mut2))

    def test_plan_mutations_are_caught(self):
        plan, day, st = oo.run_roster_scenario(self.inp, "upper_95", "test")
        self.assertTrue((st["status"] == "optimal").all())
        self.assertEqual(failed(oo.validate_plan(plan, day, self.inp, "t")), [])
        over = plan.copy()
        over.loc[over.index[0], "planned"] = over.loc[over.index[0], "K"] + 1
        self.assertIn("planned appointments <= slots of kept doctor-days", failed(oo.validate_plan(over, day, self.inp, "t")))
        bad = day.copy()
        bad.loc[bad.index[0], "unserved_planned"] += 1
        self.assertIn("planned + extra + unserved = planning demand (unserved computed correctly)",
                      failed(oo.validate_plan(plan, bad, self.inp, "t")))

    def test_roster_scenario_is_reproducible(self):
        a = oo.run_roster_scenario(self.inp, "upper_95", "validation")[0]
        b = oo.run_roster_scenario(self.inp, "upper_95", "validation")[0]
        pd.testing.assert_frame_equal(a, b)

    def test_balancing_on_real_clinics_respects_daily_bounds(self):
        days = sorted(self.inp.forecasts.loc[self.inp.forecasts["period"] == "test", "target_date"].unique())
        a, st = oo.run_balancing(self.inp, days)
        self.assertTrue((st["status"] == "optimal").all() and st["priorities_preserved"].all())
        self.assertEqual(st["clinic_id"].nunique(), 13)                  # every multi-doctor clinic
        self.assertTrue((a["allocated"] >= np.floor(a["target_daily"] + 1e-9)).all())
        self.assertTrue((a["allocated"] <= np.ceil(a["target_daily"] - 1e-9)).all())
        self.assertTrue((a["allocated"] <= a["K"]).all())

    def test_respacing_keeps_patients_and_slots(self):
        r = oo.respace(self.base, self.inp)
        self.assertEqual(self.check(r), [])
        self.assertEqual(sorted(r["appointment_id"]), sorted(self.base["appointment_id"]))


# ---------------------------------------------------------------------------- saved outputs (if the pipeline ran)
@unittest.skipUnless((oo.REPORT_DIR / "constraint_validation.json").exists(), "run the pipeline first")
class TestSavedOutputs(unittest.TestCase):
    def test_all_pipeline_checks_passed(self):
        checks = json.loads((oo.REPORT_DIR / "constraint_validation.json").read_text())
        self.assertEqual([c["check"] for c in checks if not c["passed"]], [])

    def test_frozen_policy_is_upper_95(self):
        cfg = json.loads((oo.CONFIG_DIR / "config_metadata.json").read_text())
        self.assertEqual(cfg["frozen_selection"]["policy"], "upper_95")
        self.assertIn("SYNTHETIC", cfg["data_note"])


if __name__ == "__main__":
    unittest.main()
