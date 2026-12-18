# Module 4 – No-Show Prediction

**Project:** MedInsight Analytics – Healthcare Appointment Optimization & Hospital Operations Intelligence
**Code:** `src/noshow_model.py` · **Notebook:** `notebooks/04_noshow_prediction.ipynb`
**Artifacts:** `models/noshow/` · **Reports:** `reports/noshow/` (charts in `reports/noshow/figures/`)

> ⚠️ **Synthetic data.** Every number in this document comes from the Module 1 simulation of a hypothetical Sri Lankan hospital network. It does **not** describe the performance of any real hospital or any real no-show model. What the models can learn is limited by the patterns the simulation contains.

---

## 1. Problem definition

| Item | Definition |
|---|---|
| Question | When an appointment is booked, how likely is it that the patient will not attend? |
| Target | `no_show`: 1 = No Show, 0 = Completed |
| Excluded outcome | Cancelled appointments (removed in Module 3). The patient gives notice and the slot can be reused, so this is a different problem. |
| Unit | One booked appointment |
| Data | Module 3 files `noshow_train.csv` (66,331), `noshow_validation.csv` (14,114), `noshow_test.csv` (14,164) |
| No-show rate | 8.19% train · 8.20% validation · 7.99% test |

## 2. Prediction timing

Predictions are made **on the booking date**. A feature is allowed only if its value is known when the booking is made. Patient history therefore counts only appointments dated *before* the booking date (built and tested in Module 3).

## 3. Features

### Used (24, the Module 3 "recommended" set)

| Type | Features |
|---|---|
| Numeric (12) | `lead_time_days`, `appointment_hour`, `age`, `doctor_years_experience`, `days_since_registration`, `prev_appointment_count`, `prev_completed_count`, `prev_no_show_count`, `prev_cancellation_count`, `prev_no_show_rate`, `prev_cancellation_rate`, `days_since_last_appointment` |
| Categorical (8) | `appointment_weekday`, `age_group`, `gender`, `insurance_type`, `branch_id`, `department_id`, `visit_reason`, `doctor_id` |
| Binary (4) | `is_first_time_patient`, `is_same_day_booking`, `is_saturday`, `booked_at_home_branch` |

### Excluded

| Excluded | Reason |
|---|---|
| Final status and outcome flags; waiting time; consultation start, end and duration; arrival fields | Exist only after the visit, so they reveal the outcome (they are not in the Module 3 split files at all) |
| Payments, satisfaction scores, feedback channel | Created only for completed visits (not in the split files) |
| `sms_reminder_sent` | No timestamp, so it cannot be shown to be known at booking (not in the split files) |
| `appointment_month` | Present but not used: the test months (Nov–Dec) and most validation months never appear in training under a chronological split |
| `observable_history_days` | Present but not used: it grows with calendar time and encodes the split, not patient behaviour |
| `appointment_id`, `patient_id`, `appointment_date`, `booked_date` | Identifiers and time keys. A patient ID would let the model memorise individuals |

No justification was found for using the two "caution" features, so both are excluded. `src/noshow_model.py` checks the feature list against the Module 3 leakage list at every run.

## 4. Models evaluated

Every candidate is a scikit-learn `Pipeline`: **preprocessing → classifier**. Preprocessing is `m3.build_preprocessor()`: median imputation and standard scaling for numeric features, one-hot encoding for categorical features (unseen categories ignored), and binary features passed through. Because preprocessing sits inside the pipeline, it is fitted **only on the training rows** each model is fitted on.

| Family | Configurations |
|---|---|
| Baseline – no skill | `DummyClassifier(strategy="prior")` |
| Baseline – lead time only | Logistic regression on `lead_time_days` alone |
| Logistic Regression | C ∈ {0.1, 1.0} |
| Decision Tree | depth ∈ {4, 6}, min 200 samples per leaf |
| Random Forest | 300 trees, min 25 samples per leaf, `max_features="sqrt"` |
| Gradient boosting | `HistGradientBoostingClassifier` (300 iterations, learning rate 0.05, 15 leaves) |

**XGBoost.** XGBoost is not part of the project's supported requirements, and the delivered model results were generated without it: it could not load on the development Mac because the system OpenMP runtime was missing. Scikit-learn's histogram gradient boosting, the same algorithm family, is used instead. The optional import fallback remains in `src/noshow_model.py`: if XGBoost is installed separately and loads, the code adds XGBoost candidates automatically, which could change the model comparison and selection.

### Class imbalance (about 1 no-show per 11 completed visits)

Three strategies were compared within each model family:

| Strategy | How |
|---|---|
| none | Plain fitting |
| class_weight | Cost-sensitive learning (`class_weight="balanced"`, or `"balanced_subsample"` for the forest) |
| undersample | All training no-shows plus an equal random sample of completed visits (training data only, seed 42) |

