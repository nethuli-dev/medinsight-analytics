-- =====================================================================================================
-- Module 7 - SQL Business Analytics: 03 department performance and demand
-- Outputs:
--   analysis_department_performance   (one row per department)          -> department_performance.csv
--   analysis_branch_department_matrix (one row per branch x department) -> branch_department_matrix.csv
-- A department's operating days are the dates with at least one slot in that department.
-- =====================================================================================================

CREATE OR REPLACE VIEW analysis_department_performance AS
WITH bookings AS (
    SELECT
        department_id,
        count(*)           AS bookings,
        sum(is_completed)  AS completed,
        sum(is_no_show)    AS no_shows,
        sum(is_cancelled)  AS cancellations,
        avg(CASE WHEN is_completed = 1 THEN consultation_duration_minutes END) AS avg_consultation_minutes
    FROM fact_appointment
    GROUP BY department_id
),
slots AS (
    SELECT department_id, count(*) AS available_slots, count(DISTINCT slot_date) AS operating_days
    FROM fact_schedule_slot
    GROUP BY department_id
),
payments AS (
    SELECT department_id, count(*) AS paid_visits, sum(billed_amount_lkr) AS billed_lkr
    FROM fact_payment
    GROUP BY department_id
),
combined AS (
    SELECT
        d.department_id,
        d.department_name,
        d.standard_duration_min,
        coalesce(k.bookings, 0)        AS bookings,
        coalesce(k.completed, 0)       AS completed,
        coalesce(k.no_shows, 0)        AS no_shows,
        coalesce(k.cancellations, 0)   AS cancellations,
        k.avg_consultation_minutes,
        coalesce(s.available_slots, 0) AS available_slots,
        coalesce(s.operating_days, 0)  AS operating_days,
        coalesce(p.paid_visits, 0)     AS paid_visits,
        coalesce(p.billed_lkr, 0)      AS billed_lkr
    FROM dim_department AS d
    LEFT JOIN bookings AS k ON k.department_id = d.department_id
    LEFT JOIN slots    AS s ON s.department_id = d.department_id
    LEFT JOIN payments AS p ON p.department_id = d.department_id
)
SELECT
    department_id,
    department_name,
    bookings,
    CAST(round(100.0 * bookings / NULLIF(sum(bookings) OVER (), 0), 2) AS DECIMAL(9,2))   AS share_of_bookings_pct,
    operating_days,
    CAST(round(bookings / NULLIF(operating_days, 0), 2) AS DECIMAL(9,2))                  AS bookings_per_operating_day,
    completed,
    no_shows,
    cancellations,
    CAST(round(100.0 * completed / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))               AS completion_rate_pct,
    CAST(round(100.0 * no_shows / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))                AS no_show_rate_pct,
    CAST(round(100.0 * cancellations / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))           AS cancellation_rate_pct,
    standard_duration_min,
    CAST(round(avg_consultation_minutes, 2) AS DECIMAL(9,2))                              AS avg_consultation_minutes,
    CAST(round(avg_consultation_minutes - standard_duration_min, 2) AS DECIMAL(9,2))      AS consultation_vs_standard_minutes,
    available_slots,
    CAST(round(100.0 * bookings / NULLIF(available_slots, 0), 2) AS DECIMAL(9,2))         AS booking_utilisation_pct,
    CAST(billed_lkr AS DECIMAL(18,2))                                                     AS billed_lkr,
    CAST(round(billed_lkr / NULLIF(paid_visits, 0), 2) AS DECIMAL(18,2))                  AS avg_bill_per_completed_visit_lkr,
    rank() OVER (ORDER BY bookings DESC)                                                  AS rank_by_bookings
FROM combined
ORDER BY department_id;


CREATE OR REPLACE VIEW analysis_branch_department_matrix AS
WITH bookings AS (
    SELECT branch_id, department_id, count(*) AS bookings, sum(is_completed) AS completed,
           sum(is_no_show) AS no_shows, sum(is_cancelled) AS cancellations
    FROM fact_appointment
    GROUP BY branch_id, department_id
),
slots AS (
    SELECT branch_id, department_id, count(*) AS available_slots
    FROM fact_schedule_slot
    GROUP BY branch_id, department_id
),
combined AS (
    SELECT
        b.branch_id, b.branch_name, d.department_id, d.department_name,
        coalesce(k.bookings, 0)        AS bookings,
        coalesce(k.completed, 0)       AS completed,
        coalesce(k.no_shows, 0)        AS no_shows,
        coalesce(k.cancellations, 0)   AS cancellations,
        coalesce(s.available_slots, 0) AS available_slots
    FROM dim_branch AS b
    CROSS JOIN dim_department AS d                     -- every combination, including any with no activity
    LEFT JOIN bookings AS k ON k.branch_id = b.branch_id AND k.department_id = d.department_id
    LEFT JOIN slots    AS s ON s.branch_id = b.branch_id AND s.department_id = d.department_id
)
SELECT
    branch_id,
    branch_name,
    department_id,
    department_name,
    bookings,
    completed,
    no_shows,
    cancellations,
    CAST(round(100.0 * no_shows / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))                AS no_show_rate_pct,
    available_slots,
    CAST(round(100.0 * bookings / NULLIF(available_slots, 0), 2) AS DECIMAL(9,2))         AS booking_utilisation_pct,
    CAST(round(100.0 * bookings / NULLIF(sum(bookings) OVER (PARTITION BY branch_id), 0), 2) AS DECIMAL(9,2))
                                                                                          AS share_of_branch_bookings_pct,
    CAST(round(100.0 * bookings / NULLIF(sum(bookings) OVER (PARTITION BY department_id), 0), 2) AS DECIMAL(9,2))
                                                                                          AS share_of_department_bookings_pct
FROM combined
ORDER BY branch_id, department_id;
