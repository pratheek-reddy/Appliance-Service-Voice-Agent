ALTER TABLE technician_service_areas
    ADD COLUMN IF NOT EXISTS city TEXT,
    ADD COLUMN IF NOT EXISTS state TEXT,
    ADD COLUMN IF NOT EXISTS region_name TEXT;

CREATE INDEX IF NOT EXISTS idx_service_areas_city_state
    ON technician_service_areas (city, state);
