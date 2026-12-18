from io import BytesIO
from types import SimpleNamespace

import pytest

from utils.validation import InputValidationError, validate_job_description, validate_resume_upload


def upload(filename="resume.pdf", body=b"%PDF-1.4\nvalid-pdf-bytes"):
    return SimpleNamespace(filename=filename, stream=BytesIO(body))


def test_pdf_validation_accepts_signature_and_resets_stream():
    item = upload()
    assert validate_resume_upload(item) == len(b"%PDF-1.4\nvalid-pdf-bytes")
    assert item.stream.tell() == 0


@pytest.mark.parametrize("filename,body,code", [
    ("resume.docx", b"%PDF-1.4\ncontent", "invalid_pdf"),
    ("resume.pdf", b"not a pdf document", "invalid_pdf"),
    ("resume.pdf", b"%PDF-1.4\n" + b"x" * 100, "pdf_too_large"),
])
def test_pdf_validation_rejects_invalid_input(filename, body, code):
    with pytest.raises(InputValidationError) as error:
        validate_resume_upload(upload(filename, body), max_bytes=64)
    assert error.value.code == code


def test_job_description_required_and_length_limited():
    with pytest.raises(InputValidationError, match="job description"):
        validate_job_description("  ")
    with pytest.raises(InputValidationError) as error:
        validate_job_description("x" * 5, max_chars=4)
    assert error.value.code == "job_description_too_long"

