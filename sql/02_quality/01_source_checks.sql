-- =====================================================================================================
-- Module 7 - SQL Business Analytics: source data-quality checks
-- One view, dq_source_checks, over the staging views only (keys, relationships, business rules).
-- Each row is one named check with its number of violations (expected 0).
-- src/sql_analytics.py runs these right after the staging views and BEFORE any dimension or fact table is
--   built, so every violation is reported by name; any violation stops the run and nothing is published.
-- =====================================================================================================

CREATE OR REPLACE VIEW dq_source_checks AS

-- ------------------------------------------------------------------------- source: primary keys
SELECT 'S01' AS check_id, 'source' AS layer, 'appointments.appointment_id is unique and not null' AS check_name,
       (SELECT count(*) - count(DISTINCT appointment_id) + count(*) FILTER (WHERE appointment_id IS NULL)
        FROM stg_appointments) AS violations
UNION ALL
SELECT 'S02', 'source', 'patients.patient_id is unique and not null',
       (SELECT count(*) - count(DISTINCT patient_id) + count(*) FILTER (WHERE patient_id IS NULL) FROM stg_patients)
UNION ALL
SELECT 'S03', 'source', 'doctors.doctor_id is unique and not null',
       (SELECT count(*) - count(DISTINCT doctor_id) + count(*) FILTER (WHERE doctor_id IS NULL) FROM stg_doctors)
UNION ALL
SELECT 'S04', 'source', 'branches.branch_id is unique and not null',
       (SELECT count(*) - count(DISTINCT branch_id) + count(*) FILTER (WHERE branch_id IS NULL) FROM stg_branches)
UNION ALL
SELECT 'S05', 'source', 'departments.department_id is unique and not null',
       (SELECT count(*) - count(DISTINCT department_id) + count(*) FILTER (WHERE department_id IS NULL)
        FROM stg_departments)
UNION ALL
SELECT 'S06', 'source', 'payments.payment_id is unique and not null',
       (SELECT count(*) - count(DISTINCT payment_id) + count(*) FILTER (WHERE payment_id IS NULL) FROM stg_payments)
UNION ALL
SELECT 'S07', 'source', 'satisfaction.satisfaction_id is unique and not null',
       (SELECT count(*) - count(DISTINCT satisfaction_id) + count(*) FILTER (WHERE satisfaction_id IS NULL)
        FROM stg_satisfaction)
UNION ALL
SELECT 'S08', 'source', 'doctor_schedules (doctor_id, appointment_date, scheduled_minute) is unique',
       (SELECT count(*) FROM (SELECT doctor_id, appointment_date, scheduled_minute FROM stg_doctor_schedules
                              GROUP BY doctor_id, appointment_date, scheduled_minute HAVING count(*) > 1))
UNION ALL
SELECT 'S09', 'source', 'capacity_audit (branch_id, department_id) is unique',
       (SELECT count(*) FROM (SELECT branch_id, department_id FROM stg_capacity_audit
                              GROUP BY branch_id, department_id HAVING count(*) > 1))
UNION ALL
SELECT 'S10', 'source', 'at most one payment per appointment',
       (SELECT count(*) - count(DISTINCT appointment_id) FROM stg_payments)
UNION ALL
SELECT 'S11', 'source', 'at most one survey response per appointment',
       (SELECT count(*) - count(DISTINCT appointment_id) FROM stg_satisfaction)

-- ------------------------------------------------------------------------- source: foreign keys
UNION ALL
SELECT 'S12', 'source', 'appointments.patient_id exists in patients',
       (SELECT count(*) FROM stg_appointments a WHERE NOT EXISTS
            (SELECT 1 FROM stg_patients p WHERE p.patient_id = a.patient_id))
UNION ALL
SELECT 'S13', 'source', 'appointments.doctor_id exists in doctors',
       (SELECT count(*) FROM stg_appointments a WHERE NOT EXISTS
            (SELECT 1 FROM stg_doctors d WHERE d.doctor_id = a.doctor_id))
