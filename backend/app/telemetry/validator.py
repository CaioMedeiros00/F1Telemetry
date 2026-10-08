"""Telemetry validation.

Validation only *reports* problems; it never modifies the data. Repairs are the cleaner's job,
which keeps both steps independently testable and makes data-quality issues visible in the
ingestion summary (useful evidence for the report's data-quality discussion).
"""

from collections.abc import Sequence

import pandas as pd

from app.schemas.telemetry import ValidationIssue, ValidationReport
from app.telemetry.schema import CHANNELS, RAW_REQUIRED

# Gaps longer than this inside a driver's stream are reported. OpenF1 samples at ~4 Hz with
# a 99th-percentile spacing of ~0.5 s, so a 1 s gap means roughly three missing samples.
MAX_SAMPLE_GAP_S = 1.0


def validate_telemetry(
    df: pd.DataFrame, required: Sequence[str] = RAW_REQUIRED
) -> ValidationReport:
    issues: list[ValidationIssue] = []

    missing = [col for col in required if col not in df.columns]
    for col in missing:
        issues.append(
            ValidationIssue(
                check="missing_column",
                severity="error",
                column=col,
                count=1,
                message=f"Required column '{col}' is missing",
            )
        )

    present = [col for col in df.columns if col in CHANNELS]
    for col in present:
        issues.extend(_check_column(df[col], col, required=col in required))

    if {"date", "driver_number"} <= set(df.columns) and "date" not in _invalid_columns(issues):
        issues.extend(_check_time_axis(df))

    return ValidationReport(n_rows=len(df), issues=issues)


def _invalid_columns(issues: list[ValidationIssue]) -> set[str]:
    return {i.column for i in issues if i.check == "invalid_type" and i.column}


def _check_column(series: pd.Series, col: str, required: bool) -> list[ValidationIssue]:
    spec = CHANNELS[col]
    issues: list[ValidationIssue] = []

    null_before = int(series.isna().sum())
    if spec.kind == "datetime":
        converted = pd.to_datetime(series, errors="coerce", utc=True, format="ISO8601")
    else:
        converted = pd.to_numeric(series, errors="coerce")
    n_invalid = int(converted.isna().sum()) - null_before
    if n_invalid:
        issues.append(
            ValidationIssue(
                check="invalid_type",
                severity="error",
                column=col,
                count=n_invalid,
                message=f"{n_invalid} value(s) in '{col}' cannot be read as {spec.kind}",
            )
        )

    if null_before:
        all_missing = null_before == len(series)
        issues.append(
            ValidationIssue(
                check="missing_values",
                severity="error" if required and all_missing else "warning",
                column=col,
                count=null_before,
                message=f"{null_before} missing value(s) in '{col}'",
            )
        )

    if spec.kind != "datetime":
        issues.extend(_check_range(converted, spec.name, spec.minimum, spec.maximum))
        if spec.kind == "int":
            non_integer = int((converted.notna() & ((converted % 1) != 0)).sum())
            if non_integer:
                issues.append(
                    ValidationIssue(
                        check="non_integer",
                        severity="error" if col == "lap_number" else "warning",
                        column=col,
                        count=non_integer,
                        message=f"{non_integer} non-integer value(s) in '{col}'",
                    )
                )
    return issues


def _check_range(
    values: pd.Series, col: str, minimum: float | None, maximum: float | None
) -> list[ValidationIssue]:
    out_of_range = pd.Series(False, index=values.index)
    if minimum is not None:
        out_of_range |= values < minimum
    if maximum is not None:
        out_of_range |= values > maximum
    n = int(out_of_range.sum())
    if not n:
        return []
    # An invalid lap number cannot be repaired by cleaning, so it is an error.
    severity = "error" if col == "lap_number" else "warning"
    return [
        ValidationIssue(
            check="out_of_range",
            severity=severity,
            column=col,
            count=n,
            message=f"{n} value(s) in '{col}' outside [{minimum}, {maximum}]",
        )
    ]


def _check_time_axis(df: pd.DataFrame) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    dates = pd.to_datetime(df["date"], errors="coerce", utc=True, format="ISO8601")
    frame = pd.DataFrame({"driver": df["driver_number"], "date": dates})
    keys = ["driver"]
    if "lap_number" in df.columns:
        # Consecutive laps share their boundary instant, so check within each lap.
        frame["lap"] = df["lap_number"]
        keys.append("lap")
    frame = frame.dropna()

    duplicates = int(frame.duplicated([*keys, "date"]).sum())
    if duplicates:
        issues.append(
            ValidationIssue(
                check="duplicate_timestamp",
                severity="warning",
                column="date",
                count=duplicates,
                message=f"{duplicates} duplicate timestamp(s) for the same driver",
            )
        )

    diffs = frame.groupby(keys, sort=False)["date"].diff().dt.total_seconds()
    backwards = int((diffs < 0).sum())
    if backwards:
        issues.append(
            ValidationIssue(
                check="unsorted_timestamps",
                severity="warning",
                column="date",
                count=backwards,
                message=f"{backwards} sample(s) earlier than the preceding sample",
            )
        )

    if "lap" in frame.columns:
        # Within a lap, long gaps degrade every derived metric; across laps they are expected
        # (e.g. time spent in the garage), so only in-lap gaps are reported.
        in_lap = frame.sort_values("date").groupby(keys)["date"].diff()
        gaps = int((in_lap.dt.total_seconds() > MAX_SAMPLE_GAP_S).sum())
        if gaps:
            issues.append(
                ValidationIssue(
                    check="sample_gap",
                    severity="warning",
                    column="date",
                    count=gaps,
                    message=f"{gaps} gap(s) longer than {MAX_SAMPLE_GAP_S}s within laps",
                )
            )
    return issues
