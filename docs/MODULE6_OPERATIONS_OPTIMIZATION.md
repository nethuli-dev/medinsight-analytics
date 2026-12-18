# Module 6 – Hospital Operations Optimisation

> ⚠️ **Synthetic data, simulated decisions.** All inputs come from the Module 1 simulation of a hypothetical Sri Lanka-inspired hospital network (2025, seed 42).
> - Every result in this module is a **decision-support estimate for that simulation**. None of it is measured hospital performance.
> - Waiting times are **simulated** with the same rules that generated the synthetic data. Nothing here claims that real patients would wait less.

| | |
|---|---|
| Code | `src/operations_optimization.py` (all logic; `python src/operations_optimization.py`) |
| Notebook | `notebooks/06_operations_optimization.ipynb` (explanatory; calls the same `run()`) |
| Tests | `tests/test_operations_optimization.py` (39 unit, edge-case and mutation tests) |
| Outputs | `reports/optimization/` (30 CSV/JSON files + 9 charts in `figures/`) |
| Configuration | `models/optimization/config_metadata.json` (frozen policy, rules, seeds, input hashes) |
| Solver | `scipy.optimize.milp` (HiGHS), SciPy 1.18.1; no extra packages installed |

---

## 1. Business problem

Rosters are published in whole **doctor-days**. One doctor-day has 16 thirty-minute slots on a weekday (08:00–15:30) and 10 on a Saturday (08:00–12:30). The module asks:

1. How much rostered capacity is used, by whom, and when? (**S1 baseline**)
2. Where will forecast demand exceed, or fall well short of, rostered capacity in the coming week? (**capacity-gap engine**)
3. Which rostered doctor-days are actually needed to serve forecast demand? (**S2 demand-aware roster**)
4. Can bookings be shared more fairly between doctors of the same clinic? (**S3 workload balancing**)
5. How robust is the roster to demand shocks, and how much extra capacity would they need? (**S4**, hypothetical)
6. Would spreading bookings across the day shorten queues? (**S5**, hypothetical)

**S6 (cross-branch pooling) is excluded.**
- In the data every doctor works in exactly one branch and one department, all year.
- No data says whether patients would travel to another branch, or how long that would take.
- Pooling would therefore rest entirely on invented assumptions.

## 2. Data sources (read-only)

| Input | Used for |
|---|---|
| `data/raw/synthetic/doctor_schedules.csv` (218,624 slots) | **Capacity**: one row per bookable slot (doctor, date, minute) |
| `data/raw/synthetic/appointments.csv` (100,000) | **Actual demand** and outcomes: every booking occupies one rostered slot |
| `data/raw/synthetic/doctors.csv`, `departments.csv`, `branches.csv` | Doctor → branch/department; standard consultation duration |
| `reports/forecasting/forecasts_fallback_{validation,test}.csv` (Module 5) | **Forecast demand** with 80% / 95% intervals |

**Why the Module 5 *fallback* forecast and not the selected one:**
- The selected model, `roster_utilisation_4w`, uses the roster itself: its forecast is capped at the rostered slots. Comparing it with capacity would be circular.
- The fallback, `weekday_historical_average`, uses only past demand and the calendar.
- Only **Sunday origins** are used. They forecast Monday–Saturday at horizons 1–6, which is a realistic weekly planning cadence.

Input SHA-256 hashes are recorded before the run, re-checked after it, and stored in `config_metadata.json`. The raw data and the Module 1–5 files were also hash-compared against a snapshot taken before Module 6: **nothing changed**.

Facts the optimisation relies on are re-verified from the raw files on every run:
- every slot is at the doctor's own branch and department;
- no doctor has two slots at the same time;
- there are no Sunday slots;
- every appointment sits on a rostered slot;
- no slot holds two appointments;
- the forecasts cover all 32 clinics on every planning day.

## 3. Definitions kept apart

| Measure | Definition |
|---|---|
| Scheduled capacity | Rostered slots |
| Booked | Completed + No Show + Cancelled (slots reserved) |
| Completed (attended) | Visits that took place; the only patients in the waiting queue |
| Unused slots | Capacity − booked |
| Booked utilisation | Booked / capacity |
| Attended utilisation | Completed / capacity |
| Unserved | An actual booking that finds no free slot in the kept capacity of its clinic that day |

## 4. S1 baseline (full year, synthetic)

