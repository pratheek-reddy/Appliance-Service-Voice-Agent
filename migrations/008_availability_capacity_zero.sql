DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'technician_availability_slots_capacity_check'
    ) THEN
        ALTER TABLE technician_availability_slots
            DROP CONSTRAINT technician_availability_slots_capacity_check;
    END IF;
END
$$;

ALTER TABLE technician_availability_slots
    ADD CONSTRAINT technician_availability_slots_capacity_check
    CHECK (capacity >= 0);
