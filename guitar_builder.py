"""Fretwire's dependency-free parametric instrument layout engine."""

from __future__ import annotations

import argparse
import copy
import json
import math
from pathlib import Path
import sys
from typing import Any, Optional


ROOT = Path(__file__).resolve().parent
PRESET_PATH = ROOT / "presets" / "instruments.json"
SHAPE_PROFILE_PATH = ROOT / "presets" / "shape_profiles.json"
MAX_STRING_COUNT = 24
MAX_FRET_COUNT = 48


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def deep_merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def round_dim(value: float) -> float:
    return round(value, 4)


def damp_scale_ratio(
    scale_ratio: float,
    soft_limit_up: float,
    soft_limit_down: float,
    damping: float,
) -> float:
    if scale_ratio > soft_limit_up:
        return soft_limit_up + ((scale_ratio - soft_limit_up) * damping)
    if scale_ratio < soft_limit_down:
        return soft_limit_down + ((scale_ratio - soft_limit_down) * damping)
    return scale_ratio


def blended_scale(scale_ratio: float, weight: float) -> float:
    return 1.0 + (weight * (scale_ratio - 1.0))


def fret_position(scale_length_in: float, fret_number: int) -> float:
    return scale_length_in - (scale_length_in / (2 ** (fret_number / 12.0)))


def require_finite_number(
    value: Any, field_name: str, *, positive: bool = False
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"'{field_name}' must be a number.")
    try:
        number = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"'{field_name}' must be a finite number.") from exc
    if not math.isfinite(number):
        raise ValueError(f"'{field_name}' must be finite.")
    if positive and number <= 0:
        raise ValueError(f"'{field_name}' must be greater than zero.")
    return number


def require_integer(
    value: Any,
    field_name: str,
    *,
    minimum: int,
    maximum: Optional[int] = None,
) -> int:
    number = require_finite_number(value, field_name)
    if not number.is_integer():
        raise ValueError(f"'{field_name}' must be an integer.")
    integer = int(number)
    if integer < minimum:
        qualifier = "greater than zero" if minimum == 1 else f"at least {minimum}"
        raise ValueError(f"'{field_name}' must be {qualifier}.")
    if maximum is not None and integer > maximum:
        raise ValueError(f"'{field_name}' must not exceed {maximum}.")
    return integer


def validate_dimension_map(values: Any, field_name: str) -> None:
    if not isinstance(values, dict) or not values:
        raise ValueError(f"'{field_name}' must be a non-empty object of dimensions.")
    for key, value in values.items():
        require_finite_number(value, f"{field_name}.{key}", positive=True)


def validate_weight_map(values: Any, field_name: str) -> None:
    if not isinstance(values, dict):
        raise ValueError(f"'{field_name}' must be an object of scaling weights.")
    for key, value in values.items():
        weight = require_finite_number(value, f"{field_name}.{key}")
        if not 0.0 <= weight <= 1.0:
            raise ValueError(
                f"'{field_name}.{key}' must be between 0 and 1 inclusive."
            )


def validate_profile_definition(profile: Any, profile_type: str) -> None:
    if not isinstance(profile, dict):
        raise ValueError(f"The {profile_type} profile must be an object.")
    references = profile.get("reference_dimensions")
    validate_dimension_map(references, f"{profile_type} profile reference_dimensions")
    points = profile.get("points")
    if not isinstance(points, list) or not points:
        raise ValueError(f"The {profile_type} profile must contain at least one point.")

    names: set[str] = set()
    for index, point in enumerate(points):
        point_name = f"{profile_type} profile point {index}"
        if not isinstance(point, dict):
            raise ValueError(f"{point_name} must be an object.")
        name = point.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{point_name} must have a non-empty 'name'.")
        if name in names:
            raise ValueError(f"The {profile_type} profile repeats point name '{name}'.")
        names.add(name)

        anchor = point.get("x_anchor")
        if not isinstance(anchor, str) or not anchor:
            raise ValueError(f"{point_name} must have a valid 'x_anchor'.")
        reference_key = reference_dimension_key(profile_type, anchor)
        if reference_key not in references:
            raise ValueError(
                f"{point_name} requires reference dimension '{reference_key}'."
            )
        x_value = require_finite_number(point.get("x_in"), f"{point_name}.x_in")
        require_finite_number(point.get("y_in"), f"{point_name}.y_in")
        if x_value < 0:
            raise ValueError(f"'{point_name}.x_in' must be zero or greater.")