UNION ALL
SELECT 'S14', 'source', 'appointments.branch_id exists in branches',
       (SELECT count(*) FROM stg_appointments a WHERE NOT EXISTS
            (SELECT 1 FROM stg_branches b WHERE b.branch_id = a.branch_id))
UNION ALL
SELECT 'S15', 'source', 'appointments.department_id exists in departments',
       (SELECT count(*) FROM stg_appointments a WHERE NOT EXISTS
            (SELECT 1 FROM stg_departments d WHERE d.department_id = a.department_id))
UNION ALL
SELECT 'S16', 'source', 'patients.home_branch_id exists in branches',
       (SELECT count(*) FROM stg_patients p WHERE NOT EXISTS
            (SELECT 1 FROM stg_branches b WHERE b.branch_id = p.home_branch_id))
UNION ALL
SELECT 'S17', 'source', 'doctors.branch_id and doctors.department_id exist',
       (SELECT count(*) FROM stg_doctors d
        WHERE NOT EXISTS (SELECT 1 FROM stg_branches b WHERE b.branch_id = d.branch_id)
           OR NOT EXISTS (SELECT 1 FROM stg_departments x WHERE x.department_id = d.department_id))
UNION ALL
SELECT 'S18', 'source', 'doctor_schedules.doctor_id exists in doctors',
       (SELECT count(*) FROM stg_doctor_schedules s WHERE NOT EXISTS
            (SELECT 1 FROM stg_doctors d WHERE d.doctor_id = s.doctor_id))
UNION ALL
SELECT 'S19', 'source', 'payments.appointment_id exists in appointments',
       (SELECT count(*) FROM stg_payments p WHERE NOT EXISTS
            (SELECT 1 FROM stg_appointments a WHERE a.appointment_id = p.appointment_id))
UNION ALL
SELECT 'S20', 'source', 'satisfaction.appointment_id exists in appointments',
       (SELECT count(*) FROM stg_satisfaction s WHERE NOT EXISTS
            (SELECT 1 FROM stg_appointments a WHERE a.appointment_id = s.appointment_id))
UNION ALL
SELECT 'S21', 'source', 'capacity_audit branch and department exist',
       (SELECT count(*) FROM stg_capacity_audit c
        WHERE NOT EXISTS (SELECT 1 FROM stg_branches b WHERE b.branch_id = c.branch_id)
           OR NOT EXISTS (SELECT 1 FROM stg_departments d WHERE d.department_id = c.department_id))

-- ------------------------------------------------------------------------- source: consistency between tables
UNION ALL
SELECT 'S22', 'source', 'appointment branch and department equal the doctor''s',
       (SELECT count(*) FROM stg_appointments a JOIN stg_doctors d ON d.doctor_id = a.doctor_id
        WHERE a.branch_id <> d.branch_id OR a.department_id <> d.department_id)
UNION ALL
SELECT 'S23', 'source', 'schedule branch and department equal the doctor''s',
       (SELECT count(*) FROM stg_doctor_schedules s JOIN stg_doctors d ON d.doctor_id = s.doctor_id
        WHERE s.branch_id <> d.branch_id OR s.department_id <> d.department_id)
UNION ALL
SELECT 'S24', 'source', 'payment patient, branch and department equal the appointment''s',
       (SELECT count(*) FROM stg_payments p JOIN stg_appointments a ON a.appointment_id = p.appointment_id
        WHERE p.patient_id <> a.patient_id OR p.branch_id <> a.branch_id OR p.department_id <> a.department_id)
UNION ALL
SELECT 'S25', 'source', 'survey patient, branch and department equal the appointment''s',
       (SELECT count(*) FROM stg_satisfaction s JOIN stg_appointments a ON a.appointment_id = s.appointment_id
        WHERE s.patient_id <> a.patient_id OR s.branch_id <> a.branch_id OR s.department_id <> a.department_id)