**SMOTE was deliberately not used.** It creates synthetic patients by interpolating between real ones. With one-hot categories (doctor, department, weekday) this produces impossible combinations, and class weighting achieves the same re-balancing without inventing data.

**Result:** re-balancing did not improve ranking (ROC-AUC and PR-AUC were unchanged within noise). It did inflate the predicted probabilities: the mean predicted risk rose from about 8% to about 40–50%, and the Brier score worsened from 0.073 to 0.24. Probabilities from re-balanced models must not be read as real risks without recalibration.

## 5. Evaluation methodology

| Partition | Role |
|---|---|
| Train (1 Jan – 15 Sep 2025) | Exploratory analysis; fitting models and preprocessing |
| Validation (16 Sep – 6 Nov) | Model selection, threshold tuning, explainability, calibration |
| Test (7 Nov – 31 Dec) | Loaded **once**, after the model and threshold were frozen and hashed (`selection_frozen_sha256`) |

**Metrics:**
- **PR-AUC** (primary, because it is informative at 8% prevalence);
- **ROC-AUC**;
- precision, recall, F1 and specificity at the chosen threshold;
- the confusion matrix and classification report;
- the **Brier score** and a calibration curve.

Accuracy is reported but never used for decisions: always predicting "attends" already scores 92%.

**Uncertainty:** bootstrap 95% confidence intervals (1,000 resamples for the overall test metrics, 500 per subgroup).

## 6. Model comparison (validation)

| Model | Val ROC-AUC | Val PR-AUC | Val Brier | Train ROC-AUC |
|---|---|---|---|---|
| Baseline – no skill | 0.500 | 0.082 | 0.0753 | 0.500 |
| **Baseline – lead time only** | **0.594** | **0.148** | 0.0733 | 0.592 |
| Logistic Regression (C=0.1, none) ← **selected** | 0.594 | 0.147 | **0.0734** | 0.608 |
| Logistic Regression (C=1.0, undersample) | 0.594 | 0.148 | 0.2377 | 0.605 |
| Logistic Regression (C=1.0, none) | 0.593 | 0.146 | 0.0734 | 0.608 |
| Random Forest (none) | 0.583 | 0.139 | 0.0737 | **0.914** |
| Gradient boosting (class weight) | 0.581 | 0.137 | 0.2208 | 0.763 |
| Decision Tree (depth 4, none) | 0.593 | 0.129 | 0.0734 | 0.595 |

(All 18 candidates are in `reports/noshow/model_comparison.csv`.)

**What it shows:**
- All models reach ROC-AUC ≈ 0.57–0.60 and PR-AUC ≈ 0.12–0.15, about 1.6–1.8 times the no-show rate.
- The **one-feature lead-time baseline is as good as every full model.**
- Random forest and gradient boosting fit the training data far better (train ROC-AUC 0.74–0.93) but not the validation data, so they learn noise.

The simulation contains very little booking-time signal beyond lead time (Section 9).

## 7. Best model and why

**Selected: Logistic Regression, C = 0.1, no re-balancing** (`models/noshow/noshow_model.joblib`).

**Selection rule (decided before the test set was loaded):**
1. Rank non-baseline candidates by validation PR-AUC.
2. Treat every candidate within **one bootstrap standard error** (SE = 0.0087) of the best as statistically tied: five logistic regressions and the random forest.
3. Among the tied candidates, choose the **lowest validation Brier score** (the best-calibrated probabilities), since staff will act on the probabilities directly.

**Why this is a sensible choice:**
- it ranks as well as anything else;
- its probabilities are calibrated (predicted and observed rates agree across deciles);
- it is the simplest and most explainable family, with a small train–validation gap.

Baselines were excluded from selection by design: they are reference points. The lead-time baseline nonetheless matches the selected model (see Section 13).

## 8. Threshold selection and final test results

**Threshold:** 0.114, the value that maximises F1 on validation, applied unchanged to test.

| Test metric (n = 14,164, 1,132 no-shows) | Value |
|---|---|
| ROC-AUC | **0.594** (95% CI 0.575–0.613) |
| PR-AUC | **0.135** (95% CI 0.123–0.150); prevalence 0.080 |
| Brier score | 0.0721 (no-skill 0.0735) |
| Bookings flagged | 10.7% |
| Precision | 17.9% (2.2 × the 8.0% base rate) |
| Recall | 23.9% |
| F1 | 0.205 |
| Specificity | 90.5% |
| Confusion matrix | TP 271 · FP 1,240 · FN 861 · TN 11,792 |
| Lead-time-only baseline (test) | ROC-AUC 0.597 · PR-AUC 0.134 |