def validate_resolved_profile_points(
    points: dict[str, dict[str, float]], profile_type: str
) -> None:
    if not points:
        raise ValueError(f"The resolved {profile_type} profile has no points.")
    for point_name, point in points.items():
        x_value = require_finite_number(
            point.get("x_in"), f"resolved {profile_type} point '{point_name}'.x_in"
        )
        require_finite_number(
            point.get("y_in"), f"resolved {profile_type} point '{point_name}'.y_in"
        )
        if x_value < 0:
            raise ValueError(
                f"Resolved {profile_type} point '{point_name}' has a negative x coordinate."
            )


def build_core_request(args: argparse.Namespace) -> dict[str, Any]:
    request: dict[str, Any] = {}
    if args.preset:
        request["preset"] = args.preset
    if args.body_profile:
        request["body_profile"] = args.body_profile
    if args.headstock_profile:
        request["headstock_profile"] = args.headstock_profile
    if args.scale_length is not None:
        request["scale_length_in"] = args.scale_length
    if args.nut_width is not None:
        request["nut_width_in"] = args.nut_width
    if args.bridge_spacing is not None:
        request["bridge_string_spacing_in"] = args.bridge_spacing
    if args.strings is not None:
        request["strings"] = args.strings
    if args.fret_count is not None:
        request["fret_count"] = args.fret_count
    if args.neck_joint_fret is not None:
        request["neck_joint_fret"] = args.neck_joint_fret
    return request


def reference_dimension_key(profile_type: str, anchor: str) -> str:
    mapping = {
        ("body", "heel_width"): "heel_width_in",
        ("body", "upper_bout"): "upper_bout_in",
        ("body", "waist"): "waist_in",
        ("body", "lower_bout"): "lower_bout_in",
        ("headstock", "nut_width"): "nut_width_in",
        ("headstock", "headstock_width"): "headstock_width_in",
    }
    try:
        return mapping[(profile_type, anchor)]
    except KeyError as exc:
        raise ValueError(f"Unknown profile anchor '{anchor}' for '{profile_type}'.") from exc


def get_profile(
    profiles: dict[str, Any], profile_key: str, profile_type: str
) -> dict[str, Any]:
    if not isinstance(profile_key, str) or not profile_key:
        raise ValueError(f"The {profile_type} profile name must be a non-empty string.")
    if profile_key not in profiles:
        valid = ", ".join(sorted(profiles))
        raise ValueError(
            f"Unknown {profile_type} profile '{profile_key}'. Available profiles: {valid}"
        )
    profile = profiles[profile_key]
    validate_profile_definition(profile, profile_type)
    return profile


def resolve_profile_points(
    profiles: dict[str, Any],
    profile_key: str,
    profile_type: str,
    actual_anchors: dict[str, float],
    y_scale: float,
) -> dict[str, Any]:
    profile = get_profile(profiles, profile_key, profile_type)
    reference = profile["reference_dimensions"]
    y_scale_value = require_finite_number(y_scale, f"{profile_type} profile y scale", positive=True)
    for anchor_name, anchor_value in actual_anchors.items():
        require_finite_number(
            anchor_value,
            f"{profile_type} profile anchor '{anchor_name}'",
            positive=True,
        )
    resolved_points: dict[str, dict[str, float]] = {}
    for point in profile["points"]:
        anchor = point["x_anchor"]
        reference_key = reference_dimension_key(profile_type, anchor)
        if anchor not in actual_anchors:
            raise ValueError(
                f"The {profile_type} profile requires missing anchor '{anchor}'."
            )
        x_scale = actual_anchors[anchor] / float(reference[reference_key])
        resolved_x = float(point["x_in"]) * x_scale
        resolved_y = float(point["y_in"]) * y_scale_value
        require_finite_number(
            resolved_x, f"resolved {profile_type} point '{point['name']}'.x_in"
        )
        require_finite_number(
            resolved_y, f"resolved {profile_type} point '{point['name']}'.y_in"
        )
        resolved_points[point["name"]] = {
            "x_in": round_dim(resolved_x),
            "y_in": round_dim(resolved_y),
        }

    validate_resolved_profile_points(resolved_points, profile_type)
    return {"profile": profile_key, "points": resolved_points}


