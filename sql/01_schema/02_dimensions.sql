-- =====================================================================================================
-- Module 7 - SQL Business Analytics: dimension tables (star schema)
-- Built from the staging views. Simulation parameters (branch and department demand weights) and the
-- data_provenance label are not carried into the dimensions; provenance is checked on the staging views.
-- =====================================================================================================

-- One row per calendar date of 2025 (the appointment year). booked_date is NOT linked to this table:
-- bookings start in 2024, so it stays an attribute of fact_appointment.
-- Operating day = a date with at least one scheduled doctor slot in this dataset.
CREATE TABLE dim_date (
    date_key          DATE PRIMARY KEY,
    year              INTEGER NOT NULL,
    quarter           INTEGER NOT NULL,
    month             INTEGER NOT NULL,
    month_name        VARCHAR NOT NULL,
    month_start       DATE    NOT NULL,
    iso_year          INTEGER NOT NULL,   -- ISO-8601 year of iso_week (2025-12-29..31 belong to 2026-W01)
    iso_week          INTEGER NOT NULL,
    iso_day_of_week   INTEGER NOT NULL,   -- 1 = Monday ... 7 = Sunday
    weekday_name      VARCHAR NOT NULL,
    is_saturday       INTEGER NOT NULL,
    is_sunday         INTEGER NOT NULL,
    is_operating_day  INTEGER NOT NULL
);

INSERT INTO dim_date
WITH calendar AS (
    SELECT CAST(d AS DATE) AS date_key
    FROM generate_series(DATE '2025-01-01', DATE '2025-12-31', INTERVAL 1 DAY) AS t(d)
),
operating AS (
    SELECT DISTINCT appointment_date AS date_key
    FROM stg_doctor_schedules
)
SELECT
    c.date_key,
    year(c.date_key),
    quarter(c.date_key),
    month(c.date_key),
    monthname(c.date_key),
    CAST(date_trunc('month', c.date_key) AS DATE),
    isoyear(c.date_key),
    weekofyear(c.date_key),
    isodow(c.date_key),
    dayname(c.date_key),
    CASE WHEN isodow(c.date_key) = 6 THEN 1 ELSE 0 END,
    CASE WHEN isodow(c.date_key) = 7 THEN 1 ELSE 0 END,
    CASE WHEN o.date_key IS NOT NULL THEN 1 ELSE 0 END
FROM calendar AS c
LEFT JOIN operating AS o ON o.date_key = c.date_key
ORDER BY c.date_key;

CREATE TABLE dim_branch (
    branch_id    VARCHAR PRIMARY KEY,
    branch_name  VARCHAR NOT NULL UNIQUE,
    timezone     VARCHAR NOT NULL
);

INSERT INTO dim_branch
SELECT branch_id, branch_name, timezone
FROM stg_branches
ORDER BY branch_id;

CREATE TABLE dim_department (
    department_id          VARCHAR PRIMARY KEY,
    department_name        VARCHAR NOT NULL UNIQUE,
    standard_duration_min  INTEGER NOT NULL,
    tariff_min_lkr         DECIMAL(12,2) NOT NULL,
    tariff_max_lkr         DECIMAL(12,2) NOT NULL
);

INSERT INTO dim_department
SELECT department_id, department_name, standard_duration_min, tariff_min_lkr, tariff_max_lkr
FROM stg_departments
ORDER BY department_id;

CREATE TABLE dim_doctor (
    doctor_id          VARCHAR PRIMARY KEY,
    doctor_name        VARCHAR NOT NULL,   -- synthetic label, not a real person
    branch_id          VARCHAR NOT NULL REFERENCES dim_branch (branch_id),
    department_id      VARCHAR NOT NULL REFERENCES dim_department (department_id),
    years_experience   INTEGER NOT NULL,
    experience_band    VARCHAR NOT NULL,
    employment_status  VARCHAR NOT NULL
);

INSERT INTO dim_doctor
SELECT
    doctor_id,
    doctor_name,
    branch_id,
    department_id,
    years_experience,
    CASE
        WHEN years_experience < 5  THEN '0-4 years'
        WHEN years_experience < 10 THEN '5-9 years'
        WHEN years_experience < 15 THEN '10-14 years'
        ELSE '15+ years'
    END,
    employment_status
FROM stg_doctors
ORDER BY doctor_id;

-- Age is the static value recorded in patients.csv; it is not recalculated at each appointment date.
CREATE TABLE dim_patient (
    patient_id         VARCHAR PRIMARY KEY,
    age                INTEGER NOT NULL,
    age_band           VARCHAR NOT NULL,
    gender             VARCHAR NOT NULL,
    insurance_type     VARCHAR NOT NULL,
    home_branch_id     VARCHAR NOT NULL REFERENCES dim_branch (branch_id),
    registration_date  DATE    NOT NULL
);

INSERT INTO dim_patient
SELECT patient_id, age, age_band, gender, insurance_type, home_branch_id, created_date
FROM stg_patients
ORDER BY patient_id;
