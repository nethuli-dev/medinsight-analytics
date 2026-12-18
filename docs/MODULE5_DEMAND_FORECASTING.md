# Module 5 – Demand Forecasting (1–7 days ahead)

**Project:** MedInsight Analytics – Healthcare Appointment Optimization & Hospital Operations Intelligence

| | |
|---|---|
| Code | `src/demand_forecasting.py` |
| Notebook | `notebooks/05_demand_forecasting.ipynb` |
| Tests | `tests/test_demand_forecasting.py` |
| Models | `models/forecasting/` |
| Reports | `reports/forecasting/` (charts in `reports/forecasting/figures/`) |

> ⚠️ **Synthetic data.** Everything here comes from the Module 1 simulation of a hypothetical Sri Lankan hospital network for 2025. The accuracy figures describe that simulation, not real hospital performance. Real demand has more causes (epidemics, school holidays, referrals, weather) and will be harder to forecast.

---

## 1. Business problem

Managers need to know how many appointments will be scheduled for each of the next 7 days, so they can:
- staff clinics;
- open or close slots;
- plan reception and nursing cover.

Forecasts are needed at four levels: the whole network, each branch, each department and each branch–department clinic.

## 2. Definition of demand

`scheduled_appointments` is the **number of bookings for a date, whatever happened later**. It counts completed, no-show and cancelled bookings. This is the Module 3 definition, unchanged.

| Concept | In this module? |
|---|---|
| Scheduled demand (all bookings for the date) | **Yes, the forecast target** |
| Attendance / completed visits | No (that is scheduled demand minus no-shows and cancellations) |
| No-shows | No (Module 4) |
| Cancellations | No |

## 3. Dataset schema (inspected, not assumed)

The input is `data/processed/module3/demand_forecasting_dataset.csv`, read-only and SHA-256 checked before and after every run.
- **Shape:** 16,425 rows × 27 columns, one row per series and date.
- **Dates:** 365 consecutive days (2025-01-01 → 2025-12-31), stored as `YYYY-MM-DD` strings.

| Level (`series_level`) | Series | `series_id` example | Mean demand per open day |
|---|---|---|---|
| `total` | 1 | `ALL` | 325 |
| `branch` | 4 | `BR01` (Colombo) | 45–149 |
| `department` | 8 | `DEP02` (Cardiology) | 23–78 |
| `branch_department` | 32 | `BR02\|DEP05` | 3–36 |

**Columns used:**
- `series_level`, `series_id`, `series_name`, `date`;
- `scheduled_appointments` (the target);
- `available_slots` (the doctor roster);
- `is_public_holiday`, `day_of_week`;
- `split` (train / validation / test).

**Columns not used:**
- The Module 3 `lag_*` and `rolling_*` columns. Module 3 documented that they are valid only up to 7 days ahead; this module rebuilds every feature relative to the forecast origin instead.
- The month and day-of-year columns. One year of data cannot support annual seasonality.

**Integrity checks on every run:**
- the four levels add up exactly to the network total on every date;
- no duplicate series–date pairs;
- no missing dates;
- counts are non-negative whole numbers.

## 4. Exploratory findings (training period only)

| Finding | Evidence | Operational meaning |
|---|---|---|
| Strong weekly cycle | Mon 380, Tue 369, Wed 357, Thu 345, Fri 373, Sat 123 (Sun closed) | Plan by weekday; the weekday is the most important input |
| Stable within a weekday | SD 10–17 (about 3–5%) at network level | Short-term demand is very predictable at the top level |
| No monthly seasonality or trend | Mon–Fri mean 362–372 in every month | Nothing to extrapolate; one year cannot show annual seasonality anyway |
| Holidays | 0 on the day; neighbouring days within a few percent, no catch-up | Every model uses the published holiday calendar to forecast 0 |
| Demand follows the roster | Correlation with `available_slots`: 0.98 (branch), 0.94 (department), 0.91 (clinic) | Next week's roster is a strong, legitimate input **if it is published in time** |
| Saturday "spikes" | Both network spikes (about 163 vs a typical 117) were Saturdays with unusually large rosters | Spikes reflect more doctors working, not more patients asking |
| Small clinics are noisy | Median CV: network 5%, clinic 24% (47% on Saturdays) | Plan staffing at branch or department level; use clinic forecasts as a guide |
| Zero demand | 261 clinic-days with no rostered doctor (known in advance); only 35 clinic-days with a doctor but no bookings | Zeros make MAPE unusable (Section 8) |

## 5. Time-series methodology

