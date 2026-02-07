BEGIN;

WITH tech_seed(tech_idx, employee_code, full_name, phone, email, status) AS (
    VALUES
        (1, 'EMP-301', 'Ava Patel',   '+1-555-1001', 'ava.patel@shs.local',   'ACTIVE'),
        (2, 'EMP-302', 'Noah Kim',    '+1-555-1002', 'noah.kim@shs.local',    'ACTIVE'),
        (3, 'EMP-303', 'Mia Johnson', '+1-555-1003', 'mia.johnson@shs.local', 'ACTIVE'),
        (4, 'EMP-304', 'Liam Chen',   '+1-555-1004', 'liam.chen@shs.local',   'ACTIVE'),
        (5, 'EMP-305', 'Emma Singh',  '+1-555-1005', 'emma.singh@shs.local',  'ACTIVE'),
        (6, 'EMP-306', 'Ethan Cruz',  '+1-555-1006', 'ethan.cruz@shs.local',  'ACTIVE'),
        (7, 'EMP-307', 'Olivia Gray', '+1-555-1007', 'olivia.gray@shs.local', 'ON_LEAVE'),
        (8, 'EMP-308', 'Lucas Reed',  '+1-555-1008', 'lucas.reed@shs.local',  'ACTIVE'),
        (9, 'EMP-309', 'Sophia Khan', '+1-555-1009', 'sophia.khan@shs.local', 'ACTIVE'),
        (10,'EMP-310', 'Mason Lee',   '+1-555-1010', 'mason.lee@shs.local',   'ACTIVE'),
        (11,'EMP-311', 'Harper Diaz', '+1-555-1011', 'harper.diaz@shs.local', 'ACTIVE'),
        (12,'EMP-312', 'Caleb Brooks','+1-555-1012', 'caleb.brooks@shs.local','ACTIVE'),
        (13,'EMP-313', 'Zoe Carter',  '+1-555-1013', 'zoe.carter@shs.local',  'ACTIVE'),
        (14,'EMP-314', 'Nina Flores', '+1-555-1014', 'nina.flores@shs.local', 'ACTIVE'),
        (15,'EMP-315', 'Owen Price',  '+1-555-1015', 'owen.price@shs.local',  'ACTIVE'),
        (16,'EMP-316', 'Riley Stone', '+1-555-1016', 'riley.stone@shs.local', 'ACTIVE'),
        (17,'EMP-317', 'Jules Park',  '+1-555-1017', 'jules.park@shs.local',  'ACTIVE'),
        (18,'EMP-318', 'Iris Nguyen', '+1-555-1018', 'iris.nguyen@shs.local', 'ACTIVE')
)
INSERT INTO technicians (id, employee_code, full_name, phone, email, status)
SELECT
    (
        substr(md5('tech-' || tech_idx), 1, 8) || '-' ||
        substr(md5('tech-' || tech_idx), 9, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 13, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 17, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 21, 12)
    )::uuid AS id,
    employee_code,
    full_name,
    phone,
    email,
    status
FROM tech_seed
ON CONFLICT (id) DO NOTHING;

WITH base_zips(zip_code, city, state, region_name, nearby_zips) AS (
    VALUES
        ('75001','Addison','TX','Dallas-Fort Worth', ARRAY['75006','75007']),
        ('10010','New York','NY','NYC-Manhattan', ARRAY['10011','10012']),
        ('60611','Chicago','IL','Chicago-North', ARRAY['60610','60614']),
        ('30301','Atlanta','GA','Atlanta-Metro', ARRAY['30303','30305']),
        ('94107','San Francisco','CA','SF-Bay', ARRAY['94103','94110']),
        ('78701','Austin','TX','Austin-Metro', ARRAY['78702','78703']),
        ('33101','Miami','FL','Miami-Dade', ARRAY['33102','33109']),
        ('90210','Beverly Hills','CA','LA-West', ARRAY['90211','90212'])
),
tech_zip AS (
    SELECT
        t.tech_idx,
        b.zip_code AS base_zip,
        b.city,
        b.state,
        b.region_name,
        unnest(ARRAY[b.zip_code] || b.nearby_zips) AS zip_code
    FROM (SELECT generate_series(1, 18) AS tech_idx) t
    JOIN base_zips b
      ON b.zip_code = (ARRAY['75001','10010','60611','30301','94107','78701','33101','90210'])[((t.tech_idx - 1) % 8) + 1]
)
INSERT INTO technician_service_areas (technician_id, zip_code, city, state, region_name)
SELECT
    (
        substr(md5('tech-' || tech_idx), 1, 8) || '-' ||
        substr(md5('tech-' || tech_idx), 9, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 13, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 17, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 21, 12)
    )::uuid,
    zip_code,
    city,
    state,
    region_name