def resolve_instrument(
    spec_request: dict[str, Any],
    preset_data: dict[str, Any],
    shape_profiles: dict[str, Any],
) -> dict[str, Any]:
    defaults = preset_data["defaults"]
    preset_key = spec_request.get("preset", "strat")
    presets = preset_data["presets"]
    if not isinstance(preset_key, str) or not preset_key:
        raise ValueError("'preset' must be a non-empty string.")
    if preset_key not in presets:
        valid = ", ".join(sorted(presets))
        raise ValueError(f"Unknown preset '{preset_key}'. Available presets: {valid}")

    preset = presets[preset_key]
    resolved = deep_merge(preset, spec_request)

    body_weights = deep_merge(
        defaults["body_scaling_weights"],
        resolved.get("body_scaling_weights", {}),
    )
    neck_weights = deep_merge(
        defaults["neck_scaling_weights"],
        resolved.get("neck_scaling_weights", {}),
    )

    body_base = deep_merge(
        preset["body_base"],
        resolved.get("body_base_overrides", {}),
    )
    neck_base = deep_merge(
        preset["neck_base"],
        resolved.get("neck_base_overrides", {}),
    )

    scale_length_in = require_finite_number(
        resolved.get("scale_length_in"), "scale_length_in", positive=True
    )
    nut_width_in = require_finite_number(
        resolved.get("nut_width_in"), "nut_width_in", positive=True
    )
    bridge_string_spacing_in = require_finite_number(
        resolved.get("bridge_string_spacing_in"),
        "bridge_string_spacing_in",
        positive=True,
    )
    string_count = require_integer(
        resolved.get("strings"),
        "strings",
        minimum=1,
        maximum=MAX_STRING_COUNT,
    )
    fret_count = require_integer(
        resolved.get("fret_count"),
        "fret_count",
        minimum=1,
        maximum=MAX_FRET_COUNT,
    )
    neck_joint_fret = require_integer(
        resolved.get("neck_joint_fret"),
        "neck_joint_fret",
        minimum=0,
        maximum=fret_count,
    )

    if round_dim(scale_length_in) <= 0:
        raise ValueError("'scale_length_in' is too small at four-decimal precision.")
    if round_dim(nut_width_in) <= 0:
        raise ValueError("'nut_width_in' is too small at four-decimal precision.")
    if round_dim(bridge_string_spacing_in) <= 0:
        raise ValueError(
            "'bridge_string_spacing_in' is too small at four-decimal precision."
        )

    preset_scale_length = require_finite_number(
        preset.get("scale_length_in"),
        f"preset '{preset_key}'.scale_length_in",
        positive=True,
    )
    validate_dimension_map(body_base, "body_base")
    validate_dimension_map(neck_base, "neck_base")
    validate_weight_map(body_weights, "body_scaling_weights")
    validate_weight_map(neck_weights, "neck_scaling_weights")

    soft_limit_up = require_finite_number(
        defaults.get("scale_soft_limit_up"), "defaults.scale_soft_limit_up", positive=True
    )
    soft_limit_down = require_finite_number(
        defaults.get("scale_soft_limit_down"),
        "defaults.scale_soft_limit_down",
        positive=True,
    )
    damping = require_finite_number(
        defaults.get("scale_post_limit_damping"),
        "defaults.scale_post_limit_damping",
    )
    if soft_limit_down > soft_limit_up:
        raise ValueError(
            "'defaults.scale_soft_limit_down' must not exceed scale_soft_limit_up."
        )
    if not 0.0 <= damping <= 1.0:
        raise ValueError(
            "'defaults.scale_post_limit_damping' must be between 0 and 1 inclusive."
        )

    body_profile_key = resolved.get("body_profile")
    headstock_profile_key = resolved.get("headstock_profile")
    body_profile = get_profile(
        shape_profiles["body_profiles"], body_profile_key, "body"
    )
    headstock_profile = get_profile(
        shape_profiles["headstock_profiles"], headstock_profile_key, "headstock"
    )

    raw_scale_ratio = scale_length_in / preset_scale_length
    damped_ratio = damp_scale_ratio(
        raw_scale_ratio,
        soft_limit_up,
        soft_limit_down,
        damping,
    )
    require_finite_number(raw_scale_ratio, "raw_scale_ratio", positive=True)
    require_finite_number(damped_ratio, "damped_scale_ratio", positive=True)

    body: dict[str, float] = {}
    for key, base_value in body_base.items():
        weight = float(body_weights.get(key, 0.0))
        body[key] = round_dim(float(base_value) * blended_scale(damped_ratio, weight))

    neck: dict[str, float] = {}
    for key, base_value in neck_base.items():
        weight = float(neck_weights.get(key, 0.0))
        neck[key] = round_dim(float(base_value) * blended_scale(damped_ratio, weight))

    validate_dimension_map(body, "resolved body dimensions")
    validate_dimension_map(neck, "resolved neck dimensions")
    if nut_width_in > neck["heel_width_in"]:
        raise ValueError("'nut_width_in' must not exceed the resolved heel width.")
    if nut_width_in > neck["headstock_width_in"]:
        raise ValueError("'nut_width_in' must not exceed the resolved headstock width.")
    if bridge_string_spacing_in >= body["lower_bout_in"]:
        raise ValueError(
            "'bridge_string_spacing_in' must be smaller than the resolved lower bout."
        )

    fret_positions = {
        f"fret_{fret_number:02d}_in": round_dim(fret_position(scale_length_in, fret_number))
        for fret_number in range(1, fret_count + 1)
    }
    previous_position = 0.0
    for key, position in fret_positions.items():
        require_finite_number(position, key, positive=True)
        if position <= previous_position:
            raise ValueError(
                "'scale_length_in' is too small to produce distinct fret positions "
                "at four-decimal precision."
            )
        if position >= round_dim(scale_length_in):
            raise ValueError(f"'{key}' must remain below the scale length.")
        previous_position = position

    twelfth_fret_in = fret_positions["fret_12_in"] if fret_count >= 12 else None
    neck_joint_from_nut_in = round_dim(fret_position(scale_length_in, neck_joint_fret))

    notes: list[str] = []
    if abs(raw_scale_ratio - damped_ratio) > 0.01:
        notes.append(
            "Body growth has been softened past the ratio limit so long-scale variants stay visually believable."
        )
    if raw_scale_ratio >= 1.2:
        notes.append(
            "Check upper-horn balance with a printout or mockup before freezing the outline."
        )
    if bridge_string_spacing_in > 2.3:
        notes.append(
            "Wide bridge spacing may need a larger lower bout or a wider bridge placement zone."
        )

    body_point_set = resolve_profile_points(
        shape_profiles["body_profiles"],
        body_profile_key,
        "body",
        {
            "heel_width": neck["heel_width_in"],
            "upper_bout": body["upper_bout_in"],
            "waist": body["waist_in"],
            "lower_bout": body["lower_bout_in"],
        },
        body["length_in"]
        / float(body_profile["reference_dimensions"]["body_length_in"]),
    )
    headstock_point_set = resolve_profile_points(
        shape_profiles["headstock_profiles"],
        headstock_profile_key,
        "headstock",
        {
            "nut_width": round_dim(nut_width_in),
            "headstock_width": neck["headstock_width_in"],
        },
        neck["headstock_length_in"]
        / float(headstock_profile["reference_dimensions"]["headstock_length_in"]),
    )

    if body_profile_key != preset["body_profile"]:
        notes.append(
            f"Body outline profile '{body_profile_key}' is being applied on top of the '{preset_key}' dimension set."
        )
    if headstock_profile_key != preset["headstock_profile"]:
        notes.append(
            f"Headstock profile '{headstock_profile_key}' is being applied on top of the '{preset_key}' dimension set."
        )

    fusion_parameters = {
        "scaleLength": round_dim(scale_length_in),
        "nutWidth": round_dim(nut_width_in),
        "bridgeStringSpacing": round_dim(bridge_string_spacing_in),
        "stringCount": string_count,
        "fretCount": fret_count,
        "neckJointFret": neck_joint_fret,
        "neckJointFromNut": neck_joint_from_nut_in,
        "bodyLength": body["length_in"],
        "lowerBout": body["lower_bout_in"],
        "upperBout": body["upper_bout_in"],
        "waistWidth": body["waist_in"],
        "bodyThickness": body["thickness_in"],
        "upperHornReach": body["upper_horn_reach_in"],
        "lowerHornReach": body["lower_horn_reach_in"],
        "heelWidth": neck["heel_width_in"],
        "headstockLength": neck["headstock_length_in"],
        "headstockWidth": neck["headstock_width_in"]
    }

    for point_name, point in body_point_set["points"].items():
        stem = f"body{point_name[0].upper()}{point_name[1:]}"
        fusion_parameters[f"{stem}X"] = point["x_in"]
        fusion_parameters[f"{stem}Y"] = point["y_in"]

    for point_name, point in headstock_point_set["points"].items():
        stem = f"headstock{point_name[0].upper()}{point_name[1:]}"
        fusion_parameters[f"{stem}X"] = point["x_in"]
        fusion_parameters[f"{stem}Y"] = point["y_in"]

    for key, value in fret_positions.items():
        fusion_name = "".join(part.capitalize() for part in key.split("_")[:-1])
        fusion_parameters[fusion_name[0].lower() + fusion_name[1:]] = value

    return {
        "name": resolved.get("name", preset["name"]),
        "preset": preset_key,
        "instrument_class": resolved["instrument_class"],
        "body_profile": body_profile_key,
        "headstock_profile": headstock_profile_key,
        "inputs": {
            "strings": string_count,
            "scale_length_in": round_dim(scale_length_in),
            "nut_width_in": round_dim(nut_width_in),
            "bridge_string_spacing_in": round_dim(bridge_string_spacing_in),
            "fret_count": fret_count,
            "neck_joint_fret": neck_joint_fret
        },
        "scale_ratios": {
            "raw_scale_ratio": round_dim(raw_scale_ratio),
            "damped_scale_ratio": round_dim(damped_ratio)
        },
        "body_dimensions_in": body,
        "neck_dimensions_in": neck,
        "reference_positions_in": {
            "bridge_from_nut_in": round_dim(scale_length_in),
            "twelfth_fret_from_nut_in": twelfth_fret_in,
            "neck_joint_from_nut_in": neck_joint_from_nut_in
        },
        "fret_positions_in": fret_positions,
        "body_profile_points_in": body_point_set["points"],
        "headstock_profile_points_in": headstock_point_set["points"],
        "fusion_parameters": fusion_parameters,
        "notes": notes
    }