Test results match validation (ROC-AUC 0.594 on both), so there is no sign of overfitting to the validation period.

### The trade-off

| Error | Meaning | Cost |
|---|---|---|
| False negative (missed no-show) | A slot goes unused | Idle clinician time, lost revenue, and another patient who could have been seen |
| False positive (flagged, but attends) | Depends on the action taken | **Low** for a reminder call; **high** for overbooking (two patients in one slot, longer waits) |

Validation alternatives (`threshold_comparison_validation.csv`):

| Rule | Flagged | Precision | Recall |
|---|---|---|---|
| Top 5% risk | 5% | 25% | 15% |
| **Selected (p ≥ 0.114)** | **11%** | **20%** | **26%** |
| Top 20% risk | 20% | 14% | 35% |
| Top 40% risk | 40% | 11% | 52% |

Probabilities rarely exceed 0.30. There are no bookings the model is confident about, so a threshold above about 0.35 flags no one.

## 9. Subgroup evaluation

| Test subgroup | n | No-shows | Prevalence | ROC-AUC (95% CI) | Recall | Mean predicted |
|---|---|---|---|---|---|---|
| All | 14,164 | 1,132 | 7.99% | 0.594 (0.575–0.612) | 23.9% | 8.40% |
| **First-time** | **722** | **82** | **11.36%** | **0.562 (0.492–0.634)** | 28.0% | 8.81% |
| Returning | 13,442 | 1,050 | 7.81% | 0.598 (0.579–0.616) | 23.6% | 8.38% |

- **First-time patients (cold start):** the confidence interval **includes 0.5**, so there is **no evidence the model ranks first-time patients better than chance**. Their actual no-show rate in the test period (11.4%) is above the model's average prediction for them (8.8%), so their risk is **under-estimated**. The model learned in a period dominated by first-time patients (34% of training rows, falling to 5% in test), and for them only lead time and demographics are available. On validation the first-time interval (0.516–0.660) just excludes 0.5; with only 74–82 no-shows per split, the estimate is too uncertain either way.
- **Returning patients** drive the overall result (95% of test bookings).
- **Branches** (test ROC-AUC 0.58–0.60) and **departments** (0.57–0.61) all have overlapping intervals. There is no evidence that the model fails in any one of them, but small departments (≈ 1,000 bookings, ≈ 80 no-shows) have wide intervals, so equal performance cannot be claimed either. Full tables, including age group and weekday, are in `subgroup_evaluation.csv`.

**The model must not be described as equally effective for all patient groups.**

## 10. Explainability

Methods (all on validation data; SHAP is not a project dependency):
- **Permutation importance:** drop in ROC-AUC and PR-AUC when one original feature is shuffled;
- **Logistic regression coefficients:** standardised log-odds;
- **Partial dependence:** average predicted probability as one feature varies.

| Feature | ROC-AUC drop when shuffled |
|---|---|
| `lead_time_days` | **0.105** |
| `appointment_weekday` | 0.006 |
| `visit_reason` | 0.005 |
| `age` | 0.003 |
| all others | ≤ 0.002 (several slightly negative) |

**Does the model rely on sensible information?**
- **Mostly yes.** Risk rises steadily with lead time (+1 SD of lead time multiplies the odds by 1.63), matching the EDA.
- **Monday** and **age 75+** add a little, consistent with the training data (Monday 8.9% vs 6.9% on Saturday; age 75+ 9.6% vs about 8% for other ages).
- **Some weights are noise.** The model gives coefficients of up to ±0.2 to individual **doctors** and **visit reasons**. The simulation gives neither any effect on attendance, and `doctor_id` has *negative* permutation importance. These are fitted noise, and regularisation (C = 0.1) keeps them small. A future iteration should consider dropping them, confirmed on validation data only.
- **History features contribute nothing.** In training data, patients who missed earlier appointments are not more likely to miss again (no-show rate 7.2–8.0% across history bands), because the simulation's patient-level attendance tendency has only a small effect. **This must not be generalised.** In real clinics, prior no-shows are usually a strong predictor.

**Not causal.** Predictions describe associations in this data. Long-lead bookings are missed more often, but that does not show that shortening lead times would *prevent* no-shows. A doctor coefficient does not mean the doctor causes missed visits. Any intervention should be tested against a control group before effects are claimed.

## 11. Business interpretation and recommendations (to be validated on real data)