-- ------------------------------------------------------------------------- source: appointment status
UNION ALL
SELECT 'S26', 'source', 'status is Completed, No Show or Cancelled',
       (SELECT count(*) FROM stg_appointments
        WHERE status IS NULL OR status NOT IN ('Completed', 'No Show', 'Cancelled'))
UNION ALL
SELECT 'S27', 'source', 'visit timings present for every completed booking and for no other',
       (SELECT count(*) FROM stg_appointments
        WHERE (status = 'Completed') <> (arrival_time IS NOT NULL AND arrival_deviation_minutes IS NOT NULL
                                         AND consultation_start_time IS NOT NULL AND consultation_end_time IS NOT NULL
                                         AND waiting_time_minutes IS NOT NULL
                                         AND consultation_duration_minutes IS NOT NULL)
           OR (status <> 'Completed' AND (arrival_time IS NOT NULL OR arrival_deviation_minutes IS NOT NULL
                                          OR consultation_start_time IS NOT NULL OR consultation_end_time IS NOT NULL
                                          OR waiting_time_minutes IS NOT NULL
                                          OR consultation_duration_minutes IS NOT NULL)))
UNION ALL
SELECT 'S28', 'source', 'payments exist only for completed bookings',
       (SELECT count(*) FROM stg_payments p JOIN stg_appointments a ON a.appointment_id = p.appointment_id
        WHERE a.status <> 'Completed')
UNION ALL
SELECT 'S29', 'source', 'every completed booking has a payment',
       (SELECT count(*) FROM stg_appointments a WHERE a.status = 'Completed' AND NOT EXISTS
            (SELECT 1 FROM stg_payments p WHERE p.appointment_id = a.appointment_id))
UNION ALL
SELECT 'S30', 'source', 'survey responses exist only for completed bookings',
       (SELECT count(*) FROM stg_satisfaction s JOIN stg_appointments a ON a.appointment_id = s.appointment_id
        WHERE a.status <> 'Completed')

-- ------------------------------------------------------------------------- source: dates and times
UNION ALL
SELECT 'S31', 'source', 'booked_date is not after appointment_date',
       (SELECT count(*) FROM stg_appointments WHERE booked_date > appointment_date)
UNION ALL
SELECT 'S32', 'source', 'lead_time_days equals the days from booking to appointment',
       (SELECT count(*) FROM stg_appointments
        WHERE lead_time_days IS DISTINCT FROM date_diff('day', booked_date, appointment_date))
UNION ALL
SELECT 'S33', 'source', 'lead_time_days is between 0 and 90 (the range of the lead-time bands)',
       (SELECT count(*) FROM stg_appointments WHERE lead_time_days NOT BETWEEN 0 AND 90)
UNION ALL
SELECT 'S34', 'source', 'month, weekday_name and day_type agree with appointment_date',
       (SELECT count(*) FROM stg_appointments
        WHERE month <> month(appointment_date) OR weekday_name <> dayname(appointment_date)
           OR day_type <> CASE WHEN isodow(appointment_date) = 6 THEN 'Saturday' ELSE 'Weekday' END)
UNION ALL
SELECT 'S35', 'source', 'appointment and schedule dates fall in 2025',
       (SELECT count(*) FROM stg_appointments WHERE appointment_date NOT BETWEEN DATE '2025-01-01' AND DATE '2025-12-31')
     + (SELECT count(*) FROM stg_doctor_schedules
        WHERE appointment_date NOT BETWEEN DATE '2025-01-01' AND DATE '2025-12-31')
UNION ALL
SELECT 'S36', 'source', 'no appointment before the patient''s registration date',
       (SELECT count(*) FROM stg_appointments a JOIN stg_patients p ON p.patient_id = a.patient_id
        WHERE a.appointment_date < p.created_date)