FROM tech_zip
ON CONFLICT (technician_id, zip_code) DO NOTHING;

WITH tech_specs AS (
    SELECT
        t.tech_idx,
        spec.appliance_type
    FROM (SELECT generate_series(1, 10) AS tech_idx) t
    CROSS JOIN LATERAL unnest(ARRAY[
        (ARRAY['washer','dryer','refrigerator','dishwasher','oven','microwave','cooktop','freezer'])[((t.tech_idx - 1) % 8) + 1],
        (ARRAY['washer','dryer','refrigerator','dishwasher','oven','microwave','cooktop','freezer'])[(t.tech_idx % 8) + 1]
    ]) AS spec(appliance_type)
    UNION ALL
    SELECT
        t.tech_idx,
        spec.appliance_type
    FROM (SELECT generate_series(11, 18) AS tech_idx) t
    CROSS JOIN LATERAL unnest(ARRAY['washer','dryer','refrigerator','dishwasher','oven','microwave','cooktop','freezer']) AS spec(appliance_type)
)
INSERT INTO technician_specialties (technician_id, appliance_type, cert_level)
SELECT
    (
        substr(md5('tech-' || tech_idx), 1, 8) || '-' ||
        substr(md5('tech-' || tech_idx), 9, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 13, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 17, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 21, 12)
    )::uuid,
    appliance_type,
    CASE WHEN tech_idx % 3 = 0 THEN 'L3' WHEN tech_idx % 2 = 0 THEN 'L2' ELSE 'L1' END AS cert_level
FROM tech_specs
ON CONFLICT (technician_id, appliance_type) DO NOTHING;

WITH slot_seed AS (
    SELECT
        tech_idx,
        day_offset,
        slot_idx,
        start_hour,
        end_hour
    FROM generate_series(1, 18) AS tech_idx
    CROSS JOIN LATERAL generate_series(0, 13) AS day_offset
    CROSS JOIN LATERAL (
        VALUES
            (1, 10, 12),
            (2, 13, 15),
            (3, 16, 18)
    ) AS slots(slot_idx, start_hour, end_hour)
)
INSERT INTO technician_availability_slots (
    id,
    technician_id,
    start_at,
    end_at,
    is_bookable,
    capacity
)
SELECT
    (
        substr(md5('slot-' || tech_idx || '-' || day_offset || '-' || slot_idx), 1, 8) || '-' ||
        substr(md5('slot-' || tech_idx || '-' || day_offset || '-' || slot_idx), 9, 4) || '-' ||
        substr(md5('slot-' || tech_idx || '-' || day_offset || '-' || slot_idx), 13, 4) || '-' ||
        substr(md5('slot-' || tech_idx || '-' || day_offset || '-' || slot_idx), 17, 4) || '-' ||
        substr(md5('slot-' || tech_idx || '-' || day_offset || '-' || slot_idx), 21, 12)
    )::uuid,
    (
        substr(md5('tech-' || tech_idx), 1, 8) || '-' ||
        substr(md5('tech-' || tech_idx), 9, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 13, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 17, 4) || '-' ||
        substr(md5('tech-' || tech_idx), 21, 12)
    )::uuid,
    date_trunc('day', NOW()) + (day_offset || ' days')::interval + (start_hour || ' hours')::interval,
    date_trunc('day', NOW()) + (day_offset || ' days')::interval + (end_hour || ' hours')::interval,
    TRUE,
    CASE WHEN tech_idx % 2 = 0 THEN 2 ELSE 1 END
