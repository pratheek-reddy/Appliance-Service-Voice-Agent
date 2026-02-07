from app.services.appliance_profile import build_capability_flags


def test_build_capability_flags_for_gas_dryer_with_display() -> None:
    flags = build_capability_flags(
        appliance_type="dryer",
        appliance_subtype="gas",
        control_type="button_led",
        has_display=True,
    )
    assert flags["is_gas"] is True
    assert flags["needs_venting"] is True
    assert flags["supports_error_codes"] is True


def test_build_capability_flags_for_front_load_combo() -> None:
    flags = build_capability_flags(
        appliance_type="washer",
        appliance_subtype="front_load",
        control_type="analog_knob",
        has_display=False,
    )
    assert flags["is_front_load"] is True
    assert flags["is_combo_unit"] is False
    assert flags["supports_error_codes"] is False
