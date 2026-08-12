"""Regression and cross-runtime contract tests for Fretwire."""

from __future__ import annotations

import copy
import csv
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Optional
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import guitar_builder as fretwire  # noqa: E402


PYTHON_ENTRYPOINT = ROOT / "guitar_builder.py"
POWERSHELL_ENTRYPOINT = ROOT / "guitar_builder.ps1"
PRESET_DATA = fretwire.load_json(ROOT / "presets" / "instruments.json")
SHAPE_PROFILES = fretwire.load_json(ROOT / "presets" / "shape_profiles.json")


def run_python(
    *arguments: str, check: bool = True
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(PYTHON_ENTRYPOINT), *arguments],
        cwd=ROOT,
        check=check,
        capture_output=True,
        text=True,
    )


def find_powershell() -> Optional[str]:
    return (
        shutil.which("powershell.exe")
        or shutil.which("pwsh")
        or shutil.which("powershell")
    )


def run_powershell(
    *arguments: str, check: bool = True
) -> subprocess.CompletedProcess[str]:
    executable = find_powershell()
    if executable is None:
        raise unittest.SkipTest("PowerShell is not available in this environment.")

    command = [executable, "-NoProfile"]
    if os.name == "nt":
        command.extend(["-ExecutionPolicy", "Bypass"])
    command.extend(["-File", str(POWERSHELL_ENTRYPOINT), *arguments])
    return subprocess.run(
        command,
        cwd=ROOT,
        check=check,
        capture_output=True,
        text=True,
    )


def run_powershell_with_culture(
    culture: str, output_format: str
) -> subprocess.CompletedProcess[str]:
    executable = find_powershell()
    if executable is None:
        raise unittest.SkipTest("PowerShell is not available in this environment.")

    escaped_path = str(POWERSHELL_ENTRYPOINT).replace("'", "''")
    command_text = (
        f"$culture = [Globalization.CultureInfo]::GetCultureInfo('{culture}'); "
        "$currentThread = [Threading.Thread]::CurrentThread; "
        "$currentThread.CurrentCulture = $culture; "
        "$currentThread.CurrentUICulture = $culture; "
        f"& '{escaped_path}' -Preset strat -Format {output_format}"
    )
    command = [executable, "-NoProfile"]
    if os.name == "nt":
        command.extend(["-ExecutionPolicy", "Bypass"])
    command.extend(["-Command", command_text])
    return subprocess.run(
        command,
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )


class ParametricMathTests(unittest.TestCase):
    def test_twelfth_fret_is_half_the_scale_length(self) -> None:
        self.assertAlmostEqual(fretwire.fret_position(25.5, 12), 12.75)

    def test_scaling_is_damped_past_the_soft_limit(self) -> None:
        self.assertAlmostEqual(
            fretwire.damp_scale_ratio(4 / 3, 1.2, 0.9, 0.55),
            1.2733333333333332,
        )

    def test_deep_merge_preserves_unmodified_nested_values(self) -> None:
        base = {"body": {"length": 18.25, "width": 12.75}, "strings": 6}
        original = copy.deepcopy(base)

        merged = fretwire.deep_merge(base, {"body": {"width": 13.0}})

        self.assertEqual(
            merged,
            {"body": {"length": 18.25, "width": 13.0}, "strings": 6},
        )
        self.assertEqual(base, original, "deep_merge must not mutate preset data")


