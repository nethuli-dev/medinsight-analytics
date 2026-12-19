-- =====================================================================================================
-- Module 7 - SQL Business Analytics: 02 branch performance
-- Output: analysis_branch_performance (one row per branch) -> reports/sql/branch_performance.csv
-- Each fact is aggregated per branch in its own CTE, then joined to dim_branch (aggregate-then-join).
-- =====================================================================================================

CREATE OR REPLACE VIEW analysis_branch_performance AS
WITH bookings AS (
    SELECT
        branch_id,
        count(*)           AS bookings,
        sum(is_completed)  AS completed,
        sum(is_no_show)    AS no_shows,
        sum(is_cancelled)  AS cancellations,
        avg(CASE WHEN is_completed = 1 THEN waiting_time_minutes END)          AS avg_waiting_minutes,
        avg(CASE WHEN is_completed = 1 THEN consultation_duration_minutes END) AS avg_consultation_minutes
    FROM fact_appointment
    GROUP BY branch_id
),
slots AS (
    SELECT branch_id, count(*) AS available_slots
    FROM fact_schedule_slot
    GROUP BY branch_id
),
payments AS (
    SELECT branch_id, sum(billed_amount_lkr) AS billed_lkr, sum(amount_collected_lkr) AS collected_lkr,
           sum(pending_amount_lkr) AS pending_lkr
    FROM fact_payment
    GROUP BY branch_id
),
surveys AS (
    SELECT branch_id, count(*) AS responses, avg(satisfaction_score) AS avg_satisfaction
    FROM fact_satisfaction
    GROUP BY branch_id
),
combined AS (
    SELECT
        b.branch_id,
        b.branch_name,
        coalesce(k.bookings, 0)        AS bookings,
        coalesce(k.completed, 0)       AS completed,
        coalesce(k.no_shows, 0)        AS no_shows,
        coalesce(k.cancellations, 0)   AS cancellations,
        k.avg_waiting_minutes,
        k.avg_consultation_minutes,
        coalesce(s.available_slots, 0) AS available_slots,
        coalesce(p.billed_lkr, 0)      AS billed_lkr,
        coalesce(p.collected_lkr, 0)   AS collected_lkr,
        coalesce(p.pending_lkr, 0)     AS pending_lkr,
        coalesce(v.responses, 0)       AS responses,
        v.avg_satisfaction
    FROM dim_branch AS b
    LEFT JOIN bookings AS k ON k.branch_id = b.branch_id
    LEFT JOIN slots    AS s ON s.branch_id = b.branch_id
    LEFT JOIN payments AS p ON p.branch_id = b.branch_id
    LEFT JOIN surveys  AS v ON v.branch_id = b.branch_id
)
SELECT
    branch_id,
    branch_name,
    bookings,
    CAST(round(100.0 * bookings / NULLIF(sum(bookings) OVER (), 0), 2) AS DECIMAL(9,2))   AS share_of_bookings_pct,
    completed,
    no_shows,
    cancellations,
    CAST(round(100.0 * completed / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))               AS completion_rate_pct,
    CAST(round(100.0 * no_shows / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))                AS no_show_rate_pct,
    CAST(round(100.0 * cancellations / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))           AS cancellation_rate_pct,
    CAST(round(100.0 * no_shows / NULLIF(completed + no_shows, 0), 2) AS DECIMAL(9,2))    AS no_show_rate_attended_basis_pct,
    CAST(round(avg_waiting_minutes, 2) AS DECIMAL(9,2))                                   AS avg_waiting_minutes,
    CAST(round(avg_consultation_minutes, 2) AS DECIMAL(9,2))                              AS avg_consultation_minutes,
    available_slots,
    CAST(round(100.0 * bookings / NULLIF(available_slots, 0), 2) AS DECIMAL(9,2))         AS booking_utilisation_pct,
    CAST(round(100.0 * completed / NULLIF(available_slots, 0), 2) AS DECIMAL(9,2))        AS attended_utilisation_pct,
    CAST(billed_lkr AS DECIMAL(18,2))                                                     AS billed_lkr,
    CAST(collected_lkr AS DECIMAL(18,2))                                                  AS collected_lkr,
    CAST(pending_lkr AS DECIMAL(18,2))                                                    AS pending_billed_lkr,
    CAST(round(100.0 * collected_lkr / NULLIF(billed_lkr, 0), 2) AS DECIMAL(9,2))         AS collection_rate_pct,
    responses                                                                             AS survey_responses,
    CAST(round(100.0 * responses / NULLIF(completed, 0), 2) AS DECIMAL(9,2))              AS survey_response_rate_pct,
    CAST(round(avg_satisfaction, 2) AS DECIMAL(9,2))                                      AS avg_satisfaction_respondents,
    rank() OVER (ORDER BY bookings DESC)                                                  AS rank_by_bookings,
    rank() OVER (ORDER BY 1.0 * no_shows / NULLIF(bookings, 0) DESC)                      AS rank_by_no_show_rate
FROM combined
ORDER BY branch_id;
