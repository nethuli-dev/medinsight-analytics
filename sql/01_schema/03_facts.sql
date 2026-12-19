-- =====================================================================================================
-- Module 7 - SQL Business Analytics: fact tables (star schema)
--
-- Constraints here enforce STRUCTURE only (primary keys, foreign keys, uniqueness, NOT NULL), so a
-- broken key stops the build. Business rules (allowed statuses, payment rules, time arithmetic, ...)
-- are reported by name in sql/02_quality/01_source_checks.sql and 02_model_checks.sql instead.
--
-- Joins that add attributes are LEFT JOINs: a missing parent can never silently drop a row; it leaves
-- a NULL key, which the NOT NULL / FOREIGN KEY constraints reject.
-- =====================================================================================================

-- Grain: one row per booking (100,000). Visit timings exist only for completed bookings.
CREATE TABLE fact_appointment (
    appointment_id                 VARCHAR PRIMARY KEY,
    patient_id                     VARCHAR NOT NULL REFERENCES dim_patient (patient_id),
    doctor_id                      VARCHAR NOT NULL REFERENCES dim_doctor (doctor_id),
    branch_id                      VARCHAR NOT NULL REFERENCES dim_branch (branch_id),
    department_id                  VARCHAR NOT NULL REFERENCES dim_department (department_id),
    appointment_date               DATE    NOT NULL REFERENCES dim_date (date_key),
    booked_date                    DATE    NOT NULL,   -- attribute only: bookings start in 2024
    lead_time_days                 INTEGER NOT NULL,
    lead_time_band                 VARCHAR,            -- NULL outside 0-90 days (reported by a quality check)
    scheduled_time                 TIME    NOT NULL,
    appointment_hour               INTEGER NOT NULL,
    status                         VARCHAR NOT NULL,
    is_completed                   INTEGER NOT NULL,
    is_no_show                     INTEGER NOT NULL,
    is_cancelled                   INTEGER NOT NULL,
    arrival_time                   TIME,
    arrival_deviation_minutes      DOUBLE,
    consultation_start_time        TIME,
    consultation_end_time          TIME,
    waiting_time_minutes           DOUBLE,
    consultation_duration_minutes  DOUBLE,
    sms_reminder_sent              BOOLEAN NOT NULL,   -- no timestamp: descriptive use only
    visit_reason                   VARCHAR NOT NULL,
    booked_at_home_branch          INTEGER NOT NULL
);

INSERT INTO fact_appointment
SELECT
    a.appointment_id,
    a.patient_id,
    a.doctor_id,
    a.branch_id,
    a.department_id,
    a.appointment_date,
    a.booked_date,
    a.lead_time_days,
    CASE
        WHEN a.lead_time_days = 0              THEN 'Same day'
        WHEN a.lead_time_days BETWEEN 1 AND 7  THEN '1-7 days'
        WHEN a.lead_time_days BETWEEN 8 AND 30 THEN '8-30 days'
        WHEN a.lead_time_days BETWEEN 31 AND 90 THEN '31-90 days'
    END,
    a.scheduled_time,
    hour(a.scheduled_time),
    a.status,
    CASE WHEN a.status = 'Completed' THEN 1 ELSE 0 END,
    CASE WHEN a.status = 'No Show'   THEN 1 ELSE 0 END,
    CASE WHEN a.status = 'Cancelled' THEN 1 ELSE 0 END,
    a.arrival_time,
    a.arrival_deviation_minutes,
    a.consultation_start_time,
    a.consultation_end_time,
    a.waiting_time_minutes,
    a.consultation_duration_minutes,
    a.sms_reminder_sent,
    a.visit_reason,
    CASE WHEN a.branch_id = p.home_branch_id THEN 1 ELSE 0 END
FROM stg_appointments AS a
LEFT JOIN stg_patients AS p ON p.patient_id = a.patient_id
ORDER BY a.appointment_id;

-- Grain: one row per payment = one per completed booking (86,887). There are no payment dates, so
-- revenue can only be assigned to the visit date. The dimension keys come from the booking, so the
-- table joins directly to every dimension; the quality checks confirm they equal the payment file's.
-- pending_amount_lkr is billed but not yet collected; it is NOT an overdue receivable.
CREATE TABLE fact_payment (
    payment_id            VARCHAR PRIMARY KEY,
    appointment_id        VARCHAR NOT NULL UNIQUE REFERENCES fact_appointment (appointment_id),
    patient_id            VARCHAR NOT NULL REFERENCES dim_patient (patient_id),
    doctor_id             VARCHAR NOT NULL REFERENCES dim_doctor (doctor_id),
    branch_id             VARCHAR NOT NULL REFERENCES dim_branch (branch_id),
    department_id         VARCHAR NOT NULL REFERENCES dim_department (department_id),
    visit_date            DATE    NOT NULL REFERENCES dim_date (date_key),
    payment_method        VARCHAR NOT NULL,
    payment_status        VARCHAR NOT NULL,
    billed_amount_lkr     DECIMAL(12,2) NOT NULL,
    amount_collected_lkr  DECIMAL(12,2) NOT NULL,
    pending_amount_lkr    DECIMAL(12,2) NOT NULL
);

