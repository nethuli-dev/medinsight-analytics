-- =====================================================================================================
-- Module 7 - SQL Business Analytics: 01 overall hospital KPIs
-- Output: analysis_overall_kpis (one row per KPI) -> reports/sql/overall_kpis.csv
--
-- Conventions used by every analysis file:
-- * Each fact table is aggregated on its own in a CTE first; the aggregates are joined afterwards.
--   Payments, survey responses and slots are never joined row by row to bookings and then counted.
-- * Rates are ratios of summed counts (never averages of rates), as percentages with 2 decimals.
-- * Ratios and averages are rounded to 2 decimals and stored as DECIMAL; money stays exact DECIMAL.
-- * NULLIF(denominator, 0) everywhere: DuckDB returns inf, not an error, when dividing by zero.
-- * All data is SYNTHETIC. Results describe the simulation, not a real hospital.
-- =====================================================================================================

CREATE OR REPLACE VIEW analysis_overall_kpis AS
WITH bookings AS (
    SELECT
        count(*)                                                          AS bookings,
        sum(is_completed)                                                 AS completed,
        sum(is_no_show)                                                   AS no_shows,
        sum(is_cancelled)                                                 AS cancellations,
        count(DISTINCT patient_id)                                        AS unique_patients,
        avg(lead_time_days)                                               AS avg_lead_time_days,
        avg(CASE WHEN is_completed = 1 THEN waiting_time_minutes END)          AS avg_waiting_minutes,
        avg(CASE WHEN is_completed = 1 THEN consultation_duration_minutes END) AS avg_consultation_minutes,
        sum(CASE WHEN is_completed = 1 THEN consultation_duration_minutes END) AS consultation_minutes
    FROM fact_appointment
),
slots AS (
    SELECT
        count(*)                   AS available_slots,
        sum(slot_length_minutes)   AS slot_minutes,         -- 30 minutes per slot: an assumption
        count(DISTINCT slot_date)  AS operating_days
    FROM fact_schedule_slot
),
payments AS (
    SELECT
        count(*)                   AS paid_visits,
        sum(billed_amount_lkr)     AS billed_lkr,
        sum(amount_collected_lkr)  AS collected_lkr,
        sum(pending_amount_lkr)    AS pending_lkr
    FROM fact_payment
),
surveys AS (
    SELECT count(*) AS responses, avg(satisfaction_score) AS avg_satisfaction
    FROM fact_satisfaction
),
department_bills AS (                   -- billed total and completed visits, by department
    SELECT department_id, sum(billed_amount_lkr) AS billed_lkr, count(*) AS completed_visits
    FROM fact_payment
    GROUP BY department_id
),
department_no_shows AS (
    SELECT department_id, sum(is_no_show) AS no_shows
    FROM fact_appointment
    GROUP BY department_id
),
estimate AS (
    -- ESTIMATE: each no-show valued at its department's average bill per completed visit, calculated
    -- from the eight department totals (the same calculation as 07_revenue_analysis.sql).
    -- Each department value is held as DECIMAL(24,6) before summing, so the total does not depend on
    -- the order in which rows are added. Rounded once at the end: LKR 36,040,512.56. The department
    -- rows in estimated_noshow_billing_by_dept.csv are each rounded to 2 decimals separately, so they
    -- add up to LKR 0.01 less (36,040,512.55); this is a rounding difference only.
    SELECT sum(CAST(round(n.no_shows * b.billed_lkr / NULLIF(b.completed_visits, 0), 6) AS DECIMAL(24,6)))
               AS estimated_noshow_billing_lkr
    FROM department_no_shows AS n
    JOIN department_bills AS b ON b.department_id = n.department_id
),
m AS (
    SELECT * FROM bookings CROSS JOIN slots CROSS JOIN payments CROSS JOIN surveys CROSS JOIN estimate
)
SELECT 'K01' AS kpi_id, 'Total bookings' AS kpi, CAST(bookings AS DECIMAL(18,2)) AS value, 'count' AS unit,
       'All appointments booked for 2025, any status' AS definition FROM m
UNION ALL SELECT 'K02', 'Completed bookings', CAST(completed AS DECIMAL(18,2)), 'count',
       'Bookings with status Completed' FROM m
UNION ALL SELECT 'K03', 'No-shows', CAST(no_shows AS DECIMAL(18,2)), 'count',
       'Bookings with status No Show' FROM m
UNION ALL SELECT 'K04', 'Cancellations', CAST(cancellations AS DECIMAL(18,2)), 'count',
       'Bookings with status Cancelled' FROM m
UNION ALL SELECT 'K05', 'Completion rate', CAST(round(100.0 * completed / NULLIF(bookings, 0), 2) AS DECIMAL(18,2)), '%',
       'Completed / all bookings' FROM m
UNION ALL SELECT 'K06', 'No-show rate', CAST(round(100.0 * no_shows / NULLIF(bookings, 0), 2) AS DECIMAL(18,2)), '%',
       'No-shows / all bookings (main definition)' FROM m