class ConfigurationContractTests(unittest.TestCase):
    def test_every_built_in_preset_resolves_against_shape_profiles(self) -> None:
        for preset_name in PRESET_DATA["presets"]:
            with self.subTest(preset=preset_name):
                result = fretwire.resolve_instrument(
                    {"preset": preset_name}, PRESET_DATA, SHAPE_PROFILES
                )
                self.assertEqual(result["preset"], preset_name)
                self.assertGreater(len(result["body_profile_points_in"]), 0)
                self.assertGreater(len(result["headstock_profile_points_in"]), 0)
                self.assertEqual(
                    len(result["fret_positions_in"]), result["inputs"]["fret_count"]
                )
                for dimensions_key in ("body_dimensions_in", "neck_dimensions_in"):
                    self.assertTrue(
                        all(
                            value > 0 and fretwire.math.isfinite(value)
                            for value in result[dimensions_key].values()
                        )
                    )
                for points_key in (
                    "body_profile_points_in",
                    "headstock_profile_points_in",
                ):
                    for point in result[points_key].values():
                        self.assertGreaterEqual(point["x_in"], 0)
                        self.assertTrue(fretwire.math.isfinite(point["x_in"]))
                        self.assertTrue(fretwire.math.isfinite(point["y_in"]))

    def test_unknown_profile_is_rejected_with_actionable_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unknown body profile"):
            fretwire.resolve_instrument(
                {"preset": "strat", "body_profile": "missing"},
                PRESET_DATA,
                SHAPE_PROFILES,
            )


class PythonCliTests(unittest.TestCase):
    def test_spec_keeps_its_preset_when_cli_does_not_override_it(self) -> None:
        completed = run_python(
            "--spec", "examples/tele_strat_hybrid.json", "--format", "json"
        )
        result = json.loads(completed.stdout)

        self.assertEqual(result["preset"], "tele")
        self.assertEqual(result["body_profile"], "tele")
        self.assertEqual(result["headstock_profile"], "strat_6_inline")

    def test_explicit_cli_preset_overrides_spec_preset(self) -> None:
        completed = run_python(
            "--spec",
            "examples/tele_strat_hybrid.json",
            "--preset",
            "strat",
            "--format",
            "json",
        )
        self.assertEqual(json.loads(completed.stdout)["preset"], "strat")

    def test_no_argument_default_is_strat(self) -> None:
        self.assertEqual(json.loads(run_python().stdout)["preset"], "strat")

    def test_csv_output_has_fusion_import_schema(self) -> None:
        completed = run_python(
            "--spec", "examples/strat_to_bass.json", "--format", "csv"
        )
        rows = list(csv.DictReader(io.StringIO(completed.stdout)))

        self.assertGreater(len(rows), 20)
        self.assertEqual(
            list(rows[0]),
            ["Name", "Unit", "Expression", "Value", "Comments", "Favorite"],
        )
        self.assertEqual(rows[0]["Name"], "scaleLength")


class CrossRuntimeParityTests(unittest.TestCase):
    @unittest.skipUnless(find_powershell(), "PowerShell is not available")
    def test_python_and_powershell_match_for_every_built_in_preset(self) -> None:
        for preset_name in PRESET_DATA["presets"]:
            with self.subTest(preset=preset_name):
                python_result = json.loads(
                    run_python("--preset", preset_name, "--format", "json").stdout
                )
                powershell_result = json.loads(
                    run_powershell("-Preset", preset_name, "-Format", "json").stdout
                )
                self.assertEqual(python_result, powershell_result)

    @unittest.skipUnless(find_powershell(), "PowerShell is not available")
    def test_python_and_powershell_match_for_every_example_spec(self) -> None:
        for spec_path in sorted((ROOT / "examples").glob("*.json")):
            relative_spec = spec_path.relative_to(ROOT).as_posix()
            with self.subTest(spec=relative_spec):
                python_result = json.loads(
                    run_python("--spec", relative_spec, "--format", "json").stdout
                )
                powershell_result = json.loads(
                    run_powershell("-Spec", relative_spec, "-Format", "json").stdout
                )
                self.assertEqual(python_result, powershell_result)


class CultureInvariantFormattingTests(unittest.TestCase):
    @unittest.skipUnless(find_powershell(), "PowerShell is not available")
    def test_non_english_culture_uses_dot_decimal_csv(self) -> None:
        completed = run_powershell_with_culture("de-DE", "csv")
        rows = list(csv.DictReader(io.StringIO(completed.stdout)))
        scale_row = next(row for row in rows if row["Name"] == "scaleLength")

        self.assertEqual(scale_row["Expression"], "25.5000")
        self.assertEqual(scale_row["Value"], "25.5000 in")
        self.assertNotIn(",", scale_row["Expression"])

    @unittest.skipUnless(find_powershell(), "PowerShell is not available")
    def test_non_english_culture_uses_dot_decimal_fusion_text(self) -> None:
        completed = run_powershell_with_culture("de-DE", "fusion")

        self.assertIn("scaleLength = 25.5000 in", completed.stdout)
        self.assertIn("nutWidth = 1.6500 in", completed.stdout)
        self.assertNotIn("scaleLength = 25,5000 in", completed.stdout)


