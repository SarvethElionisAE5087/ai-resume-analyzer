"""Input validation for resume analysis requests."""

from pathlib import Path

MAX_RESUME_BYTES = 10 * 1024 * 1024
MAX_JOB_DESCRIPTION_CHARS = 12_000
MAX_METADATA_CHARS = 160


class InputValidationError(ValueError):
    def __init__(self, message, code="invalid_input"):
        super().__init__(message)
        self.code = code


def validate_resume_upload(upload, max_bytes=MAX_RESUME_BYTES):
    """Validate filename, size, and PDF signature before parsing a file."""
    if upload is None or not getattr(upload, "filename", ""):
        raise InputValidationError("Choose a PDF resume to continue.", "no_resume")
    if Path(upload.filename).suffix.lower() != ".pdf":
        raise InputValidationError("ASTRA currently accepts PDF resumes only.", "invalid_pdf")

    upload.stream.seek(0, 2)
    size = upload.stream.tell()
    upload.stream.seek(0)
    if size > max_bytes:
        raise InputValidationError(
            "Your PDF is larger than 10 MB. Choose a smaller file to continue.",
            "pdf_too_large",
        )
    if size < 8:
        raise InputValidationError("That file is not a readable PDF.", "invalid_pdf")

    signature = upload.stream.read(1024)
    upload.stream.seek(0)
    if b"%PDF-" not in signature:
        raise InputValidationError("That file is not a valid PDF. Choose a PDF resume.", "invalid_pdf")
    return size


def validate_job_description(value, max_chars=MAX_JOB_DESCRIPTION_CHARS):
    value = (value or "").strip()
    if not value:
        raise InputValidationError(
            "Add the job description you want to compare against.", "empty_job_description"
        )
    if len(value) > max_chars:
        raise InputValidationError(
            "The job description is too long. Keep it under 12,000 characters.",
            "job_description_too_long",
        )
    return value


def clean_metadata(value, limit=MAX_METADATA_CHARS):
    """Bound user-provided display metadata before storing it."""
    return " ".join((value or "").split())[:limit]