1. **Use the score to prioritise low-cost contacts.** Calling or messaging the riskiest ~10% of bookings reaches about a quarter of eventual no-shows, at roughly twice the hit rate of random calling. Set the threshold to the size of the calling team (the "top k%" rows in the threshold table).
2. **Do not use it to overbook individual slots.** About four in five flagged patients still attend. Overbooking should be planned at session level, using expected no-show counts (the probabilities are calibrated, so they can be summed across a session).
3. **Focus on long-lead bookings.** Lead time is the dominant signal. A simple rule, "confirm bookings made more than 30 days ahead", captures most of the model's value and is easy to explain to staff.
4. **Treat first-time patients separately.** The model cannot be shown to work for them, so use a default policy (for example, a standard reminder for every first-time booking) instead of the score.
5. **Measure reminder impact properly.** Reminder timing is not recorded today. Logging when reminders are sent would allow them to be used as a feature, and to be evaluated, with a clear prediction time.
6. **Retrain and recheck as history accumulates.** History features need time to become informative, and the first-time share changes over time. Re-evaluate subgroups at every retrain.

## 12. Validation performed

All checks are in `reports/noshow/validation_checks.json` (25/25 passed). The notebook adds independent re-checks.

| Area | Check |
|---|---|
| Leakage | Features exactly match the Module 3 recommended set; no leakage, caution, ID or date columns; no post-appointment column names |
| Leakage | Selected configuration retrained on **shuffled** training labels scores ROC-AUC ≈ 0.5 on validation |
| Preprocessing | Fitted imputer medians and scaler means equal the **training** statistics and differ from validation statistics; one-hot categories come only from training rows |
| Chronology | Train < validation < test dates; no shared appointment IDs |
| Test discipline | Selection and threshold hashed before the test file is loaded; test scored once |
| Reproducibility | Refitting the selected model reproduces validation predictions exactly. A full CLI run and a full notebook run produce **byte-identical** reports and model files |
| Serialization | The reloaded `noshow_model.joblib` reproduces test probabilities exactly; `predict_noshow()` flags match the saved threshold |
| Subgroups | First-time + returning (and branch, department) counts add up to the test set; the overall subgroup row equals the headline metrics; first-time/returning metrics independently recomputed in the notebook |
| Inputs | Module 3 output files and raw data unchanged (SHA-256) |

## 13. Limitations

1. **Synthetic data.** Performance reflects Module 1's assumptions, not real patients or hospitals.
2. **Weak booking-time signal.** In the simulation the strongest drivers of no-shows are hidden patient tendency (weak), the SMS reminder (excluded: no timing), lead time, Monday and age 75+. With only these available at booking, ROC-AUC near 0.6 is the realistic ceiling here. It is not a failure of the models.
3. **No gain over a lead-time rule.** The full model does not beat the one-feature baseline on validation or test. The selection was kept as defined in advance rather than changed after seeing test results.
4. **Cold start.** Performance for first-time patients is not distinguishable from chance, and their risk is under-estimated.
5. **Single year, chronological drift.** The share of first-time patients falls sharply over the year, and monthly or yearly seasonality cannot be learned.
6. **XGBoost not evaluated.** It needs the macOS OpenMP runtime; histogram gradient boosting stands in for it.
7. **Fitted noise in some coefficients** (doctor, visit reason). They are small, but present.

## 14. Artifacts

| Path | Content |
|---|---|
| `models/noshow/noshow_model.joblib` | Full fitted pipeline (preprocessing + logistic regression) |
| `models/noshow/preprocessor.joblib` | The fitted preprocessing step on its own |
| `models/noshow/model_metadata.json` | Features, excluded features with reasons, threshold, selection rule, data periods, seed, library versions, input file hashes |
| `reports/noshow/model_comparison.csv` | All 18 candidates on train and validation |
| `reports/noshow/threshold_comparison_{validation,test}.csv` | Metrics at fixed thresholds and at top-k% rules |
| `reports/noshow/classification_report_{validation,test}.csv` | Per-class precision, recall and F1 |
| `reports/noshow/confusion_matrix_{validation,test}.csv` | At the selected threshold |
| `reports/noshow/subgroup_evaluation.csv` | Patient type, branch, department, age group and weekday, with bootstrap CIs (validation and test) |
| `reports/noshow/feature_importance_permutation.csv`, `logistic_regression_coefficients.csv`, `partial_dependence.csv`, `calibration_validation.csv` | Explainability and calibration |
| `reports/noshow/final_test_metrics.json` | Frozen selection, validation and test metrics with CIs, baselines, model hashes |
| `reports/noshow/validation_checks.json` | All automated checks |
| `reports/noshow/figures/` | 10 charts from the notebook |

**Usage:**
```python
import sys; sys.path.insert(0, "src")
import noshow_model as nm
scores = nm.predict_noshow(bookings_df)   # needs the 24 feature columns; returns probability + flag
```

**Re-run:** `venv/bin/python src/noshow_model.py` (about 2 minutes), or execute `notebooks/04_noshow_prediction.ipynb`. Both produce identical artifacts.