FROM slot_seed
ON CONFLICT (id) DO NOTHING;

WITH case_seed AS (
    SELECT
        n,
        (ARRAY['washer','dryer','refrigerator','dishwasher','oven','microwave','cooktop','freezer'])[((n - 1) % 8) + 1] AS appliance_type,
        (ARRAY['75001','10010','60611','30301','94107','78701','33101','90210'])[((n - 1) % 8) + 1] AS zip_code
    FROM generate_series(1, 20) AS n
)
INSERT INTO cases (
    id,
    state,
    appliance_type,
    issue_description,
    zip_code,
    color,
    customer_id,
    created_at,
    updated_at
)
SELECT
    (
        substr(md5('case-seed-' || n), 1, 8) || '-' ||
        substr(md5('case-seed-' || n), 9, 4) || '-' ||
        substr(md5('case-seed-' || n), 13, 4) || '-' ||
        substr(md5('case-seed-' || n), 17, 4) || '-' ||
        substr(md5('case-seed-' || n), 21, 12)
    )::uuid,
    CASE
        WHEN n <= 10 THEN 'BOOKED'
        WHEN n <= 15 THEN 'READY_TO_BOOK'
        ELSE 'TROUBLESHOOTING'
    END,
    appliance_type,
    'Seed case #' || n || ': customer reports intermittent failure and unusual noise.',
    zip_code,
    NULL,
    'customer-' || lpad(n::text, 3, '0'),
    NOW() - ((20 - n) || ' hours')::interval,
    NOW() - ((20 - n) || ' hours')::interval
FROM case_seed
ON CONFLICT (id) DO NOTHING;

WITH appt_seed AS (
    SELECT generate_series(1, 10) AS n
)
INSERT INTO appointments (
    id,
    case_id,
    technician_id,
    customer_name,
    customer_phone,
    scheduled_start,
    scheduled_end,
    status,
    notes
)
SELECT
    (
        substr(md5('appt-seed-' || n), 1, 8) || '-' ||
        substr(md5('appt-seed-' || n), 9, 4) || '-' ||
        substr(md5('appt-seed-' || n), 13, 4) || '-' ||
        substr(md5('appt-seed-' || n), 17, 4) || '-' ||
        substr(md5('appt-seed-' || n), 21, 12)
    )::uuid,
    (
        substr(md5('case-seed-' || n), 1, 8) || '-' ||
        substr(md5('case-seed-' || n), 9, 4) || '-' ||
        substr(md5('case-seed-' || n), 13, 4) || '-' ||
        substr(md5('case-seed-' || n), 17, 4) || '-' ||
        substr(md5('case-seed-' || n), 21, 12)
    )::uuid,
    (
        substr(md5('tech-' || (((n - 1) % 10) + 1)), 1, 8) || '-' ||
        substr(md5('tech-' || (((n - 1) % 10) + 1)), 9, 4) || '-' ||
        substr(md5('tech-' || (((n - 1) % 10) + 1)), 13, 4) || '-' ||
        substr(md5('tech-' || (((n - 1) % 10) + 1)), 17, 4) || '-' ||
        substr(md5('tech-' || (((n - 1) % 10) + 1)), 21, 12)
    )::uuid,
    'Customer ' || n,
    '+1-555-20' || lpad(n::text, 2, '0'),
    date_trunc('day', NOW()) + ((n % 14) || ' days')::interval + INTERVAL '09:00',
    date_trunc('day', NOW()) + ((n % 14) || ' days')::interval + INTERVAL '10:30',
    CASE WHEN n % 4 = 0 THEN 'CONFIRMED' ELSE 'SCHEDULED' END,
    'Demo seeded appointment for case #' || n
FROM appt_seed
ON CONFLICT (id) DO NOTHING;

COMMIT;
