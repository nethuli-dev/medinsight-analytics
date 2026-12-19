-- =====================================================================================================
-- Module 7 - SQL Business Analytics: 04 doctor utilisation and capacity
-- Outputs:
--   analysis_doctor_utilisation     (one row per doctor)     -> doctor_utilisation.csv
--   analysis_department_utilisation (one row per department) -> department_utilisation.csv
--
-- Booking utilisation    = all booked slots (any status) / available scheduled slots
-- Attended utilisation   = completed bookings / available scheduled slots
-- Clinical-time utilis.  = consultation minutes / (available slots x 30 minutes)
--   The 30-minute slot is an ASSUMPTION based on this synthetic dataset's scheduling grid, not a
--   universal hospital standard.
-- Department figures are recomputed from slots and bookings, not averaged from doctor percentages.
-- Doctor names are synthetic labels, not real people.
-- =====================================================================================================

CREATE OR REPLACE VIEW analysis_doctor_utilisation AS
WITH slots AS (
    SELECT doctor_id, count(*) AS available_slots, count(DISTINCT slot_date) AS working_days,
           sum(slot_length_minutes) AS slot_minutes
    FROM fact_schedule_slot
    GROUP BY doctor_id
),
bookings AS (
    SELECT doctor_id, count(*) AS booked, sum(is_completed) AS completed, sum(is_no_show) AS no_shows,
           sum(is_cancelled) AS cancellations,
           sum(CASE WHEN is_completed = 1 THEN consultation_duration_minutes END) AS consultation_minutes
    FROM fact_appointment
    GROUP BY doctor_id
),
combined AS (
    SELECT
        d.doctor_id, d.doctor_name, d.branch_id, b.branch_name, d.department_id, x.department_name,
        d.years_experience, d.experience_band,
        coalesce(s.available_slots, 0)      AS available_slots,
        coalesce(s.working_days, 0)         AS working_days,
        coalesce(s.slot_minutes, 0)         AS slot_minutes,
        coalesce(k.booked, 0)               AS booked,
        coalesce(k.completed, 0)            AS completed,
        coalesce(k.no_shows, 0)             AS no_shows,
        coalesce(k.cancellations, 0)        AS cancellations,
        coalesce(k.consultation_minutes, 0) AS consultation_minutes
    FROM dim_doctor AS d
    JOIN dim_branch     AS b ON b.branch_id = d.branch_id            -- many-to-one: cannot add rows
    JOIN dim_department AS x ON x.department_id = d.department_id    -- many-to-one: cannot add rows
    LEFT JOIN slots    AS s ON s.doctor_id = d.doctor_id
    LEFT JOIN bookings AS k ON k.doctor_id = d.doctor_id
)
SELECT
    doctor_id,
    doctor_name,
    branch_id,
    branch_name,
    department_id,
    department_name,
    years_experience,
    experience_band,
    working_days,
    available_slots,
    booked,
    completed,
    no_shows,
    cancellations,
    CAST(round(100.0 * booked / NULLIF(available_slots, 0), 2) AS DECIMAL(9,2))           AS booking_utilisation_pct,
    CAST(round(100.0 * completed / NULLIF(available_slots, 0), 2) AS DECIMAL(9,2))        AS attended_utilisation_pct,
    CAST(round(100.0 * consultation_minutes / NULLIF(slot_minutes, 0), 2) AS DECIMAL(9,2)) AS clinical_time_utilisation_pct,
    CAST(round(completed / NULLIF(working_days, 0), 2) AS DECIMAL(9,2))                   AS completed_per_working_day,
    CAST(round(100.0 * no_shows / NULLIF(booked, 0), 2) AS DECIMAL(9,2))                  AS no_show_rate_pct,
    rank() OVER (PARTITION BY department_id ORDER BY 1.0 * booked / NULLIF(available_slots, 0) DESC)
                                                                                          AS rank_in_department_by_booking_utilisation,
    ntile(4) OVER (ORDER BY 1.0 * booked / NULLIF(available_slots, 0), doctor_id)         AS network_booking_utilisation_quartile
FROM combined
ORDER BY doctor_id;


CREATE OR REPLACE VIEW analysis_department_utilisation AS
WITH slots AS (
    SELECT department_id, count(*) AS available_slots, sum(slot_length_minutes) AS slot_minutes,
           count(DISTINCT doctor_id) AS doctors
    FROM fact_schedule_slot
    GROUP BY department_id
),
bookings AS (
    SELECT department_id, count(*) AS booked, sum(is_completed) AS completed,
           sum(CASE WHEN is_completed = 1 THEN consultation_duration_minutes END) AS consultation_minutes
    FROM fact_appointment
    GROUP BY department_id
)
SELECT
    d.department_id,
    d.department_name,
    coalesce(s.doctors, 0)                                                                AS doctors_with_slots,
    coalesce(s.available_slots, 0)                                                        AS available_slots,
    coalesce(k.booked, 0)                                                                 AS booked,
    coalesce(k.completed, 0)                                                              AS completed,
    CAST(round(100.0 * k.booked / NULLIF(s.available_slots, 0), 2) AS DECIMAL(9,2))       AS booking_utilisation_pct,
    CAST(round(100.0 * k.completed / NULLIF(s.available_slots, 0), 2) AS DECIMAL(9,2))    AS attended_utilisation_pct,
    CAST(round(100.0 * k.consultation_minutes / NULLIF(s.slot_minutes, 0), 2) AS DECIMAL(9,2))
                                                                                          AS clinical_time_utilisation_pct
FROM dim_department AS d
LEFT JOIN slots    AS s ON s.department_id = d.department_id
LEFT JOIN bookings AS k ON k.department_id = d.department_id
ORDER BY d.department_id;