| Term | Meaning |
|---|---|
| Origin *t* | The end of day *t*; everything dated ≤ *t* is known |
| Horizon *h* | 1–7 days |
| Target *d* | *t* + *h*; every forecast row stores `origin_date`, `target_date` and `horizon` |
| Strategy | **Direct**: each horizon is forecast from information at the origin, with no feeding back of forecasts |
| Evaluation | **Rolling origin**, one origin per day, all 7 horizons, every series |

| Period | Dates | Role | Models fitted on |
|---|---|---|---|
| Train | 2025-01-01 → 09-13 (256 days) | Fitting, exploration | – |
| Validation | 09-14 → 11-07 (55 days) | Model selection, interval calibration | data ≤ 09-13 |
| Test | 11-08 → 12-31 (54 days) | Final evaluation, once, after selection was frozen | data ≤ 11-07 |

- **No random splitting.** Periods are whole calendar blocks.
- **Inputs during evaluation.** At each validation or test origin, the forecast *inputs* are the demand values observed up to that origin, as in real daily use. Model *parameters* are not re-estimated within a period.
- **Which rows are scored.** A forecast counts toward a period if its **target date** is in that period. Only network operating days are scored. On Sundays and public holidays every model forecasts 0 from the published calendar, which would make all models look artificially good.

### Leakage prevention and proof of availability

| Feature | Source dates for target *d* = *t* + *h* | Known at origin? |
|---|---|---|
| Same-weekday lags 1–4 | *d*−7, *d*−14, *d*−21, *d*−28 | Yes: *d*−7 ≤ *t* because *h* ≤ 7 |
| Mean of last 4 same weekdays | *d*−7 … *d*−28 | Yes |
| Weekday historical mean | all same weekdays ≤ *d*−7 | Yes |
| Last open value, 7-day mean, 28-day scale | *t*, *t*−6…*t*, *t*−27…*t* | Yes |
| Booking rate per slot (4 weeks) | *d*−7 … *d*−28 | Yes |
| Weekday, Sunday, public holiday of *d* | Calendar | Yes: published in advance |
| Roster slots of *d* (roster models only) | Roster | **Assumption**: next week's roster is published by the origin |

How this is enforced and proven:

1. **Horizons above 7 are refused.** `build_origin_features` raises an error for *h* > 7, because the same-weekday lags would then come after the origin.
2. **Future randomisation test.** All demand after an origin is replaced with random numbers. The features at that origin, and the Holt-Winters state, must not change. This runs inside the pipeline at 6 random origins, and in the unit tests.
3. **Mutation test.** In deliberately broken copies of the code (a lag pointing at the target day; a rolling window shifted one day into the future), the unit tests **fail**, so the tests can detect leakage.
4. **Training rows.** Model fitting uses only rows whose target (label) date is ≤ the fit end.
5. **Preprocessing.**
   - Scaling uses each series' own 28-day mean *at the origin*. Nothing is fitted globally on future data.
   - The MASE denominators come from the training period only.
6. **Selection before test.** The model choice was frozen and hashed (`selection_frozen_sha256` in `final_test_metrics.json`) before any test forecast was computed.

## 6. Models and baselines

| Model | Family | Inputs | Fitted parameters / hyperparameters |
|---|---|---|---|
| `naive_last_value` | Baseline | Last open day | none |
| `seasonal_naive` | Baseline | Same weekday last week (two weeks back if that was a holiday) | none |
| `moving_average_7d` | Baseline | Mean of open days in the last 7 days | none |
| `seasonal_moving_average_4w` | Baseline | Mean of the last 4 same weekdays | none |
| `weekday_historical_average` | Baseline | Mean of all past same weekdays (expanding) | none |
| `roster_utilisation_4w` | Baseline + roster | Slots(*d*) × mean(bookings ÷ slots) on the last 4 same weekdays | none |
| `holt_winters` | Exponential smoothing | Own history | Additive level + weekly season, no trend; α and γ per series by least squares (scipy L-BFGS-B); 2-week warm-up; holiday zeros replaced by the value 7 days earlier |
| `random_forest` | ML, one global model | 13 lag and calendar features (scaled) | 200 trees, min 20 samples per leaf, max_features 0.5, seed 42 |
| `gradient_boosting` | ML, one global model | Same | HistGradientBoosting, Poisson loss, learning rate 0.05, 300 iterations, 31 leaves, min 50 samples per leaf, L2 1.0, seed 42 |
| `random_forest_roster`, `gradient_boosting_roster` | ML + roster | The 13 features + target slots, slots vs last week, recent booking rate | as above |