INSERT INTO fact_payment
SELECT
    p.payment_id,
    p.appointment_id,
    a.patient_id,
    a.doctor_id,
    a.branch_id,
    a.department_id,
    a.appointment_date,
    p.payment_method,
    p.payment_status,
    p.billed_amount_lkr,
    p.amount_collected_lkr,
    p.billed_amount_lkr - p.amount_collected_lkr
FROM stg_payments AS p
LEFT JOIN fact_appointment AS a ON a.appointment_id = p.appointment_id
ORDER BY p.payment_id;

-- Grain: one row per survey response (29,704). Responses exist only for completed bookings, and only
-- about a third of them responded, so averages describe respondents, not all patients.
CREATE TABLE fact_satisfaction (
    satisfaction_id     VARCHAR PRIMARY KEY,
    appointment_id      VARCHAR NOT NULL UNIQUE REFERENCES fact_appointment (appointment_id),
    patient_id          VARCHAR NOT NULL REFERENCES dim_patient (patient_id),
    doctor_id           VARCHAR NOT NULL REFERENCES dim_doctor (doctor_id),
    branch_id           VARCHAR NOT NULL REFERENCES dim_branch (branch_id),
    department_id       VARCHAR NOT NULL REFERENCES dim_department (department_id),
    visit_date          DATE    NOT NULL REFERENCES dim_date (date_key),
    satisfaction_score  INTEGER NOT NULL,
    feedback_channel    VARCHAR NOT NULL
);

INSERT INTO fact_satisfaction
SELECT
    s.satisfaction_id,
    s.appointment_id,
    a.patient_id,
    a.doctor_id,
    a.branch_id,
    a.department_id,
    a.appointment_date,
    s.satisfaction_score,
    s.feedback_channel
FROM stg_satisfaction AS s
LEFT JOIN fact_appointment AS a ON a.appointment_id = s.appointment_id
ORDER BY s.satisfaction_id;

-- Grain: one row per bookable doctor slot (doctor x date x start time; 218,624). A slot holds at most
-- one booking: booked_appointment_id is UNIQUE, and a doubly booked slot would break the primary key.
-- slot_length_minutes = 30 is an ASSUMPTION taken from the 30-minute grid of start times; the source
-- has no slot-length column. It is used only for the clinical-time utilisation estimate.
CREATE TABLE fact_schedule_slot (
    doctor_id              VARCHAR NOT NULL REFERENCES dim_doctor (doctor_id),
    branch_id              VARCHAR NOT NULL REFERENCES dim_branch (branch_id),
    department_id          VARCHAR NOT NULL REFERENCES dim_department (department_id),
    slot_date              DATE    NOT NULL REFERENCES dim_date (date_key),
    slot_minute            INTEGER NOT NULL,   -- minutes after midnight
    slot_time              TIME    NOT NULL,
    slot_length_minutes    INTEGER NOT NULL,   -- 30: assumption, see above
    booked_appointment_id  VARCHAR UNIQUE REFERENCES fact_appointment (appointment_id),
    booking_status         VARCHAR,            -- NULL when the slot was not booked
    is_booked              INTEGER NOT NULL,
    is_completed           INTEGER NOT NULL,
    PRIMARY KEY (doctor_id, slot_date, slot_minute)
);

INSERT INTO fact_schedule_slot
SELECT
    s.doctor_id,
    s.branch_id,
    s.department_id,
    s.appointment_date,
    s.scheduled_minute,
    s.scheduled_time,
    30,
    a.appointment_id,
    a.status,
    CASE WHEN a.appointment_id IS NOT NULL THEN 1 ELSE 0 END,
    CASE WHEN a.status = 'Completed' THEN 1 ELSE 0 END
FROM stg_doctor_schedules AS s
LEFT JOIN fact_appointment AS a
       ON a.doctor_id = s.doctor_id
      AND a.appointment_date = s.appointment_date
      AND a.scheduled_time = s.scheduled_time
ORDER BY s.doctor_id, s.appointment_date, s.scheduled_minute;
