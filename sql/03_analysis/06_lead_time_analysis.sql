-- =====================================================================================================
-- Module 7 - SQL Business Analytics: 06 booking lead-time analysis
-- Outputs:
--   analysis_lead_time_bands         (one row per lead-time band) -> lead_time_bands.csv
--   analysis_lead_time_by_department (one row per department)     -> lead_time_by_department.csv
-- Lead time = days from booking to appointment (0-90 in this data). Bands: Same day, 1-7, 8-30, 31-90.
-- Differences between bands are descriptive associations, not causes.
-- =====================================================================================================

CREATE OR REPLACE VIEW analysis_lead_time_bands AS
WITH bands AS (
    SELECT
        lead_time_band,
        min(lead_time_days)   AS min_lead_days,
        max(lead_time_days)   AS max_lead_days,
        avg(lead_time_days)   AS avg_lead_days,
        count(*)              AS bookings,
        sum(is_completed)     AS completed,
        sum(is_no_show)       AS no_shows,
        sum(is_cancelled)     AS cancellations
    FROM fact_appointment
    GROUP BY lead_time_band
)
SELECT
    lead_time_band,
    min_lead_days,
    max_lead_days,
    CAST(round(avg_lead_days, 2) AS DECIMAL(9,2))                                         AS avg_lead_days,
    bookings,
    CAST(round(100.0 * bookings / NULLIF(sum(bookings) OVER (), 0), 2) AS DECIMAL(9,2))   AS share_of_bookings_pct,
    completed,
    no_shows,
    cancellations,
    CAST(round(100.0 * no_shows / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))                AS no_show_rate_pct,
    CAST(round(100.0 * cancellations / NULLIF(bookings, 0), 2) AS DECIMAL(9,2))           AS cancellation_rate_pct,
    CAST(round(100.0 * no_shows / NULLIF(completed + no_shows, 0), 2) AS DECIMAL(9,2))    AS no_show_rate_attended_basis_pct
FROM bands
ORDER BY min_lead_days;


CREATE OR REPLACE VIEW analysis_lead_time_by_department AS
WITH lead AS (
    SELECT
        department_id,
        count(*)                                                       AS bookings,
        avg(lead_time_days)                                            AS avg_lead_days,
        quantile_cont(lead_time_days, 0.5)                             AS median_lead_days,
        quantile_cont(lead_time_days, 0.9)                             AS p90_lead_days,
        sum(CASE WHEN lead_time_band = 'Same day' THEN 1 ELSE 0 END)   AS same_day_bookings,
        sum(CASE WHEN lead_time_band = '31-90 days' THEN 1 ELSE 0 END) AS long_lead_bookings
    FROM fact_appointment
    GROUP BY department_id
)
SELECT
    d.department_id,
    d.department_name,
    coalesce(l.bookings, 0)                                                               AS bookings,
    CAST(round(l.avg_lead_days, 2) AS DECIMAL(9,2))                                       AS avg_lead_days,
    CAST(round(l.median_lead_days, 2) AS DECIMAL(9,2))                                    AS median_lead_days,
    CAST(round(l.p90_lead_days, 2) AS DECIMAL(9,2))                                       AS p90_lead_days,
    CAST(round(100.0 * l.same_day_bookings / NULLIF(l.bookings, 0), 2) AS DECIMAL(9,2))   AS same_day_share_pct,
    CAST(round(100.0 * l.long_lead_bookings / NULLIF(l.bookings, 0), 2) AS DECIMAL(9,2))  AS lead_31_90_days_share_pct
FROM dim_department AS d
LEFT JOIN lead AS l ON l.department_id = d.department_id
ORDER BY d.department_id;
