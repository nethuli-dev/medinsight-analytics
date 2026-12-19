-- =====================================================================================================
-- Module 7 - SQL Business Analytics: model data-quality checks
-- One view, dq_model_checks, over the dimension and fact tables (grains, no lost or duplicated rows).
-- Each row is one named check with its number of violations (expected 0).
-- src/sql_analytics.py runs these after the star schema is built; any violation stops the run and nothing
--   is published.
-- =====================================================================================================

CREATE OR REPLACE VIEW dq_model_checks AS

-- ------------------------------------------------------------------------- model: grains (no lost or duplicated rows)
SELECT 'M01' AS check_id, 'model' AS layer, 'dim_date has one row per day of 2025 (365)' AS check_name,
       (SELECT abs(count(*) - 365) + (count(*) - count(DISTINCT date_key)) FROM dim_date) AS violations
UNION ALL
SELECT 'M02', 'model', 'operating days are exactly the dates with scheduled slots',
       (SELECT count(*) FROM dim_date d
        WHERE d.is_operating_day <> CASE WHEN EXISTS (SELECT 1 FROM stg_doctor_schedules s
                                                      WHERE s.appointment_date = d.date_key) THEN 1 ELSE 0 END)
UNION ALL
SELECT 'M03', 'model', 'every booking falls on an operating day',
       (SELECT count(*) FROM fact_appointment f JOIN dim_date d ON d.date_key = f.appointment_date
        WHERE d.is_operating_day = 0)
UNION ALL
SELECT 'M04', 'model', 'dimension rows equal source rows (branch, department, doctor, patient)',
       (SELECT abs((SELECT count(*) FROM dim_branch)     - (SELECT count(*) FROM stg_branches))
             + abs((SELECT count(*) FROM dim_department) - (SELECT count(*) FROM stg_departments))
             + abs((SELECT count(*) FROM dim_doctor)     - (SELECT count(*) FROM stg_doctors))
             + abs((SELECT count(*) FROM dim_patient)    - (SELECT count(*) FROM stg_patients)))
UNION ALL
SELECT 'M05', 'model', 'fact_appointment has one row per source appointment',
       (SELECT abs((SELECT count(*) FROM fact_appointment) - (SELECT count(*) FROM stg_appointments)))
UNION ALL
SELECT 'M06', 'model', 'fact_payment has one row per source payment',
       (SELECT abs((SELECT count(*) FROM fact_payment) - (SELECT count(*) FROM stg_payments)))
UNION ALL
SELECT 'M07', 'model', 'fact_satisfaction has one row per source response',
       (SELECT abs((SELECT count(*) FROM fact_satisfaction) - (SELECT count(*) FROM stg_satisfaction)))
UNION ALL
SELECT 'M08', 'model', 'fact_schedule_slot has one row per source slot',
       (SELECT abs((SELECT count(*) FROM fact_schedule_slot) - (SELECT count(*) FROM stg_doctor_schedules)))
UNION ALL
SELECT 'M09', 'model', 'every booking occupies exactly one slot',
       (SELECT abs((SELECT count(*) FROM fact_schedule_slot WHERE is_booked = 1)
                   - (SELECT count(*) FROM fact_appointment)))
     + (SELECT count(*) FROM fact_appointment f WHERE NOT EXISTS
            (SELECT 1 FROM fact_schedule_slot s WHERE s.booked_appointment_id = f.appointment_id))
UNION ALL
SELECT 'M10', 'model', 'status flags: exactly one per booking, matching status',
       (SELECT count(*) FROM fact_appointment
        WHERE is_completed + is_no_show + is_cancelled <> 1
           OR is_completed <> CASE WHEN status = 'Completed' THEN 1 ELSE 0 END
           OR is_no_show   <> CASE WHEN status = 'No Show'   THEN 1 ELSE 0 END
           OR is_cancelled <> CASE WHEN status = 'Cancelled' THEN 1 ELSE 0 END)
UNION ALL
SELECT 'M11', 'model', 'every booking has a lead-time band',
       (SELECT count(*) FROM fact_appointment WHERE lead_time_band IS NULL)
UNION ALL
SELECT 'M12', 'model', 'payment totals in fact_payment equal the source (billed, collected)',
       (SELECT CASE WHEN (SELECT sum(billed_amount_lkr) FROM fact_payment)
                         = (SELECT sum(billed_amount_lkr) FROM stg_payments) THEN 0 ELSE 1 END
             + CASE WHEN (SELECT sum(amount_collected_lkr) FROM fact_payment)
                         = (SELECT sum(amount_collected_lkr) FROM stg_payments) THEN 0 ELSE 1 END)
UNION ALL
SELECT 'M13', 'model', 'pending equals billed minus collected',
       (SELECT count(*) FROM fact_payment WHERE pending_amount_lkr <> billed_amount_lkr - amount_collected_lkr)
UNION ALL
SELECT 'M14', 'model', 'payment and survey dimension keys equal their booking''s',
       (SELECT count(*) FROM fact_payment p JOIN fact_appointment a ON a.appointment_id = p.appointment_id
        WHERE p.patient_id <> a.patient_id OR p.doctor_id <> a.doctor_id OR p.branch_id <> a.branch_id
           OR p.department_id <> a.department_id OR p.visit_date <> a.appointment_date)
     + (SELECT count(*) FROM fact_satisfaction s JOIN fact_appointment a ON a.appointment_id = s.appointment_id
        WHERE s.patient_id <> a.patient_id OR s.doctor_id <> a.doctor_id OR s.branch_id <> a.branch_id
           OR s.department_id <> a.department_id OR s.visit_date <> a.appointment_date)
UNION ALL
SELECT 'M15', 'model', 'slot booking status equals the booked appointment''s status',
       (SELECT count(*) FROM fact_schedule_slot s JOIN fact_appointment a ON a.appointment_id = s.booked_appointment_id
        WHERE s.booking_status <> a.status OR s.is_completed <> a.is_completed)
     + (SELECT count(*) FROM fact_schedule_slot
        WHERE booked_appointment_id IS NULL AND (booking_status IS NOT NULL OR is_booked <> 0 OR is_completed <> 0));
