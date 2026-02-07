CREATE TABLE IF NOT EXISTS technicians (
    id UUID PRIMARY KEY,
    employee_code TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'ON_LEAVE', 'INACTIVE')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS technician_service_areas (
    technician_id UUID NOT NULL REFERENCES technicians(id) ON DELETE CASCADE,
    zip_code TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (technician_id, zip_code)
);

CREATE TABLE IF NOT EXISTS technician_specialties (
    technician_id UUID NOT NULL REFERENCES technicians(id) ON DELETE CASCADE,
    appliance_type TEXT NOT NULL,
    cert_level TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (technician_id, appliance_type)
);

CREATE TABLE IF NOT EXISTS technician_availability_slots (
    id UUID PRIMARY KEY,
    technician_id UUID NOT NULL REFERENCES technicians(id) ON DELETE CASCADE,
    start_at TIMESTAMPTZ NOT NULL,
    end_at TIMESTAMPTZ NOT NULL,
    is_bookable BOOLEAN NOT NULL DEFAULT TRUE,
    capacity INTEGER NOT NULL DEFAULT 1 CHECK (capacity > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (end_at > start_at)
);

CREATE TABLE IF NOT EXISTS appointments (
    id UUID PRIMARY KEY,
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    technician_id UUID NOT NULL REFERENCES technicians(id) ON DELETE RESTRICT,
    customer_name TEXT NOT NULL,
    customer_phone TEXT,
    scheduled_start TIMESTAMPTZ NOT NULL,
    scheduled_end TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('SCHEDULED', 'CONFIRMED', 'COMPLETED', 'CANCELLED', 'NO_SHOW')),
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (scheduled_end > scheduled_start)
);

CREATE INDEX IF NOT EXISTS idx_service_areas_zip_code
    ON technician_service_areas (zip_code);

CREATE INDEX IF NOT EXISTS idx_specialties_appliance_type
    ON technician_specialties (appliance_type);

CREATE INDEX IF NOT EXISTS idx_availability_technician_start
    ON technician_availability_slots (technician_id, start_at);

CREATE INDEX IF NOT EXISTS idx_appointments_case_id
    ON appointments (case_id);

CREATE INDEX IF NOT EXISTS idx_appointments_technician_start
    ON appointments (technician_id, scheduled_start);

CREATE INDEX IF NOT EXISTS idx_appointments_status_start
    ON appointments (status, scheduled_start);