**Shared rules for every model:**
- Forecasts are clipped at 0.
- A known closure forecasts 0.
- Roster models forecast 0 when the clinic has no rostered slots, and never more than the available slots.

**Global ML design.**
- *Global* means one model is trained on all 45 series and 7 horizons together. Demand inputs and the target are divided by each series' recent 28-day mean, so one model can serve a 3-booking clinic and the 325-booking network.
- This gives about 60,000 training rows (about 75,000 for the test refit) instead of 45 tiny series.
- The model uses no series identifier, so it learns *shapes*, not individual series.

**Models considered and not used:**
- **SARIMA:** `statsmodels` could not be installed, because downloads from the package index timed out from this machine. For stationary series with one weekly cycle, additive Holt-Winters covers the same ground (it is closely related to a seasonal ARIMA).
- **XGBoost:** it does not load on this Mac (the system OpenMP library is missing, as in Module 4). Scikit-learn's histogram gradient boosting is the same family.
- **Deep learning and Prophet:** not justified for 365 daily points.

**Assumptions and limitations of each family:**

| Family | Assumes | Limitation |
|---|---|---|
| Naive baselines | The future repeats a recent value | Sensitive to one noisy day |
| Averages | A stable weekly pattern | Would lag a real trend or level shift |
| Holt-Winters | Additive level + weekly season | No trend; one year of data |
| ML | Past relationships between lags and demand hold | Little to learn beyond the weekly pattern here |
| Roster models | The roster for the coming week is known at the origin | Only valid where the roster is published in time; in reality last-minute absences break this |

## 7. Forecast horizons

- **Implemented and validated:** 1–7 days.
- **Accuracy is essentially flat across horizons.** The weekday-based forecast for day *d* uses the same information (*d*−7, *d*−14, …) whatever *h* is, and the ML models change by less than 0.2 percentage points.
- The last-value naive is erratic, at a network WAPE of 17–43%, because it copies whichever weekday happened to be last. At *h* = 7 it becomes the seasonal naive (4.7%).
- **No forecast beyond 7 days is claimed.** The code refuses *h* > 7. Longer horizons would need longer lags, or a validated recursive strategy, plus the roster further ahead.

## 8. Evaluation metrics

| Metric | Formula | Why |
|---|---|---|
| MAE | mean \|forecast − actual\| | Error in bookings, easy to explain |
| RMSE | √mean(error²) | Penalises large misses |
| WAPE | Σ\|error\| ÷ Σactual | Percentage error that stays defined when some days are 0 |
| Bias | Σ(forecast − actual) ÷ Σactual | Systematic over- (+) or under- (−) forecasting |
| MASE | MAE ÷ MAE of the 7-day seasonal naive on the training period (per series) | Scale-free; **< 1 means better than "same as last week"** |

**Why not MAPE.** MAPE divides each error by the actual value:
- It is **undefined when demand is 0**, and the clinics have 35 such open days plus 261 unrostered days in training.
- It **explodes when demand is 1–2**: one booking off is a 50–100% error.
- It would be dominated by the tiniest clinics and Saturdays. WAPE and MASE avoid this.

**Selection metric: level-balanced MASE.** This is the mean MASE within each level, then averaged over the four levels. Without it, the 32 clinics would outweigh the network and branches.

## 9. Model selection

**Rule (validation only):**
1. Take the lowest level-balanced MASE.
2. Treat models within 2% of it as tied.
3. Choose the simplest tied model.
4. Separately, choose a **fallback** among models that do not need the roster.

**Validation results (level-balanced MASE):**

| Model | Score | Status |
|---|---|---|
| `gradient_boosting_roster` | 0.679 | Best score |
| `roster_utilisation_4w` | 0.684 | Within 2%, and simplest, so **selected** |
| `random_forest_roster` | 0.693 | – |
| `weekday_historical_average` | 0.702 | Best without the roster, so **fallback** |
| `holt_winters` | 0.703 | – |
| `seasonal_naive` | 0.970 | – |

Why this choice is defensible:
- **Simplicity:** a one-line rule (roster slots × recent booking rate) is transparent to managers.
- **Little gain from complexity:** gradient boosting improved the validation score by under 1%.
- **Stability:** the weekly-WAPE standard deviation (0.67) is lower than gradient boosting's (0.80).

Holt-Winters fitted α ≈ 0.001–0.11 (median 0.001). That means "the level never changes", so it is effectively a weekday average. This independently confirms that the simulated demand has no drift.

## 10. Final test results (selection frozen; test used once)

