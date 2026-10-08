from typing import Literal

from pydantic import BaseModel, Field


class ValidationIssue(BaseModel):
    check: str = Field(description="Machine-readable name of the check, e.g. 'out_of_range'")
    severity: Literal["error", "warning"]
    column: str | None = None
    count: int = Field(ge=0, description="Number of affected rows (or 1 for structural issues)")
    message: str


class ValidationReport(BaseModel):
    """Outcome of validating a telemetry table.

    Errors make the data unusable as-is (e.g. a missing required column); warnings describe
    problems the cleaning step can repair (e.g. duplicate timestamps, out-of-range values).
    """

    n_rows: int
    issues: list[ValidationIssue] = []

    @property
    def is_valid(self) -> bool:
        return not any(issue.severity == "error" for issue in self.issues)

    def count(self, check: str, column: str | None = None) -> int:
        return sum(
            issue.count
            for issue in self.issues
            if issue.check == check and (column is None or issue.column == column)
        )
