-- =====================================================================================================
-- Module 7 - SQL Business Analytics: 07 revenue and estimated no-show billing
-- Outputs:
--   analysis_revenue_breakdown                (dimension x category) -> revenue_breakdown.csv
--   analysis_estimated_noshow_billing_by_dept (one row per department) -> estimated_noshow_billing_by_dept.csv
--
-- Billing exists only for completed visits and is assigned to the visit date (no payment dates exist).
-- Pending billed balance = billed but not yet collected; it is NOT an overdue-receivables figure.
-- Estimated no-show billing is an ESTIMATE of potential billing, NOT confirmed lost revenue: each no-show
-- is valued at its department's average bill per completed visit. Cancellations are not estimated.
-- Each dimension's rows add up to the network totals (every payment belongs to exactly one category).
-- "Patient insurance type (patient record)" is the static insurance_type in patients.csv, not the
-- insurance status at the time of each visit. It is not the same as the "Insurance claim" payment method:
-- insured patients also pay by card, cash or bank transfer.
-- The department estimates below are rounded to 2 decimals one row at a time, so they add up to
-- LKR 0.01 less than the K25 total in overall_kpis.csv (36,040,512.56), which is rounded once.
-- =====================================================================================================

CREATE OR REPLACE VIEW analysis_revenue_breakdown AS
WITH paid AS (                                  -- one row per payment; dimension joins are many-to-one
    SELECT
        f.billed_amount_lkr, f.amount_collected_lkr, f.pending_amount_lkr, f.payment_method, f.payment_status,
        b.branch_id, b.branch_name, x.department_id, x.department_name, p.insurance_type
    FROM fact_payment AS f
    JOIN dim_branch     AS b ON b.branch_id = f.branch_id
    JOIN dim_department AS x ON x.department_id = f.department_id
    JOIN dim_patient    AS p ON p.patient_id = f.patient_id
),
labelled AS (
    SELECT 1 AS dimension_order, 'Branch' AS dimension, branch_id AS category_order, branch_name AS category,
           billed_amount_lkr, amount_collected_lkr, pending_amount_lkr FROM paid
    UNION ALL
    SELECT 2, 'Department', department_id, department_name, billed_amount_lkr, amount_collected_lkr, pending_amount_lkr FROM paid
    UNION ALL
    SELECT 3, 'Payment method', payment_method, payment_method, billed_amount_lkr, amount_collected_lkr, pending_amount_lkr FROM paid
    UNION ALL
    SELECT 4, 'Patient insurance type (patient record)', insurance_type, insurance_type, billed_amount_lkr, amount_collected_lkr, pending_amount_lkr FROM paid
    UNION ALL
    SELECT 5, 'Payment status', payment_status, payment_status, billed_amount_lkr, amount_collected_lkr, pending_amount_lkr FROM paid
),
grouped AS (
    SELECT dimension_order, dimension, category_order, category,
           count(*) AS completed_visits, sum(billed_amount_lkr) AS billed_lkr,
           sum(amount_collected_lkr) AS collected_lkr, sum(pending_amount_lkr) AS pending_lkr
    FROM labelled
    GROUP BY dimension_order, dimension, category_order, category
)
SELECT
    dimension,
    category,
    completed_visits,
    CAST(billed_lkr AS DECIMAL(18,2))                                                     AS billed_lkr,
    CAST(collected_lkr AS DECIMAL(18,2))                                                  AS collected_lkr,
    CAST(pending_lkr AS DECIMAL(18,2))                                                    AS pending_billed_lkr,
    CAST(round(100.0 * collected_lkr / NULLIF(billed_lkr, 0), 2) AS DECIMAL(9,2))         AS collection_rate_pct,
    CAST(round(100.0 * billed_lkr / NULLIF(sum(billed_lkr) OVER (PARTITION BY dimension), 0), 2) AS DECIMAL(9,2))
                                                                                          AS share_of_billed_pct,
    CAST(round(billed_lkr / NULLIF(completed_visits, 0), 2) AS DECIMAL(18,2))             AS avg_bill_per_visit_lkr
FROM grouped
ORDER BY dimension_order, category_order;


CREATE OR REPLACE VIEW analysis_estimated_noshow_billing_by_dept AS
WITH bills AS (
    SELECT department_id, count(*) AS completed_visits, sum(billed_amount_lkr) AS billed_lkr
    FROM fact_payment
    GROUP BY department_id
),
missed AS (
    SELECT department_id, sum(is_no_show) AS no_shows
    FROM fact_appointment
    GROUP BY department_id
),
combined AS (
    SELECT d.department_id, d.department_name,
           coalesce(m.no_shows, 0) AS no_shows,
           coalesce(b.completed_visits, 0) AS completed_visits,
           b.billed_lkr / NULLIF(b.completed_visits, 0) AS avg_bill
    FROM dim_department AS d
    LEFT JOIN bills  AS b ON b.department_id = d.department_id
    LEFT JOIN missed AS m ON m.department_id = d.department_id
)
SELECT
    department_id,
    department_name,
    no_shows,
    completed_visits,
    CAST(round(avg_bill, 2) AS DECIMAL(18,2))                                             AS avg_bill_per_completed_visit_lkr,
    CAST(round(no_shows * avg_bill, 2) AS DECIMAL(18,2))                                  AS estimated_potential_billing_lkr,
    CAST(round(100.0 * no_shows * avg_bill / NULLIF(sum(no_shows * avg_bill) OVER (), 0), 2) AS DECIMAL(9,2))
                                                                                          AS share_of_estimate_pct,
    'ESTIMATE: potential billing, not confirmed lost revenue'                             AS note
FROM combined
ORDER BY department_id;