| Test (14,175 forecasts per model) | Network WAPE | Branch WAPE | Department WAPE | Clinic WAPE | Level-balanced MASE | Network bias |
|---|---|---|---|---|---|---|
| **Selected: `roster_utilisation_4w`** | **3.32%** | **6.93%** | **9.46%** | **18.79%** | **0.729** | +0.55% |
| Fallback: `weekday_historical_average` | 3.08% | 6.39% | 9.23% | 18.19% | 0.692 | −0.13% |
| `gradient_boosting_roster` (best on validation) | 3.19% | 6.35% | 8.58% | 17.10% | 0.673 | +0.70% |
| `random_forest_roster` | 3.06% | 6.33% | 8.78% | 17.09% | 0.669 | +0.21% |
| `seasonal_naive` | 4.71% | 9.09% | 13.61% | 25.12% | 1.003 | +0.66% |

**Network MAE.** The selected model is off by about 10.7 bookings per day (RMSE 14.1) on about 330–380 bookings per weekday.

**Honest interpretation:**
- **Every reasonable model beats seasonal naive by about 25–35%** at every level, on both validation and test.
- **The selected rule did worse on test than on validation.** Its level-balanced MASE went from 0.684 to 0.729, behind the fallback and both roster ML models. Its booking rate is estimated from only 4 weeks, which is noisy for small clinics and Saturdays.
- **The selection was not changed after seeing the test results.** Changing it would turn the test set into a second validation set.
- **Recommendation for the next iteration:** on validation the simple rule and roster gradient boosting were tied, and on test the ML model held up better. Re-select using a longer, multi-fold rolling validation, which needs more data.

### Results by branch and department (selected model, test)

| Series | WAPE | MASE |
|---|---|---|
| Network | 3.3% | 0.70 |
| Colombo | 4.2% | 0.56 |
| Kandy | 8.6% | 0.89 |
| Galle | 9.0% | 0.80 |
| Negombo | 10.6% | 0.78 |
| General Medicine | 5.7% | 0.59 |
| Pediatrics | 7.3% | 0.63 |
| Cardiology | 7.9% | 0.77 |
| Orthopedics | 9.8% | 0.75 |
| Dermatology | 10.7% | 0.74 |
| Neurology | 15.2% | 0.76 |
| Gastroenterology | 15.4% | 0.77 |
| ENT | 15.8% | 0.78 |
| 32 clinics | 9–46% (median 22%) | 0.50–0.95 |

- Percentage error falls steadily as series size grows (chart 09).
- **Every one of the 45 series has MASE < 1**, so the selected model beats "same as last week" everywhere.
- Full tables: `metrics_by_series_{validation,test}.csv` and `metrics_by_horizon_{validation,test}.csv`.

### Residuals

- Network residuals are centred near zero.
- There is a small weekday pattern: Wednesday and Thursday are over-forecast by about 7–8 bookings (about 2%).
- See `residual_summary_test.csv` and chart 09.

## 11. Uncertainty

**Method:**
- Each forecast has a **point forecast** plus **80% and 95% bounds**: `lower_80`/`upper_80` and `lower_95`/`upper_95`.
- The bounds are the point forecast plus empirical quantiles of that series' **validation** errors (split-conformal style), clipped at 0.
- A known closure gets [0, 0].
- The calibration tables are saved in `models/forecasting/interval_calibration_*.csv`.

**Test coverage (selected model):**

| Level | Within 80% interval | Within 95% interval |
|---|---|---|
| Network | 77.8% | 82.2% |
| Branch | 69.4% | 87.8% |
| Department | 83.6% | 93.1% |
| Clinic | 79.4% | 93.2% |
| **Average** | **77.6%** | **89.1%** |

**These are empirical forecast intervals, not statistically guaranteed confidence intervals.** They were calibrated on about 8 weeks of errors (about 50 per series for the network and branches) and **under-cover**, especially at the top levels. Treat the "95%" band as roughly 90% until more history is available.

## 12. Limitations

1. **One year of synthetic data.** No annual seasonality, trend, epidemics, school holidays or referral changes can be learned or tested. Real demand will be harder.
2. **Roster assumption.** The selected model needs next week's roster at the origin. Where rosters change at short notice, use the fallback.
3. **Short validation and test windows** (about 8 weeks each). Model rankings separated by about 2% are not reliable, as the selected rule's weaker test result shows.
4. **Horizons 1–7 only.**
5. **No hierarchical reconciliation.** Each series is forecast independently, so clinic forecasts do not add up exactly to the branch or network forecast.
6. **"Booked so far" not available.** The bookings already made for each future date, known at the origin, would be the strongest real-world input. The Module 3 dataset holds only final counts; Module 1's `booked_date` could provide this in a future iteration.
7. **Environment.** SARIMA (statsmodels) and XGBoost could not be evaluated on this machine.