class CrossRuntimeValidationTests(unittest.TestCase):
    INVALID_ARGUMENTS = (
        (
            "zero scale",
            ("--scale-length", "0"),
            ("-ScaleLength", "0"),
            "scale_length_in",
        ),
        (
            "non-finite scale",
            ("--scale-length", "nan"),
            ("-ScaleLength", "NaN"),
            "scale_length_in",
        ),
        (
            "negative nut width",
            ("--nut-width", "-1"),
            ("-NutWidth", "-1"),
            "nut_width_in",
        ),
        ("zero strings", ("--strings", "0"), ("-Strings", "0"), "strings"),
        (
            "zero frets",
            ("--fret-count", "0"),
            ("-FretCount", "0"),
            "fret_count",
        ),
        (
            "joint past fret count",
            ("--fret-count", "10", "--neck-joint-fret", "11"),
            ("-FretCount", "10", "-NeckJointFret", "11"),
            "neck_joint_fret",
        ),
    )

    def test_invalid_core_inputs_fail_actionably_in_both_runtimes(self) -> None:
        if find_powershell() is None:
            self.skipTest("PowerShell is required for cross-runtime validation.")

        for case_name, python_args, powershell_args, expected_field in self.INVALID_ARGUMENTS:
            for runtime_name, completed in (
                ("Python", run_python(*python_args, check=False)),
                ("PowerShell", run_powershell(*powershell_args, check=False)),
            ):
                with self.subTest(case=case_name, runtime=runtime_name):
                    self.assertNotEqual(completed.returncode, 0)
                    diagnostic = f"{completed.stdout}\n{completed.stderr}"
                    self.assertIn(expected_field, diagnostic)

    def test_invalid_base_dimensions_and_weights_fail_in_both_runtimes(self) -> None:
        if find_powershell() is None:
            self.skipTest("PowerShell is required for cross-runtime validation.")

        invalid_specs = (
            (
                {"preset": "strat", "body_base_overrides": {"length_in": -1}},
                "body_base.length_in",
            ),
            (
                {"preset": "strat", "body_scaling_weights": {"length_in": 1.1}},
                "body_scaling_weights.length_in",
            ),
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            for index, (spec, expected_field) in enumerate(invalid_specs):
                spec_path = Path(temporary_directory) / f"invalid_{index}.json"
                spec_path.write_text(json.dumps(spec), encoding="utf-8")
                for runtime_name, completed in (
                    (
                        "Python",
                        run_python("--spec", str(spec_path), check=False),
                    ),
                    (
                        "PowerShell",
                        run_powershell("-Spec", str(spec_path), check=False),
                    ),
                ):
                    with self.subTest(field=expected_field, runtime=runtime_name):
                        self.assertNotEqual(completed.returncode, 0)
                        diagnostic = f"{completed.stdout}\n{completed.stderr}"
                        self.assertIn(expected_field, diagnostic)

    def test_minimum_integer_edge_case_is_valid_and_equal(self) -> None:
        if find_powershell() is None:
            self.skipTest("PowerShell is required for cross-runtime validation.")

        python_result = json.loads(
            run_python(
                "--strings",
                "1",
                "--fret-count",
                "1",
                "--neck-joint-fret",
                "0",
            ).stdout
        )
        powershell_result = json.loads(
            run_powershell(
                "-Strings",
                "1",
                "-FretCount",
                "1",
                "-NeckJointFret",
                "0",
            ).stdout
        )

        self.assertEqual(python_result, powershell_result)
        self.assertEqual(python_result["inputs"]["strings"], 1)
        self.assertEqual(python_result["inputs"]["fret_count"], 1)
        self.assertEqual(python_result["inputs"]["neck_joint_fret"], 0)

if __name__ == "__main__":
    unittest.main()
