from __future__ import annotations

from typing import Optional
import re

from app.models.schemas import VoiceSessionRecord

def parse_email(text: str) -> Optional[str]:
    match = re.search(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b", text)
    return match.group(0) if match else None


def parse_phone(text: str) -> Optional[str]:
    spoken = _normalize_spoken_digits(text)
    if spoken:
        return spoken
    match = re.search(
        r"\b(?:\+?1[\s\-]?)?(?:\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{4})\b",
        text,
    )
    return match.group(0).strip() if match else None


def _normalize_spoken_digits(text: str) -> Optional[str]:
    lower = text.lower()
    if not any(token in lower for token in ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "oh")):
        return None
    mapping = {
        "zero": "0",
        "oh": "0",
        "one": "1",
        "two": "2",
        "three": "3",
        "four": "4",
        "five": "5",
        "six": "6",
        "seven": "7",
        "eight": "8",
        "nine": "9",
    }
    tokens = re.findall(r"[a-zA-Z']+", lower)
    digits = []
    for token in tokens:
        if token in mapping:
            digits.append(mapping[token])
        elif token.isdigit():
            digits.append(token)
    if not digits:
        return None
    joined = "".join(digits)
    if len(joined) >= 10:
        return joined[-10:]
    return None


def parse_zip(text: str) -> Optional[str]:
    match = re.search(r"\b\d{5}(?:-\d{4})?\b", text)
    return match.group(0)[:10] if match else None


def parse_time_window(text: str) -> Optional[str]:
    lower = text.lower()
    windows = (
        "tomorrow morning",
        "tomorrow afternoon",
        "tomorrow evening",
        "tomorrow night",
        "today morning",
        "today afternoon",
        "today evening",
        "today night",
        "this afternoon",
        "this evening",
        "this morning",
        "this night",
    )
    for window in windows:
        if window in lower:
            return window
    if "morning" in lower:
        return "morning"
    if "afternoon" in lower:
        return "afternoon"
    if "evening" in lower:
        return "evening"
    if "tonight" in lower or "night" in lower:
        return "evening"
    if "anytime" in lower or "any time" in lower:
        return "anytime"
    if "next available" in lower or "earliest" in lower:
        return "anytime"
    if "tomorrow" in lower:
        return "tomorrow"
    if "today" in lower:
        return "today"
    if "this weekend" in lower or "weekend" in lower:
        return "weekend"
    if "next week" in lower:
        return "next week"
    return None


def is_strong_type_phrase(lower: str, appliance_type: str) -> bool:
    strong_markers = {
        "washer": ("front load", "top load", "washer dryer combo", "washer-dryer combo"),
        "dryer": ("gas dryer", "electric dryer", "heat pump dryer"),
        "refrigerator": ("french door", "side by side", "top freezer", "bottom freezer"),
        "dishwasher": ("drawer dishwasher", "built in dishwasher", "built-in dishwasher"),
        "range": ("dual fuel range", "induction range", "gas range"),
        "cooktop": ("induction cooktop", "gas cooktop", "smooth top cooktop"),
        "oven": ("single wall oven", "double wall oven", "convection oven"),
    }
    return any(marker in lower for marker in strong_markers.get(appliance_type, ()))


def is_strong_control_phrase(lower: str) -> bool:
    return any(
        marker in lower
        for marker in ("touch panel", "touchscreen", "touch screen", "analog knob", "digital knob")
    )


def is_strong_display_phrase(lower: str) -> bool:
    return any(
        marker in lower
        for marker in ("no display", "without display", "error code", "has display", "display screen")
    )


def extract_profile_rules(text: str, existing_type: Optional[str]) -> dict:
    candidate: dict = {"confidence": {}}
    lower = text.lower()

    inferred_type = infer_appliance_type(text)
    if inferred_type != "appliance":
        candidate["appliance_type"] = inferred_type
        candidate["confidence"]["appliance_type"] = (
            "strong" if is_strong_type_phrase(lower, inferred_type) else "weak"
        )

    inferred_subtype = infer_appliance_subtype(existing_type or inferred_type, text)
    if inferred_subtype:
        candidate["appliance_subtype"] = inferred_subtype
        candidate["confidence"]["appliance_subtype"] = "strong"
        if not candidate.get("appliance_type") or candidate["appliance_type"] == "appliance":
            inferred_from_subtype = infer_type_from_subtype(inferred_subtype)
            if inferred_from_subtype:
                candidate["appliance_type"] = inferred_from_subtype
                candidate["confidence"]["appliance_type"] = "strong"

    inferred_control = infer_control_type(text)
    if inferred_control:
        candidate["control_type"] = inferred_control
        candidate["confidence"]["control_type"] = (
            "strong" if is_strong_control_phrase(lower) else "weak"
        )

    inferred_has_display = infer_has_display(text)
    if inferred_has_display is not None:
        candidate["has_display"] = inferred_has_display
        candidate["confidence"]["has_display"] = (
            "strong" if is_strong_display_phrase(lower) else "weak"
        )
    return candidate