- **Network totals:** 218,624 rostered slots; 100,000 booked (**45.7%**); 86,887 completed (**39.7%**); 118,624 unused.
- **By branch:** booked utilisation ranges from 34.9% (BR04) to 51.6% (BR01).
- **By department:** it ranges from 31.4% (DEP07) to 54.1% (DEP02).
- **By doctor:** it ranges from about 22% to 69%. Inside multi-doctor clinics, doctors are already within about 4% of their clinic's average. The spread is mostly *between* clinics.
- **Peaks:**
  - Weekday 08:00–09:59 slots are about 55–61% booked.
  - Afternoons are about 35–40% booked.
  - Saturdays are about 32–42% booked, with no afternoon roster.
- **Overtime:** about 16.7% of doctor-days finish after the roster closing time (observed synthetic data).
- **Outcomes:** no-shows are about 7.7% and cancellations about 5.4% of bookings, roughly flat across branches and departments.

Reports:
- `baseline_capacity_by_{branch,clinic}.csv`, `department_utilisation.csv`, `doctor_workload_baseline.csv`
- `peak_periods_weekday_hour.csv`, `peak_days.csv`, `baseline_network_daily.csv`
- `demand_to_capacity_distribution_by_clinic.csv`, `status_patterns.csv`

## 5. Capacity-gap engine

Every series-day, at all four Module 5 hierarchy levels, gets one condition. The rules are checked in order:

| Condition | Rule |
|---|---|
| `no_roster_but_demand_forecast` | Capacity = 0 and point forecast > 0 |
| `likely_shortage` | Point forecast > capacity |
| `shortage_risk` | Upper-95 > capacity |
| `releasable_surplus` | Capacity − ⌈upper-95⌉ ≥ one doctor-day of slots (16 weekday / 10 Saturday) |
| `adequate` | Otherwise |

The surplus threshold is **one doctor-day**, because that is the smallest unit of capacity a roster can release. No arbitrary percentage is used.

**Results at clinic level:**
- 91% of clinic-days are adequate;
- 4.6% have a releasable surplus;
- 1.4% are a shortage risk;
- 0.1% are a likely shortage;
- 3.0% have no roster but some forecast demand.

**All shortage and no-roster cases are Saturdays.** Some single-doctor clinics have no doctor on some Saturdays (Module 1 skipped about 30% of Saturdays), and the weekday-average forecast still expects bookings there. No actual booking exceeded capacity on those days.

At network level, capacity is about **2× the upper-95 forecast at every horizon** (`capacity_by_forecast_horizon.csv`).

Reports: `capacity_gap.csv`, `capacity_gap_summary.csv`, `capacity_by_forecast_horizon.csv`.

## 6. Optimisation models

### 6.1 Lexicographic optimisation (why no weights)

The objectives are ranked and solved **one at a time**:
1. Solve objective 1.
2. Add the constraint "objective 1 ≤ its optimum (+ tolerance 1e-6 relative)".
3. Solve objective 2, and so on.

A weighted sum would need arbitrary prices, such as "one unserved patient = 30 idle slots". The lexicographic order states the priority openly instead.

After the last stage, the final solution is re-checked against **every** earlier optimum (`priorities_preserved`). Every model in every scenario passed.

### 6.2 S2 — demand-aware roster (one MILP per clinic per planning week)

| | |
|---|---|
| Variables | y_j ∈ {0,1}: keep rostered doctor-day j. x_j ∈ {0,…,K_j}: appointments planned on it. u_t ≥ 0: unserved demand on day t (integer). e_t ≥ 0: hypothetical extra slots (S4 only). W: busiest doctor's weekly load. |
| Constraints | x_j ≤ K_j·y_j (capacity; one booking per slot, so no double booking).<br>Σ x_j + e_t + u_t = D_t.<br>Σ_j(t) y_j ≥ 1 on days the clinic is rostered (minimum coverage).<br>Σ_t x_ij ≤ W. |
| Objectives (in order) | 1. min Σ u → 2. (S4 only) min Σ e → 3. min Σ K_j·y_j (slots kept) → 4. min W |
| Planning demand | D_t = ⌈point⌉, ⌈upper-80⌉ or ⌈upper-95⌉ for the clinic and day |

**Eligibility holds by construction.** Only the clinic's **own rostered doctor-days** are variables, so a doctor can never be:
- assigned outside their branch or specialisation;
- assigned on a day they are not rostered;
- assigned on a Sunday or holiday.

The plan is then applied to the **actual** bookings (`realise`):
- each appointment keeps its doctor and time if they are still available;
- otherwise it moves to the same time with a colleague in the same clinic;
- otherwise it moves to the nearest free slot;
- if a clinic-day's actual bookings exceed the kept slots, the **latest-booked** bookings are counted as unserved. They are the ones that would not have found a slot.