UNION ALL
SELECT 'S37', 'source', 'consultation_duration_minutes equals end time minus start time',
       (SELECT count(*) FROM stg_appointments
        WHERE status = 'Completed'
          AND (consultation_end_time < consultation_start_time
               OR consultation_duration_minutes
                  <> date_diff('minute', consultation_start_time, consultation_end_time)))
UNION ALL
SELECT 'S38', 'source', 'arrival_deviation_minutes equals arrival time minus scheduled time',
       (SELECT count(*) FROM stg_appointments
        WHERE status = 'Completed'
          AND arrival_deviation_minutes <> date_diff('minute', scheduled_time, arrival_time))
UNION ALL
SELECT 'S39', 'source', 'schedule scheduled_time equals scheduled_minute',
       (SELECT count(*) FROM stg_doctor_schedules
        WHERE hour(scheduled_time) * 60 + minute(scheduled_time) <> scheduled_minute)

-- ------------------------------------------------------------------------- source: money and surveys
UNION ALL
SELECT 'S40', 'source', 'payment_status is Paid or Pending',
       (SELECT count(*) FROM stg_payments WHERE payment_status IS NULL OR payment_status NOT IN ('Paid', 'Pending'))
UNION ALL
SELECT 'S41', 'source', 'amounts are not negative and collected does not exceed billed',
       (SELECT count(*) FROM stg_payments
        WHERE billed_amount_lkr < 0 OR amount_collected_lkr < 0 OR amount_collected_lkr > billed_amount_lkr)
UNION ALL
SELECT 'S42', 'source', 'Paid is collected in full; Pending has nothing collected',
       (SELECT count(*) FROM stg_payments
        WHERE (payment_status = 'Paid' AND amount_collected_lkr <> billed_amount_lkr)
           OR (payment_status = 'Pending' AND amount_collected_lkr <> 0))
UNION ALL
SELECT 'S43', 'source', 'billed amount is within the department tariff range',
       (SELECT count(*) FROM stg_payments p JOIN stg_departments d ON d.department_id = p.department_id
        WHERE p.billed_amount_lkr NOT BETWEEN d.tariff_min_lkr AND d.tariff_max_lkr)
UNION ALL
SELECT 'S44', 'source', 'satisfaction_score is between 1 and 5',
       (SELECT count(*) FROM stg_satisfaction WHERE satisfaction_score NOT BETWEEN 1 AND 5)

-- ------------------------------------------------------------------------- source: capacity
UNION ALL
SELECT 'S45', 'source', 'every appointment matches a scheduled slot of its doctor',
       (SELECT count(*) FROM stg_appointments a WHERE NOT EXISTS
            (SELECT 1 FROM stg_doctor_schedules s
             WHERE s.doctor_id = a.doctor_id AND s.appointment_date = a.appointment_date
               AND s.scheduled_time = a.scheduled_time))
UNION ALL
SELECT 'S46', 'source', 'no slot is booked more than once',
       (SELECT count(*) FROM (SELECT doctor_id, appointment_date, scheduled_time FROM stg_appointments
                              GROUP BY doctor_id, appointment_date, scheduled_time HAVING count(*) > 1))
UNION ALL
SELECT 'S47', 'source', 'capacity_audit equals the schedule slots and bookings per branch and department',
       (SELECT count(*) FROM stg_capacity_audit c
        LEFT JOIN (SELECT branch_id, department_id, count(*) AS n FROM stg_doctor_schedules
                   GROUP BY branch_id, department_id) s
               ON s.branch_id = c.branch_id AND s.department_id = c.department_id
        LEFT JOIN (SELECT branch_id, department_id, count(*) AS n FROM stg_appointments
                   GROUP BY branch_id, department_id) a
               ON a.branch_id = c.branch_id AND a.department_id = c.department_id
        WHERE c.available_slots IS DISTINCT FROM s.n
           OR c.planned_appointments IS DISTINCT FROM a.n
           OR c.capacity_margin IS DISTINCT FROM s.n - a.n)
     + (SELECT abs((SELECT count(*) FROM stg_capacity_audit)
                   - (SELECT count(*) FROM (SELECT DISTINCT branch_id, department_id FROM stg_doctor_schedules))))
