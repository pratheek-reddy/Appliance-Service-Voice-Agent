ALTER TABLE cases
    ADD COLUMN IF NOT EXISTS appliance_subtype TEXT NULL,
    ADD COLUMN IF NOT EXISTS control_type TEXT NULL,
    ADD COLUMN IF NOT EXISTS has_display BOOLEAN NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'chk_cases_control_type'
    ) THEN
        ALTER TABLE cases
            ADD CONSTRAINT chk_cases_control_type
            CHECK (
                control_type IS NULL OR control_type IN (
                    'analog_knob',
                    'button_led',
                    'touch_panel',
                    'hybrid_knob_digital'
                )
            );
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'chk_cases_appliance_subtype'
    ) THEN
        ALTER TABLE cases
            ADD CONSTRAINT chk_cases_appliance_subtype
            CHECK (
                appliance_subtype IS NULL OR (
                    (appliance_type = 'washer' AND appliance_subtype IN ('front_load', 'top_load', 'washer_dryer_combo')) OR
                    (appliance_type = 'dryer' AND appliance_subtype IN ('gas', 'electric', 'heat_pump')) OR
                    (appliance_type = 'refrigerator' AND appliance_subtype IN ('top_freezer', 'bottom_freezer', 'side_by_side', 'french_door')) OR
                    (appliance_type = 'dishwasher' AND appliance_subtype IN ('built_in_standard', 'portable', 'drawer_dishwasher')) OR
                    (appliance_type = 'range' AND appliance_subtype IN ('gas', 'electric_smooth_top', 'induction', 'dual_fuel')) OR
                    (appliance_type = 'cooktop' AND appliance_subtype IN ('gas', 'electric_smooth_top', 'induction')) OR
                    (appliance_type = 'oven' AND appliance_subtype IN ('single_wall_oven', 'double_wall_oven', 'convection_oven')) OR
                    (appliance_type IN ('microwave', 'freezer', 'garbage_disposal', 'appliance') AND appliance_subtype IS NULL)
                )
            );
    END IF;
END
$$;