Status is unchanged: a no-show stays a no-show.

### 6.3 S3 — within-clinic workload balancing (one MILP per multi-doctor clinic)

Doctors and bookings are unchanged. Only *which doctor* sees each patient can change. For each day t, with B_t clinic bookings and K_it slots per doctor:

- Daily fair share: τ_it = B_t × K_it / Σ_j K_jt. Period target: **T_i = Σ_t τ_it**. This is the approved rule T_i = B × K_i / ΣK_j, applied each day.
- Integer allocation x_it ∈ [⌊τ_it⌋, ⌈τ_it⌉], x_it ≤ K_it, Σ_i x_it = B_t.
- Objectives: 1. min Σ_i |L_i − T_i| → 2. min max_i |L_i − T_i|, where L_i = Σ_t x_it.

Concrete appointments are then reassigned. The original doctor is kept while it still has quota.

Results:
- all 13 multi-doctor clinics (30 doctors) are balanced;
- every doctor ends **within one booking of T_i** (the baseline is up to ±32 over the eight test weeks);
- realised bookings equal the allocation for every doctor-day.

Single-doctor clinics are left unchanged.

### 6.4 S4 — demand shock and hypothetical extra capacity

Planning demand (upper-95) × {0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.5, 2.0, 2.5} on the 8 test weeks, in three variants:
- **Roster only:** unserved demand allowed and minimised.
- **Must serve all:** u = 0. A clinic-week that cannot comply returns the explicit status **`infeasible`**, with no allocation.
- **Roster + extra:** hypothetical extra slots e ≥ 0. Order: min unserved → min extra → min kept.

Shortages are split into **rostered** and **unrostered** days. An unrostered Saturday is a roster-coverage question, not a lack of slots.

### 6.5 S5 — respacing (hypothetical)

Each doctor-day keeps the same patients in the same order. They are spread evenly over that doctor's slots: patient j of n goes to slot ⌊j·K/n⌋.

This assumes patients would accept the new times, which the data cannot test. **It is a what-if.**

## 7. Planning policies and the frozen decision (validation period)

Validation targets run 2025-09-15 → 2025-11-07: 8 weeks, 33,900 slots, 15,623 actual bookings.

| Policy | Slots released | Doctor-days released | Actual bookings unserved | Booked util. | Busiest doctor | Sim. mean wait |
|---|---|---|---|---|---|---|
| Baseline | 0 | 0 | 0 | 46.1% | 67.6% | 4.32 min |
| Point | 6,756 (19.9%) | 444 | **100** | 57.2% | 87.3% | 7.26 min |
| Upper-80 | 2,692 (7.9%) | 184 | 9 | 50.0% | 81.2% | 5.14 min |
| **Upper-95** | 980 (2.9%) | 71 | **0** | 47.5% | 74.5% | 4.65 min |

**Decision:** upper-95 is the default, approved before implementation.
- It was **frozen before any test-period scenario ran**: policy, objective order, coverage rule and the validation table are hashed (SHA-256 in `config_metadata.json`).
- It was not changed after the test results were seen.

**Upper-95 is a conservative planning assumption, not a 95% guarantee.** Module 5 measured 89% coverage of its 95% interval on the test period, and S2 still left 5 test bookings unserved.

## 8. Test-period results (2025-11-08 → 2025-12-31, identical actual demand for every scenario)

14,560 actual bookings and 31,808 rostered slots (2,093 doctor-days).

| Scenario | Slots kept | Released | Unserved | Booked util. | Doctor util. CV | Within-clinic load gap | Moved doctor | Sim. mean wait (range) | Overrun days |
|---|---|---|---|---|---|---|---|---|---|
| S1 baseline | 31,808 | 0 | 0 | 45.8% | 27.2% | 3.9% | 0 | 4.44 (4.25–4.67) | 16.1% |
| S2 roster (upper-95) | 30,946 | 862 (2.7%) | 5 | 47.0% | 30.1% | 2.4% | 1,190 | 4.71 (4.55–4.93) | 16.1% |
| S3 balancing | 31,808 | 0 | 0 | 45.8% | 27.0% | **1.1%** | 755 | 4.55 (4.37–4.79) | 15.5% |
| S5a respaced baseline* | 31,808 | 0 | 0 | 45.8% | 27.2% | 3.9% | 0 | **2.56** (2.46–2.72) | 1.3% |
| S5b respaced S2* | 30,946 | 862 | 5 | 47.0% | 30.1% | 2.4% | 1,190 | **2.55** (2.45–2.70) | 1.2% |

\* Hypothetical. The wait range is the minimum–maximum of 20 replicate means.