def format_fusion(resolved: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"# {resolved['name']}")
    lines.append(f"# preset: {resolved['preset']}")
    for note in resolved["notes"]:
        lines.append(f"# note: {note}")
    lines.append("")

    for key, value in resolved["fusion_parameters"].items():
        if isinstance(value, int):
            lines.append(f"{key} = {value}")
        else:
            lines.append(f"{key} = {value:.4f} in")
    return "\n".join(lines)


def format_csv(resolved: dict[str, Any]) -> str:
    unitless_keys = {"stringCount", "fretCount", "neckJointFret"}
    lines = ["Name,Unit,Expression,Value,Comments,Favorite"]

    def csv_cell(value: str) -> str:
        if any(char in value for char in [",", '"', "\n", "\r"]):
            return '"' + value.replace('"', '""') + '"'
        return value

    for key, value in resolved["fusion_parameters"].items():
        is_unitless = key in unitless_keys
        if is_unitless:
            unit = ""
            expression = str(int(value))
            display_value = expression
        else:
            unit = "in"
            expression = f"{float(value):.4f}"
            display_value = f"{expression} in"

        row = [
            key,
            unit,
            expression,
            display_value,
            f"Generated from {resolved['name']}",
            "FALSE",
        ]
        lines.append(",".join(csv_cell(cell) for cell in row))

    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Fretwire: generate deterministic guitar or bass dimensions for a "
            "Fusion 360 sketch workflow."
        )
    )
    parser.add_argument("--spec", type=Path, help="Path to a JSON spec file.")
    parser.add_argument(
        "--preset",
        help=(
            "Preset name, such as strat or p_bass. Defaults to strat only when "
            "no spec supplies a preset."
        ),
    )
    parser.add_argument("--body-profile", help="Body profile name, such as strat, tele, offset, p_bass, or j_bass.")
    parser.add_argument("--headstock-profile", help="Headstock profile name, such as strat_6_inline or p_bass_4_inline.")
    parser.add_argument("--scale-length", type=float, help="Scale length in inches.")
    parser.add_argument("--nut-width", type=float, help="Nut width in inches.")
    parser.add_argument("--bridge-spacing", type=float, help="Total bridge string spacing in inches.")
    parser.add_argument("--strings", type=int, help="String count.")
    parser.add_argument("--fret-count", type=int, help="Fret count.")
    parser.add_argument("--neck-joint-fret", type=int, help="Fret number where the neck meets the body.")
    parser.add_argument(
        "--format",
        choices=("json", "fusion", "csv"),
        default="json",
        help="Output as JSON, CSV, or a Fusion-friendly parameter list.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        preset_data = load_json(PRESET_PATH)
        shape_profiles = load_json(SHAPE_PROFILE_PATH)
        spec_request: dict[str, Any] = {}

        if args.spec:
            spec_request = load_json(args.spec)
        spec_request = deep_merge(spec_request, build_core_request(args))

        resolved = resolve_instrument(spec_request, preset_data, shape_profiles)

        if args.format == "fusion":
            print(format_fusion(resolved))
        elif args.format == "csv":
            print(format_csv(resolved))
        else:
            print(json.dumps(resolved, indent=2))
    except (json.JSONDecodeError, KeyError, OSError, TypeError, ValueError) as exc:
        print(f"Fretwire validation error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