UNION ALL SELECT 'K07', 'Cancellation rate', CAST(round(100.0 * cancellations / NULLIF(bookings, 0), 2) AS DECIMAL(18,2)), '%',
       'Cancellations / all bookings' FROM m
UNION ALL SELECT 'K08', 'No-show rate (attended basis)',
       CAST(round(100.0 * no_shows / NULLIF(completed + no_shows, 0), 2) AS DECIMAL(18,2)), '%',
       'Secondary definition: no-shows / (completed + no-shows), excluding cancellations (Module 4 target)' FROM m
UNION ALL SELECT 'K09', 'Unique patients', CAST(unique_patients AS DECIMAL(18,2)), 'count',
       'Distinct patients with at least one booking in 2025' FROM m
UNION ALL SELECT 'K10', 'Operating days', CAST(operating_days AS DECIMAL(18,2)), 'days',
       'Dates with at least one scheduled doctor slot' FROM m
UNION ALL SELECT 'K11', 'Bookings per operating day', CAST(round(bookings / NULLIF(operating_days, 0), 2) AS DECIMAL(18,2)), 'count',
       'All bookings / operating days' FROM m
UNION ALL SELECT 'K12', 'Average booking lead time', CAST(round(avg_lead_time_days, 2) AS DECIMAL(18,2)), 'days',
       'Days from booking to appointment, all bookings' FROM m
UNION ALL SELECT 'K13', 'Average waiting time', CAST(round(avg_waiting_minutes, 2) AS DECIMAL(18,2)), 'minutes',
       'Completed bookings only' FROM m
UNION ALL SELECT 'K14', 'Average consultation duration', CAST(round(avg_consultation_minutes, 2) AS DECIMAL(18,2)), 'minutes',
       'Completed bookings only' FROM m
UNION ALL SELECT 'K15', 'Available doctor slots', CAST(available_slots AS DECIMAL(18,2)), 'count',
       'Scheduled bookable slots in doctor_schedules' FROM m
UNION ALL SELECT 'K16', 'Booking utilisation', CAST(round(100.0 * bookings / NULLIF(available_slots, 0), 2) AS DECIMAL(18,2)), '%',
       'All booked slots (any status) / available slots' FROM m
UNION ALL SELECT 'K17', 'Attended utilisation', CAST(round(100.0 * completed / NULLIF(available_slots, 0), 2) AS DECIMAL(18,2)), '%',
       'Completed bookings / available slots' FROM m
UNION ALL SELECT 'K18', 'Clinical-time utilisation', CAST(round(100.0 * consultation_minutes / NULLIF(slot_minutes, 0), 2) AS DECIMAL(18,2)), '%',
       'Consultation minutes / (available slots x 30 minutes); the 30-minute slot is an assumption from this dataset''s schedule grid' FROM m
UNION ALL SELECT 'K19', 'Unused booked slots', CAST(no_shows + cancellations AS DECIMAL(18,2)), 'count',
       'Booked slots not used for a visit: no-shows + cancellations' FROM m
UNION ALL SELECT 'K20', 'Billed amount', CAST(billed_lkr AS DECIMAL(18,2)), 'LKR',
       'Sum billed for completed visits, by visit date (no payment dates exist)' FROM m
UNION ALL SELECT 'K21', 'Collected amount', CAST(collected_lkr AS DECIMAL(18,2)), 'LKR',
       'Sum collected for completed visits' FROM m
UNION ALL SELECT 'K22', 'Pending billed balance', CAST(pending_lkr AS DECIMAL(18,2)), 'LKR',
       'Billed but not yet collected (payment status Pending); not an overdue-receivables figure' FROM m
UNION ALL SELECT 'K23', 'Collection rate', CAST(round(100.0 * collected_lkr / NULLIF(billed_lkr, 0), 2) AS DECIMAL(18,2)), '%',
       'Collected / billed' FROM m
UNION ALL SELECT 'K24', 'Average bill per completed visit', CAST(round(billed_lkr / NULLIF(paid_visits, 0), 2) AS DECIMAL(18,2)), 'LKR',
       'Billed / completed visits' FROM m
UNION ALL SELECT 'K25', 'Estimated potential billing from no-shows', CAST(round(estimated_noshow_billing_lkr, 2) AS DECIMAL(18,2)), 'LKR',
       'ESTIMATE, not confirmed lost revenue: each no-show valued at its department''s average bill per completed visit; the department rows in estimated_noshow_billing_by_dept are rounded separately and add up to LKR 0.01 less' FROM m
UNION ALL SELECT 'K26', 'Survey responses', CAST(responses AS DECIMAL(18,2)), 'count',
       'Satisfaction responses (completed visits only)' FROM m
UNION ALL SELECT 'K27', 'Survey response rate', CAST(round(100.0 * responses / NULLIF(completed, 0), 2) AS DECIMAL(18,2)), '%',
       'Responses / completed bookings' FROM m
UNION ALL SELECT 'K28', 'Average satisfaction score', CAST(round(avg_satisfaction, 2) AS DECIMAL(18,2)), 'score 1-5',
       'Respondents only; the response rate (K27) limits how representative it is' FROM m
ORDER BY kpi_id;