UNION ALL
SELECT 'S48', 'source', 'every record table is labelled SYNTHETIC_SIMULATION',
       (SELECT count(*) FROM stg_appointments     WHERE data_provenance IS DISTINCT FROM 'SYNTHETIC_SIMULATION')
     + (SELECT count(*) FROM stg_patients         WHERE data_provenance IS DISTINCT FROM 'SYNTHETIC_SIMULATION')
     + (SELECT count(*) FROM stg_doctors          WHERE data_provenance IS DISTINCT FROM 'SYNTHETIC_SIMULATION')
     + (SELECT count(*) FROM stg_branches         WHERE data_provenance IS DISTINCT FROM 'SYNTHETIC_SIMULATION')
     + (SELECT count(*) FROM stg_departments      WHERE data_provenance IS DISTINCT FROM 'SYNTHETIC_SIMULATION')
     + (SELECT count(*) FROM stg_doctor_schedules WHERE data_provenance IS DISTINCT FROM 'SYNTHETIC_SIMULATION')
     + (SELECT count(*) FROM stg_payments         WHERE data_provenance IS DISTINCT FROM 'SYNTHETIC_SIMULATION')
     + (SELECT count(*) FROM stg_satisfaction     WHERE data_provenance IS DISTINCT FROM 'SYNTHETIC_SIMULATION')

-- ------------------------------------------------------------------------- source: rules added after the Step 7.4 review
-- Definitions come from the generator (notebooks/01_data_generation.ipynb), docs/MODULE3_DATA_DICTIONARY.md and
-- the Module 3 quality rules; none are invented here.
UNION ALL
SELECT 'S49', 'source', 'slots start on the 30-minute grid from 08:00; last start 15:30 (Saturday 12:30)',
       (SELECT count(*) FROM stg_doctor_schedules
        WHERE scheduled_minute % 30 <> 0
           OR scheduled_minute < 480
           OR scheduled_minute > CASE WHEN isodow(appointment_date) = 6 THEN 750 ELSE 930 END)
UNION ALL
SELECT 'S50', 'source', 'age is between 0 and 110 and matches age_band (0-17, 18-34, 35-49, 50-64, 65+)',
       (SELECT count(*) FROM stg_patients
        WHERE age NOT BETWEEN 0 AND 110
           OR age_band IS DISTINCT FROM CASE WHEN age <= 17 THEN '0-17'
                                             WHEN age <= 34 THEN '18-34'
                                             WHEN age <= 49 THEN '35-49'
                                             WHEN age <= 64 THEN '50-64'
                                             ELSE '65+' END)
UNION ALL
SELECT 'S51', 'source', 'gender, insurance_type, payment_method and feedback_channel use the documented values',
       (SELECT count(*) FROM stg_patients
        WHERE gender IS NULL OR gender NOT IN ('Female', 'Male', 'Other / Prefer not to say')
           OR insurance_type IS NULL OR insurance_type NOT IN ('Insured', 'Self-pay'))
     + (SELECT count(*) FROM stg_payments
        WHERE payment_method IS NULL OR payment_method NOT IN ('Cash', 'Card', 'Bank transfer', 'Insurance claim'))
     + (SELECT count(*) FROM stg_satisfaction
        WHERE feedback_channel IS NULL OR feedback_channel NOT IN ('SMS survey', 'Email survey', 'In-app survey'))
UNION ALL
SELECT 'S52', 'source', 'waiting and consultation minutes are not negative (NULL allowed for non-completed bookings)',
       (SELECT count(*) FROM stg_appointments
        WHERE waiting_time_minutes < 0 OR consultation_duration_minutes < 0);
