-- =====================================================================================================
-- Module 7 - SQL Business Analytics: staging layer
-- One typed view per committed synthetic CSV in data/raw/synthetic/ (nine views, no data copied).
--
-- * Every column type is declared explicitly (auto_detect = false); nothing is inferred.
-- * strict_mode = true: a malformed row stops the run instead of being skipped.
-- * Dates are ISO 'YYYY-MM-DD'; times are 'HH:MM' and load as TIME; empty fields load as NULL.
-- * Money is DECIMAL(12,2): every source amount has at most two decimals (checked in Step 7.1).
-- * The folder comes from the DuckDB variable raw_dir, set by src/sql_analytics.py as a bound
--   parameter. DuckDB itself is restricted to that folder, so no other file can be read.
-- * read_csv maps columns by position, so the runner also checks that each view's column names
--   equal the CSV header before anything else is built.
-- =====================================================================================================

CREATE OR REPLACE VIEW stg_branches AS
SELECT *
FROM read_csv(getvariable('raw_dir') || '/branches.csv',
    header = true, auto_detect = false, strict_mode = true, dateformat = '%Y-%m-%d',
    columns = {
        'branch_id': 'VARCHAR',
        'branch_name': 'VARCHAR',
        'branch_demand_weight': 'DOUBLE',
        'timezone': 'VARCHAR',
        'data_provenance': 'VARCHAR'
    });

CREATE OR REPLACE VIEW stg_departments AS
SELECT *
FROM read_csv(getvariable('raw_dir') || '/departments.csv',
    header = true, auto_detect = false, strict_mode = true, dateformat = '%Y-%m-%d',
    columns = {
        'department_id': 'VARCHAR',
        'department_name': 'VARCHAR',
        'demand_weight': 'DOUBLE',
        'standard_duration_min': 'INTEGER',
        'tariff_min_lkr': 'DECIMAL(12,2)',
        'tariff_max_lkr': 'DECIMAL(12,2)',
        'data_provenance': 'VARCHAR'
    });

CREATE OR REPLACE VIEW stg_patients AS
SELECT *
FROM read_csv(getvariable('raw_dir') || '/patients.csv',
    header = true, auto_detect = false, strict_mode = true, dateformat = '%Y-%m-%d',
    columns = {
        'patient_id': 'VARCHAR',
        'age': 'INTEGER',
        'age_band': 'VARCHAR',
        'gender': 'VARCHAR',
        'home_branch_id': 'VARCHAR',
        'insurance_type': 'VARCHAR',
        'created_date': 'DATE',
        'data_provenance': 'VARCHAR'
    });

CREATE OR REPLACE VIEW stg_doctors AS
SELECT *
FROM read_csv(getvariable('raw_dir') || '/doctors.csv',
    header = true, auto_detect = false, strict_mode = true, dateformat = '%Y-%m-%d',
    columns = {
        'doctor_id': 'VARCHAR',
        'doctor_name': 'VARCHAR',
        'branch_id': 'VARCHAR',
        'department_id': 'VARCHAR',
        'years_experience': 'INTEGER',
        'employment_status': 'VARCHAR',
        'data_provenance': 'VARCHAR'
    });

CREATE OR REPLACE VIEW stg_doctor_schedules AS
SELECT *
FROM read_csv(getvariable('raw_dir') || '/doctor_schedules.csv',
    header = true, auto_detect = false, strict_mode = true, dateformat = '%Y-%m-%d',
    columns = {
        'doctor_id': 'VARCHAR',
        'branch_id': 'VARCHAR',
        'department_id': 'VARCHAR',
        'appointment_date': 'DATE',
        'scheduled_minute': 'INTEGER',
        'scheduled_time': 'TIME',
        'data_provenance': 'VARCHAR'
    });

CREATE OR REPLACE VIEW stg_appointments AS
SELECT *
FROM read_csv(getvariable('raw_dir') || '/appointments.csv',
    header = true, auto_detect = false, strict_mode = true, dateformat = '%Y-%m-%d',
    columns = {
        'appointment_id': 'VARCHAR',
        'patient_id': 'VARCHAR',
        'doctor_id': 'VARCHAR',
        'branch_id': 'VARCHAR',
        'department_id': 'VARCHAR',
        'appointment_date': 'DATE',
        'booked_date': 'DATE',
        'lead_time_days': 'INTEGER',
        'scheduled_time': 'TIME',
        'arrival_time': 'TIME',
        'arrival_deviation_minutes': 'DOUBLE',
        'consultation_start_time': 'TIME',
        'consultation_end_time': 'TIME',
        'waiting_time_minutes': 'DOUBLE',
        'consultation_duration_minutes': 'DOUBLE',
        'status': 'VARCHAR',
        'sms_reminder_sent': 'BOOLEAN',
        'visit_reason': 'VARCHAR',
        'weekday_name': 'VARCHAR',
        'month': 'INTEGER',
        'day_type': 'VARCHAR',
        'data_provenance': 'VARCHAR'
    });

CREATE OR REPLACE VIEW stg_payments AS
SELECT *
FROM read_csv(getvariable('raw_dir') || '/payments.csv',
    header = true, auto_detect = false, strict_mode = true, dateformat = '%Y-%m-%d',
    columns = {
        'payment_id': 'VARCHAR',
        'appointment_id': 'VARCHAR',
        'patient_id': 'VARCHAR',
        'branch_id': 'VARCHAR',
        'department_id': 'VARCHAR',
        'payment_method': 'VARCHAR',
        'payment_status': 'VARCHAR',
        'billed_amount_lkr': 'DECIMAL(12,2)',
        'amount_collected_lkr': 'DECIMAL(12,2)',
        'data_provenance': 'VARCHAR'
    });

CREATE OR REPLACE VIEW stg_satisfaction AS
SELECT *
FROM read_csv(getvariable('raw_dir') || '/satisfaction.csv',
    header = true, auto_detect = false, strict_mode = true, dateformat = '%Y-%m-%d',
    columns = {
        'satisfaction_id': 'VARCHAR',
        'appointment_id': 'VARCHAR',
        'patient_id': 'VARCHAR',
        'branch_id': 'VARCHAR',
        'department_id': 'VARCHAR',
        'satisfaction_score': 'INTEGER',
        'feedback_channel': 'VARCHAR',
        'data_provenance': 'VARCHAR'
    });

-- Summary table from the simulation (no data_provenance column, as documented in README.md).
CREATE OR REPLACE VIEW stg_capacity_audit AS
SELECT *
FROM read_csv(getvariable('raw_dir') || '/capacity_audit.csv',
    header = true, auto_detect = false, strict_mode = true, dateformat = '%Y-%m-%d',
    columns = {
        'branch_id': 'VARCHAR',
        'department_id': 'VARCHAR',
        'planned_appointments': 'INTEGER',
        'available_slots': 'INTEGER',
        'capacity_margin': 'INTEGER'
    });
