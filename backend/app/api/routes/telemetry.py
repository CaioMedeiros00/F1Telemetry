from fastapi import APIRouter, HTTPException, Query, UploadFile

from app.schemas.telemetry import ValidationReport
from app.telemetry.loader import load_telemetry_file
from app.telemetry.schema import LAP_REQUIRED, RAW_REQUIRED
from app.telemetry.validator import validate_telemetry

router = APIRouter(prefix="/telemetry", tags=["telemetry"])


@router.post("/validate", response_model=ValidationReport)
def validate_upload(
    file: UploadFile,
    stage: str = Query("raw", pattern="^(raw|lap)$", description="raw samples or lap samples"),
) -> ValidationReport:
    """Validate an uploaded CSV/Parquet telemetry file against the canonical schema."""
    try:
        df = load_telemetry_file(file.file, file_format=_format(file.filename))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # unreadable file content
        raise HTTPException(status_code=422, detail=f"Could not read file: {exc}") from exc
    return validate_telemetry(df, RAW_REQUIRED if stage == "raw" else LAP_REQUIRED)


def _format(filename: str | None) -> str:
    return (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else "csv"