## 13. Validation and testing

| Type | Result |
|---|---|
| Pipeline checks (`reports/forecasting/validation_checks.json`) | **21/21 passed**: hierarchy, shape, future randomisation (features and Holt-Winters), horizon alignment, lag ≤ origin, split boundaries, every series/horizon evaluated, reproducibility, save → reload equality, non-negative forecasts and bounds, output schema, input unchanged |
| Unit tests (`tests/test_demand_forecasting.py`) | **29/29 passed** in about 11 s (2 of them use the real dataset) |
| Mutation check | Both leakage mutations were caught by the tests |
| Notebook | Executed from a clean kernel: 19 code cells, 0 errors, 0 warnings, 10 charts |
| Script vs notebook | **All 24** report and model files byte-identical |
| Independent re-check in the notebook | A network forecast recomputed by hand from the raw rows matches the model exactly |
| Inputs | Raw data and Module 3 outputs unchanged (SHA-256) |

The unit tests cover:
- date sorting, missing dates, duplicate dates, negative counts and missing columns;
- hierarchy incoherence;
- exact lag, rolling and historical-mean values, and holiday fallback;
- leakage from future demand;
- horizon alignment, and rejection of *h* > 7;
- split boundaries and training-row cut-offs;
- Holt-Winters state and imputation using the past only;
- serialization round-trip, prediction schema, non-negative forecasts, roster capacity cap and reproducibility;
- the metrics (MAE/RMSE/WAPE/bias/MASE) and interval ordering.

## 14. Artifacts

| Path | Content |
|---|---|
| `models/forecasting/selected_model.joblib` | `roster_utilisation_4w` (a `ForecastModel` object; rule-based, no fitted weights) |
| `models/forecasting/fallback_model.joblib` | `weekday_historical_average` |
| `models/forecasting/model_metadata.json` | Selection and frozen hash, periods, all model definitions and hyperparameters, Holt-Winters α/γ per series, roster assumption, versions, input hash |
| `models/forecasting/interval_calibration_*.csv` | Per-series residual quantiles for the 80% and 95% bounds |
| `reports/forecasting/model_comparison_{validation,test}.csv` | All 11 models: level-balanced MASE, WAPE by level, network bias, weekly stability |
| `reports/forecasting/metrics_by_{level,horizon,series}_{validation,test}.csv` | Breakdowns |
| `reports/forecasting/forecasts_{selected,fallback}_{validation,test}.csv` | Every forecast: series, origin, target, horizon, actual, forecast, 80/95% bounds |
| `reports/forecasting/interval_coverage_test.csv` | Coverage and width by level and horizon |
| `reports/forecasting/residual_summary_test.csv` | Residual distribution by level and horizon |
| `reports/forecasting/forecast_example_origin_2025-12-24.csv` | Example operational output (7 days from one origin) |
| `reports/forecasting/feature_availability.csv` | Every feature's source dates and availability basis |
| `reports/forecasting/mase_denominators.csv` | Training seasonal-naive MAE per series |
| `reports/forecasting/final_test_metrics.json` | Frozen selection, test results (selected, fallback, seasonal naive), coverage, model hashes |
| `reports/forecasting/validation_checks.json` | All pipeline checks |
| `reports/forecasting/figures/01…10_*.png` | The 10 notebook charts |

## 15. How to run

```bash
# from the project root, with the project venv
venv/bin/python src/demand_forecasting.py                  # full pipeline (~1.5 min), prints results and checks
venv/bin/python -m unittest discover -s tests -v           # 29 tests (~11 s); `pytest tests/` also works if installed
cd notebooks && ../venv/bin/python -m jupyter nbconvert --to notebook --execute --inplace 05_demand_forecasting.ipynb
```

Using a saved model:

```python
import sys; sys.path.insert(0, "src")          # saved models reference demand_forecasting.ForecastModel
import demand_forecasting as dfc
data = dfc.to_wide(dfc.load_demand())
model = dfc.load_model(dfc.MODEL_DIR / "selected_model.joblib")
forecast = dfc.generate_forecast(model, data, "2025-12-24")   # next 7 days for all 45 series
```

Only origins whose next 7 days fall inside the dataset can be forecast, because the calendar and roster beyond 2025 are not in the data.