**How to read it:**
- **S2** frees 64 doctor-days (2.7% of slots) for other duties.
  - The cost is 5 unserved bookings. All 5 fell on one Saturday clinic-day (BR03 General Medicine, 2025-11-15): 15 actual bookings against an upper-95 forecast of 9.8.
  - Simulated queues are also slightly longer (+0.27 min), because fewer doctor-days carry the same patients.
- **S3** makes workloads fairer but hardly changes waits. Changing who sees a patient does not change *when* patients arrive.
- **S5** has the largest simulated effect on waiting and overtime. Bookings bunch in the morning (Module 1 time weights), and spreading them removes most of the queue. This is the strongest finding of the module, and it depends on an untested behavioural assumption.

### S4 demand shock (test weeks)

| Multiplier | Unserved on rostered days (planned) | Clinic-weeks short on rostered days | Infeasible if all must be served (of 288) | Extra doctor-days needed (rostered days) |
|---|---|---|---|---|
| 0.8 | 5 | 2 | 50 | 0.3 |
| 1.0 | 63 | 28 | 76 | 3.9 |
| 1.2 | 243 | 71 | 114 | 15.2 |
| 1.3 | 620 | 105 | 143 | 38.8 |
| 1.5 | 2,318 | 138 | 168 | 144.9 |
| 2.0 | 10,265 | 246 | 260 | 641.6 |
| 2.5 | 20,304 | 282 | 288 | 1,269.0 |

- The roster absorbs up to about +20% planning demand with fewer than 16 extra doctor-days over 8 weeks.
- Beyond +30% the shortfall grows quickly.
- "Infeasible" is never zero, because of the unrostered Saturdays.

## 9. Waiting-time simulation

### 9.1 Rules

The Module 1 rules (`notebooks/01_data_generation.ipynb`) are re-implemented, vectorised over doctor-days:
- only **Completed** visits are simulated;
- arrival = slot + round(N(4, 13)), clipped to −35…60 minutes;
- duration = round(department standard + N(0, 5)), clipped to 8…65 minutes;
- one doctor per doctor-day starts at 08:00 and sees patients in slot order;
- start = max(arrival, doctor free); wait = start − arrival;
- after each patient there is a turnover buffer of 3–7 minutes (uniform integer).

**Common random numbers:** each appointment keeps the same standard-normal and uniform draws in every scenario. Seeds are `[42, replicate]`, with 20 replicates. A difference between scenarios is therefore caused by the schedule, not by sampling noise.

### 9.2 Validation against the observed synthetic waits (full year, baseline)

| Measure | Observed | Simulated |
|---|---|---|
| Mean wait, all departments | 4.29 min | 4.28 min (4.24–4.35) |
| Overall P90 wait | 17.0 | 17.25 |
| Doctor-days finishing after closing time | 16.7% | 16.5% |

For **every department**, the observed mean wait lies inside the simulated replicate range (`simulator_validation_baseline.csv`).

> **This only shows that the simulator reproduces the generator.** It is a consistency check of the implementation, not evidence about real clinics. Real arrivals, consultation times and interruptions may differ.

### 9.3 Sensitivity

Each assumption was changed one at a time (5 replicates each):
- arrival SD 8 / 18;
- arrival mean 0 / 10;
- duration SD 3 / 8;
- duration −3 / +3 minutes;
- buffer 0–2 / 5–10.

**Results:**
- The S1 mean wait moves between 2.8 and 6.4 minutes.
- **The direction of every comparison never changes:**
  - S2 − S1 is always +0.16 to +0.38 minutes;
  - S5b − S2 is always −1.4 to −2.9 minutes.

The ranking is robust to these assumptions, but the exact minutes are not (`simulation_sensitivity_test.csv`).

## 10. Verification