def normalize_profile_candidate(candidate: dict) -> dict:
    if not isinstance(candidate, dict):
        return {}
    normalized: dict = {}
    appliance = candidate.get("appliance_type")
    if isinstance(appliance, str):
        value = appliance.strip().lower().replace(" ", "_")
        if value in {
            "refrigerator",
            "washer",
            "dryer",
            "dishwasher",
            "oven",
            "microwave",
            "range",
            "cooktop",
            "freezer",
            "garbage_disposal",
            "appliance",
        }:
            normalized["appliance_type"] = value

    subtype = candidate.get("appliance_subtype")
    if isinstance(subtype, str):
        normalized["appliance_subtype"] = subtype.strip().lower().replace(" ", "_")

    control = candidate.get("control_type")
    if isinstance(control, str):
        value = control.strip().lower().replace(" ", "_")
        if value in {"analog_knob", "button_led", "touch_panel", "hybrid_knob_digital"}:
            normalized["control_type"] = value

    has_display = candidate.get("has_display")
    if isinstance(has_display, bool):
        normalized["has_display"] = has_display

    confidence = candidate.get("confidence")
    if isinstance(confidence, dict):
        allowed = {"low", "medium", "high"}
        normalized_conf = {}
        for key in ("appliance_type", "appliance_subtype", "control_type", "has_display"):
            value = confidence.get(key)
            if isinstance(value, str) and value.strip().lower() in allowed:
                normalized_conf[key] = value.strip().lower()
        if normalized_conf:
            normalized["confidence"] = normalized_conf
    return normalized


def merge_profile(
    session: VoiceSessionRecord, candidate: dict, source: str
) -> None:
    if not candidate:
        return
    confidence = candidate.get("confidence", {})

    def _field_conf(field: str) -> str:
        if source == "rules":
            value = confidence.get(field, "weak")
            return value if value in {"strong", "weak"} else "weak"
        value = confidence.get(field, "medium")
        if value not in {"low", "medium", "high"}:
            return "medium"
        return value

    existing_strength = {
        "appliance_type": "strong"
        if is_strong_type_phrase(
            (session.pending_issue_description or "").lower(),
            session.pending_appliance_type or "",
        )
        else ("weak" if session.pending_appliance_type else "none"),
        "appliance_subtype": "strong" if session.pending_appliance_subtype else "none",
        "control_type": "weak" if session.pending_control_type else "none",
        "has_display": "weak" if session.pending_has_display is not None else "none",
    }

    appliance = candidate.get("appliance_type")
    if appliance and is_type_compatible_with_current_profile(session, appliance):
        if source == "rules":
            if (
                not session.pending_appliance_type
                or session.pending_appliance_type == "appliance"
                or existing_strength["appliance_type"] == "weak"
            ):
                session.pending_appliance_type = appliance
        else:
            if (
                existing_strength["appliance_type"] == "none"
                or (
                    existing_strength["appliance_type"] == "weak"
                    and _field_conf("appliance_type") == "high"
                )
            ):
                session.pending_appliance_type = appliance

    subtype = candidate.get("appliance_subtype")
    if subtype and is_subtype_compatible(subtype, session.pending_appliance_type):
        if source == "rules":
            if not session.pending_appliance_subtype:
                session.pending_appliance_subtype = subtype
        else:
            if (
                not session.pending_appliance_subtype
                or (
                    existing_strength["appliance_subtype"] == "none"
                    and _field_conf("appliance_subtype") == "high"
                )
            ):
                session.pending_appliance_subtype = subtype

    control = candidate.get("control_type")
    if control:
        if source == "rules":
            if not session.pending_control_type:
                session.pending_control_type = control
        else:
            if (
                not session.pending_control_type
                or (
                    existing_strength["control_type"] == "weak"
                    and _field_conf("control_type") == "high"
                )
            ):
                session.pending_control_type = control

    if candidate.get("has_display") is not None:
        if source == "rules":
            if session.pending_has_display is None:
                session.pending_has_display = bool(candidate["has_display"])
        else:
            if session.pending_has_display is None or (
                existing_strength["has_display"] == "weak"
                and _field_conf("has_display") == "high"
            ):
                session.pending_has_display = bool(candidate["has_display"])


def derive_capabilities(session: VoiceSessionRecord) -> dict[str, bool]:
    return build_capability_flags(
        session.pending_appliance_type,
        session.pending_appliance_subtype,
        session.pending_control_type,
        session.pending_has_display,
    )


