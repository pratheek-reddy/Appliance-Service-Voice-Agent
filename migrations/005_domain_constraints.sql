DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_cases_appliance_type'
    ) THEN
        ALTER TABLE cases
            ADD CONSTRAINT chk_cases_appliance_type
            CHECK (appliance_type IN (
                'refrigerator',
                'washer',
                'dryer',
                'dishwasher',
                'oven',
                'microwave',
                'range',
                'cooktop',
                'freezer',
                'garbage_disposal',
                'appliance'
            ));
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_specialties_appliance_type'
    ) THEN
        ALTER TABLE technician_specialties
            ADD CONSTRAINT chk_specialties_appliance_type
            CHECK (appliance_type IN (
                'refrigerator',
                'washer',
                'dryer',
                'dishwasher',
                'oven',
                'microwave',
                'range',
                'cooktop',
                'freezer',
                'garbage_disposal'
            ));
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_appointments_status_values'
    ) THEN
        ALTER TABLE appointments
            ADD CONSTRAINT chk_appointments_status_values
            CHECK (status IN ('SCHEDULED', 'CONFIRMED', 'COMPLETED', 'CANCELLED', 'NO_SHOW'));
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_technicians_status_values'
    ) THEN
        ALTER TABLE technicians
            ADD CONSTRAINT chk_technicians_status_values
            CHECK (status IN ('ACTIVE', 'ON_LEAVE', 'INACTIVE'));
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_appointments_time_window'
    ) THEN
        ALTER TABLE appointments
            ADD CONSTRAINT chk_appointments_time_window
            CHECK (scheduled_end > scheduled_start);
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'chk_availability_slots_time_window'
    ) THEN
        ALTER TABLE technician_availability_slots
            ADD CONSTRAINT chk_availability_slots_time_window
            CHECK (end_at > start_at);
    END IF;
END
$$;