| Check | Result |
|---|---|
| Pipeline checks (`constraint_validation.json`) | **122 / 122 passed**: input facts, plan and assignment validators for every policy and scenario, lexicographic preservation, S3 bounds, S4 statuses, KPI cross-checks, reproducibility, input hashes |
| Unit tests (`tests/test_operations_optimization.py`) | **39 / 39 passed** (Module 5's 29 tests still pass: 68 / 68 in total) |
| Independent audit (pandas only, no module code) | **86 / 86 passed**: KPIs recomputed from the raw files; all five saved assignment files re-validated; S2 stage-1 and stage-2 optimality confirmed by **brute force on every one of the 1,392 rostered test clinic-days**; S3 targets and rounding; capacity-gap classes; S4 infeasible counts; frozen-policy hash |
| Mutation testing (bugs planted in a copy of the module) | **12 / 12 mutants killed**: capacity constraint, coverage constraint, lexicographic freezing, double booking, unserved ordering, rounding, S3 floor bound, rule order, turnover buffer, two validator checks, unauthorised extra capacity |
| Script vs notebook | All 30 report/config files are **byte-identical** |
| Reproducibility | Two script runs and two notebook runs are byte-identical, including the 9 charts |
| Raw data and Modules 1–5 | SHA-256 identical to the pre-Module-6 snapshot (168 files) |

**The independent validator re-reads the raw schedule and appointments. It confirms, for every saved allocation:**
- the slot exists for that doctor;
- the doctor belongs to the appointment's branch and department;
- no slot is double-booked;
- the date is unchanged and is neither a Sunday nor a holiday;
- no doctor-day exceeds its slots (its working hours);
- every actual appointment is assigned exactly once or reported unserved;
- only kept doctor-days are used;
- released capacity is between 0 and the rostered capacity.

**The edge cases tested are:**
- zero demand;
- no capacity;
- demand above capacity;
- doctors not rostered on a day (ineligible);
- missing forecast files, missing forecast values and a wrong forecast schema;
- infeasible must-serve models.

## 11. Assumptions and limitations

- **Everything is synthetic:** the morning peak, one-clinic doctors, Saturday skips, the queue rules and the stable no-show rate were all generated in Module 1.
- **Releasing a doctor-day** is a recommendation to redeploy that doctor. The data cannot say what the doctor would do instead, or whether it saves money.
- **Moving appointments:** S2 moves about 1,200 bookings and S3 about 750 to a colleague in the same clinic. Patient preference for their own doctor is not modelled. No-shows and cancellations are assumed to follow the patient.
- **Coverage:** keeping at least one doctor on every originally rostered clinic-day is a design choice (patients are not turned away by a closed clinic). Without it, S2 would release more.
- **Weekly planning** uses Sunday forecasts only. Re-planning mid-week (horizons 1–2) could release more capacity, but was not modelled.
- **S5:** respacing assumes patients accept the new times and arrive with the same punctuality.
- **Forecast bound:** the upper-95 bound is not a guarantee (see §7).
- **S4 multiplies a forecast bound.** It is a stress test, not a demand prediction.
- **S6 is excluded** (see §1).

## 12. How to run

```bash
source venv/bin/activate
python src/operations_optimization.py                       # about 2 minutes; writes reports/optimization and models/optimization
python -m unittest tests.test_operations_optimization -v    # about 20 seconds
cd notebooks && jupyter nbconvert --to notebook --execute --inplace 06_operations_optimization.ipynb
```

The script and the notebook produce identical report files. Module 5 outputs (`reports/forecasting/forecasts_fallback_*.csv`) must exist first.

## 13. Output files

| File | Content |
|---|---|
| `baseline_capacity_by_branch.csv`, `baseline_capacity_by_clinic.csv`, `department_utilisation.csv` | S1 capacity, booked, completed, no-show, cancelled, unused, utilisation |
| `doctor_workload_baseline.csv` | Per-doctor annual workload, utilisation, observed mean wait, overrun days |
| `peak_periods_weekday_hour.csv`, `peak_days.csv`, `baseline_network_daily.csv`, `status_patterns.csv` | Peaks and status patterns |
| `demand_to_capacity_distribution_by_clinic.csv` | Distribution of clinic-day booked/slots ratios |
| `capacity_gap.csv`, `capacity_gap_summary.csv`, `capacity_by_forecast_horizon.csv` | Capacity-gap engine |
| `policy_comparison_validation.csv` | Three policies vs the baseline on validation |
| `scenario_comparison_test.csv` | S1, S2, S3, S5a, S5b KPIs on test |
| `allocation_s2_doctor_days_test.csv`, `allocation_s2_clinic_days_test.csv`, `unserved_s2_test.csv` | S2 plan (keep/planned per doctor-day; demand/unserved/capacity per clinic-day) |
| `allocation_s3_balancing_test.csv` | S3 daily targets and integer allocations |
| `assignments_*_test.csv` (5 files) | Slot-level assignment of every actual test appointment per scenario |
| `doctor_workload_scenarios_test.csv` | Per-doctor bookings, slots and utilisation per scenario |
| `demand_shock_s4_test.csv` | S4 results per multiplier |
| `simulator_validation_baseline.csv`, `simulation_sensitivity_test.csv` | Simulator validation and sensitivity |
| `constraint_validation.json`, `final_metrics.json` | All checks; headline metrics |
| `figures/01…09_*.png` | Charts used in the notebook |