def build_capability_flags(
    appliance_type: Optional[str],
    appliance_subtype: Optional[str],
    control_type: Optional[str],
    has_display: Optional[bool],
) -> dict[str, bool]:
    appliance = (appliance_type or "").strip().lower()
    subtype = (appliance_subtype or "").strip().lower()
    control = (control_type or "").strip().lower()

    is_combo_unit = subtype == "washer_dryer_combo"
    is_gas = subtype in {"gas", "gas_range", "dual_fuel"} or (
        appliance in {"range", "cooktop"} and subtype == "gas"
    )
    is_induction = subtype == "induction" or subtype == "induction_range"
    is_front_load = subtype == "front_load"
    needs_venting = appliance == "dryer" and subtype in {"gas", "electric"}
    supports_error_codes = bool(has_display) or control in {
        "button_led",
        "touch_panel",
        "hybrid_knob_digital",
    }

    return {
        "supports_error_codes": supports_error_codes,
        "is_combo_unit": is_combo_unit,
        "is_gas": is_gas,
        "is_induction": is_induction,
        "is_front_load": is_front_load,
        "needs_venting": needs_venting,
    }


def infer_appliance_type(text: str) -> str:
    lower = text.lower()
    synonym_map = {
        "washing machine": "washer",
        "fridge": "refrigerator",
        "stove": "range",
        "rubbish": "garbage_disposal",
    }
    if "washer fluid" in lower:
        return "appliance"
    for phrase, mapped in synonym_map.items():
        if phrase in lower:
            return mapped
    for item in ("refrigerator", "fridge", "washer", "dryer", "dishwasher", "oven"):
        if item in lower:
            if item == "fridge":
                return "refrigerator"
            return item
    for item in ("range", "cooktop", "microwave", "freezer", "garbage disposal"):
        if item in lower:
            if item == "garbage disposal":
                return "garbage_disposal"
            return item
    return "appliance"


def infer_type_from_subtype(subtype: str) -> Optional[str]:
    if subtype in {"front_load", "top_load", "washer_dryer_combo"}:
        return "washer"
    if subtype in {"side_by_side", "french_door", "bottom_freezer"}:
        return "refrigerator"
    return None


def infer_appliance_subtype(appliance_type: Optional[str], text: str) -> Optional[str]:
    lower = text.lower()
    appliance = (appliance_type or "").lower()
    subtype_map = {
        "washer": ("front_load", "top_load", "washer_dryer_combo"),
        "dryer": ("gas", "electric", "heat_pump"),
        "refrigerator": ("top_freezer", "bottom_freezer", "side_by_side", "french_door"),
        "dishwasher": ("built_in_standard", "portable", "drawer_dishwasher"),
        "range": ("gas", "electric_smooth_top", "induction", "dual_fuel"),
        "cooktop": ("gas", "electric_smooth_top", "induction"),
        "oven": ("single_wall_oven", "double_wall_oven", "convection_oven"),
    }
    options = subtype_map.get(appliance, ())
    for subtype in options:
        words = subtype.replace("_", " ")
        if words in lower or subtype in lower:
            return subtype

    heuristics = {
        "side by side": "side_by_side",
        "french door": "french_door",
        "front load": "front_load",
        "top load": "top_load",
        "heat pump": "heat_pump",
        "dual fuel": "dual_fuel",
        "smooth top": "electric_smooth_top",
        "convection": "convection_oven",
        "double oven": "double_wall_oven",
    }
    for phrase, mapped in heuristics.items():
        if phrase in lower and mapped in options:
            return mapped
    return None


def infer_control_type(text: str) -> Optional[str]:
    lower = text.lower()
    if "touch panel" in lower or "touchscreen" in lower or "touch screen" in lower:
        return "touch_panel"
    if "button" in lower and ("led" in lower or "display" in lower):
        return "button_led"
    if "led" in lower or "display" in lower:
        return "button_led"
    if "knob" in lower and ("digital" in lower or "display" in lower):
        return "hybrid_knob_digital"
    if "knob" in lower or "dial" in lower or "analog" in lower:
        return "analog_knob"
    return None


def infer_has_display(text: str) -> Optional[bool]:
    lower = text.lower()
    has_display_cues = (
        "display",
        "screen",
        "error code",
        "code ",
        "led",
        "lcd",
    )
    no_display_cues = ("no display", "without display", "no screen", "analog only")
    if any(cue in lower for cue in no_display_cues):
        return False
    if any(cue in lower for cue in has_display_cues):
        return True
    return None


def is_subtype_compatible(subtype: str, appliance_type: Optional[str]) -> bool:
    if not subtype:
        return True
    if not appliance_type or appliance_type == "appliance":
        return True
    return subtype in {
        "washer": {"front_load", "top_load", "washer_dryer_combo"},
        "dryer": {"gas", "electric", "heat_pump"},
        "refrigerator": {"top_freezer", "bottom_freezer", "side_by_side", "french_door"},
        "dishwasher": {"built_in_standard", "portable", "drawer_dishwasher"},
        "range": {"gas", "electric_smooth_top", "induction", "dual_fuel"},
        "cooktop": {"gas", "electric_smooth_top", "induction"},
        "oven": {"single_wall_oven", "double_wall_oven", "convection_oven"},
    }.get(appliance_type, set())


def is_type_compatible_with_current_profile(
    session: VoiceSessionRecord, appliance_type: str
) -> bool:
    subtype = session.pending_appliance_subtype
    if not subtype:
        return True
    return is_subtype_compatible(subtype, appliance_type)
