-- =====================================================================================================
-- Module 7 - SQL Business Analytics: 05 no-show and cancellation analysis
-- Output: analysis_no_show_by_factor (one row per factor x category) -> no_show_by_factor.csv
--
-- DESCRIPTIVE ONLY: differences between groups (SMS reminder, demographics, branch, ...) are
-- associations in synthetic data, not causes. The SMS flag has no timestamp, so it is not known whether
-- the reminder was sent before the appointment.
-- Main no-show rate: no-shows / all bookings. Attended basis: no-shows / (completed + no-shows).
-- Age is the static value in patients.csv, not recalculated at each appointment.
-- "Appointment sequence in 2025" uses ROW_NUMBER over each patient's 2025 bookings ordered by APPOINTMENT
-- date and time (not by booking date), counting every status (completed, no-show and cancelled). Earlier
-- years are not in the data, so "first appointment in 2025" does not mean a new patient.
-- The note column repeats the descriptive, non-causal, synthetic-data caveat in the CSV itself.
-- Every category row is computed from the same 100,000 bookings, so each factor's rows add up to the total.
-- =====================================================================================================

CREATE OR REPLACE VIEW analysis_no_show_by_factor AS
WITH base AS (                                  -- one row per booking; dimension joins are many-to-one
    SELECT
        a.appointment_id, a.is_completed, a.is_no_show, a.is_cancelled,
        a.appointment_hour, a.sms_reminder_sent, a.booked_at_home_branch,
        b.branch_id, b.branch_name, x.department_id, x.department_name,
        t.iso_day_of_week, t.weekday_name,
        p.age_band, p.gender, p.insurance_type,
        d.experience_band,
        row_number() OVER (PARTITION BY a.patient_id
                           ORDER BY a.appointment_date, a.scheduled_time, a.appointment_id) AS booking_sequence
    FROM fact_appointment AS a
    JOIN dim_branch     AS b ON b.branch_id = a.branch_id
    JOIN dim_department AS x ON x.department_id = a.department_id
    JOIN dim_date       AS t ON t.date_key = a.appointment_date
    JOIN dim_patient    AS p ON p.patient_id = a.patient_id
    JOIN dim_doctor     AS d ON d.doctor_id = a.doctor_id
),
labelled AS (                                   -- factor_order and category_order fix the output order
    SELECT 1 AS factor_order, 'Branch' AS factor, branch_id AS category_order, branch_name AS category,
           is_completed, is_no_show, is_cancelled FROM base
    UNION ALL
    SELECT 2, 'Department', department_id, department_name, is_completed, is_no_show, is_cancelled FROM base
    UNION ALL
    SELECT 3, 'Weekday', CAST(iso_day_of_week AS VARCHAR), weekday_name, is_completed, is_no_show, is_cancelled FROM base
    UNION ALL
    SELECT 4, 'Appointment hour', lpad(CAST(appointment_hour AS VARCHAR), 2, '0'),
           lpad(CAST(appointment_hour AS VARCHAR), 2, '0') || ':00', is_completed, is_no_show, is_cancelled FROM base
    UNION ALL
    SELECT 5, 'Patient age band', age_band, age_band, is_completed, is_no_show, is_cancelled FROM base
    UNION ALL
    SELECT 6, 'Gender', gender, gender, is_completed, is_no_show, is_cancelled FROM base
    UNION ALL
    SELECT 7, 'Insurance type', insurance_type, insurance_type, is_completed, is_no_show, is_cancelled FROM base
    UNION ALL
    SELECT 8, 'SMS reminder sent (descriptive)', CASE WHEN sms_reminder_sent THEN '1' ELSE '2' END,
           CASE WHEN sms_reminder_sent THEN 'Yes' ELSE 'No' END, is_completed, is_no_show, is_cancelled FROM base
    UNION ALL
    SELECT 9, 'Booked at home branch', CAST(2 - booked_at_home_branch AS VARCHAR),
           CASE WHEN booked_at_home_branch = 1 THEN 'Yes' ELSE 'No' END, is_completed, is_no_show, is_cancelled FROM base
    UNION ALL
    SELECT 10, 'Appointment sequence in 2025', CASE WHEN booking_sequence = 1 THEN '1' ELSE '2' END,
           CASE WHEN booking_sequence = 1 THEN 'First appointment in 2025 (by appointment date)'
                ELSE 'Repeat appointment in 2025 (by appointment date)' END,
           is_completed, is_no_show, is_cancelled FROM base
    UNION ALL
    SELECT 11, 'Doctor experience band',
           CASE experience_band WHEN '0-4 years' THEN '1' WHEN '5-9 years' THEN '2' WHEN '10-14 years' THEN '3' ELSE '4' END,
           experience_band, is_completed, is_no_show, is_cancelled FROM base
),
overall AS (
    SELECT 1.0 * sum(is_no_show) / count(*) AS no_show_ratio FROM fact_appointment
),
grouped AS (
    SELECT factor_order, factor, category_order, category,
           count(*) AS bookings, sum(is_completed) AS completed, sum(is_no_show) AS no_shows,
           sum(is_cancelled) AS cancellations
    FROM labelled
    GROUP BY factor_order, factor, category_order, category
)
SELECT
    g.factor,
    g.category,
    g.bookings,
    g.completed,
    g.no_shows,
    g.cancellations,
    CAST(round(100.0 * g.no_shows / NULLIF(g.bookings, 0), 2) AS DECIMAL(9,2))                 AS no_show_rate_pct,
    CAST(round(100.0 * g.cancellations / NULLIF(g.bookings, 0), 2) AS DECIMAL(9,2))            AS cancellation_rate_pct,
    CAST(round(100.0 * g.no_shows / NULLIF(g.completed + g.no_shows, 0), 2) AS DECIMAL(9,2))   AS no_show_rate_attended_basis_pct,
    CAST(round(100.0 * (1.0 * g.no_shows / NULLIF(g.bookings, 0) - o.no_show_ratio), 2) AS DECIMAL(9,2))
                                                                                               AS no_show_rate_vs_overall_pp,
    'Descriptive association in synthetic data; not causal'                                     AS note
FROM grouped AS g
CROSS JOIN overall AS o
ORDER BY g.factor_order, g.category_order;
