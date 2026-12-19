-- =====================================================================================================
-- Module 7 - SQL Business Analytics: 08 monthly performance trends
-- Output: analysis_monthly_trends (one row per month of 2025) -> monthly_trends.csv
--
-- Months are calendar months of the appointment (visit) date. Months have different numbers of operating
-- days, so per-operating-day figures are given alongside totals. Revenue is by visit month (there are no
-- payment dates). Satisfaction is shown with its response rate (responses / completed bookings), because
-- respondents are about a third of completed visits. The 3-month moving average is left empty for
-- January and February (fewer than three months of history). Window functions: LAG, running SUM and
-- moving AVG.
-- =====================================================================================================

CREATE OR REPLACE VIEW analysis_monthly_trends AS
WITH months AS (
    SELECT month_start, min(month_name) AS month_name, sum(is_operating_day) AS operating_days
    FROM dim_date
    GROUP BY month_start
),
bookings AS (
    SELECT CAST(date_trunc('month', appointment_date) AS DATE) AS month_start,
           count(*) AS bookings, sum(is_completed) AS completed, sum(is_no_show) AS no_shows,
           sum(is_cancelled) AS cancellations
    FROM fact_appointment
    GROUP BY 1
),
slots AS (
    SELECT CAST(date_trunc('month', slot_date) AS DATE) AS month_start, count(*) AS available_slots
    FROM fact_schedule_slot
    GROUP BY 1
),
payments AS (
    SELECT CAST(date_trunc('month', visit_date) AS DATE) AS month_start,
           sum(billed_amount_lkr) AS billed_lkr, sum(amount_collected_lkr) AS collected_lkr,
           sum(pending_amount_lkr) AS pending_lkr
    FROM fact_payment
    GROUP BY 1
),
surveys AS (
    SELECT CAST(date_trunc('month', visit_date) AS DATE) AS month_start,
           count(*) AS responses, avg(satisfaction_score) AS avg_satisfaction
    FROM fact_satisfaction
    GROUP BY 1
),
combined AS (
    SELECT
        m.month_start, m.month_name, m.operating_days,
        coalesce(k.bookings, 0)        AS bookings,
        coalesce(k.completed, 0)       AS completed,
        coalesce(k.no_shows, 0)        AS no_shows,
        coalesce(k.cancellations, 0)   AS cancellations,
        coalesce(s.available_slots, 0) AS available_slots,
        coalesce(p.billed_lkr, 0)      AS billed_lkr,
        coalesce(p.collected_lkr, 0)   AS collected_lkr,
        coalesce(p.pending_lkr, 0)     AS pending_lkr,
        coalesce(v.responses, 0)       AS responses,
        v.avg_satisfaction
    FROM months AS m
    LEFT JOIN bookings AS k ON k.month_start = m.month_start
    LEFT JOIN slots    AS s ON s.month_start = m.month_start
    LEFT JOIN payments AS p ON p.month_start = m.month_start
    LEFT JOIN surveys  AS v ON v.month_start = m.month_start
)
SELECT
    month_start,
    month_name,
    operating_days,
    bookings,
    CAST(round(bookings / NULLIF(operating_days, 0), 2) AS DECIMAL(9,2))                  AS bookings_per_operating_day,
    completed,
    no_shows,
    cancellations,
    CAST(round(100.0 * completed / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))               AS completion_rate_pct,
    CAST(round(100.0 * no_shows / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))                AS no_show_rate_pct,
    CAST(round(100.0 * cancellations / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))           AS cancellation_rate_pct,
    available_slots,
    CAST(round(100.0 * bookings / NULLIF(available_slots, 0), 2) AS DECIMAL(9,2))         AS booking_utilisation_pct,
    CAST(billed_lkr AS DECIMAL(18,2))                                                     AS billed_lkr,
    CAST(collected_lkr AS DECIMAL(18,2))                                                  AS collected_lkr,
    CAST(pending_lkr AS DECIMAL(18,2))                                                    AS pending_billed_lkr,
    CAST(round(100.0 * collected_lkr / NULLIF(billed_lkr, 0), 2) AS DECIMAL(9,2))         AS collection_rate_pct,
    responses                                                                             AS survey_responses,
    CAST(round(100.0 * responses / NULLIF(completed, 0), 2) AS DECIMAL(9,2))              AS survey_response_rate_pct,
    CAST(round(avg_satisfaction, 2) AS DECIMAL(9,2))                                      AS avg_satisfaction_respondents,
    bookings - lag(bookings) OVER (ORDER BY month_start)                                  AS bookings_change_vs_previous_month,
    CAST(round(100.0 * (bookings - lag(bookings) OVER (ORDER BY month_start))
               / NULLIF(lag(bookings) OVER (ORDER BY month_start), 0), 2) AS DECIMAL(9,2)) AS bookings_change_vs_previous_month_pct,
    sum(bookings) OVER (ORDER BY month_start ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
                                                                                          AS bookings_year_to_date,
    CAST(sum(billed_lkr) OVER (ORDER BY month_start ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS DECIMAL(18,2))
                                                                                          AS billed_year_to_date_lkr,
    CASE WHEN row_number() OVER (ORDER BY month_start) >= 3 THEN
        CAST(round(avg(bookings) OVER (ORDER BY month_start ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2) AS DECIMAL(9,2))
    END                                                                                   AS bookings_3_month_moving_avg
FROM combined
ORDER BY month_start;
