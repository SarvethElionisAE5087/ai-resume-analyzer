"""PDF text extraction and resume section helpers."""

import pymupdf


class ResumeParseError(ValueError):
    """Raised when a PDF cannot provide usable resume text."""


def extract_pdf_text(path):
    try:
        with pymupdf.open(path) as document:
            if not document.is_pdf:
                raise ResumeParseError("That file is not a valid PDF.")
            if document.needs_pass:
                raise ResumeParseError("This PDF is password protected. Upload an unlocked copy.")
            if document.page_count > 30:
                raise ResumeParseError("Upload a resume with 30 pages or fewer.")
            pages, length = [], 0
            for page in document:
                content = page.get_text("text")
                length += len(content)
                if length > 100_000:
                    raise ResumeParseError("This PDF contains too much text. Upload a shorter resume.")
                pages.append(content)
            text = "\n".join(pages)
    except ResumeParseError:
        raise
    except Exception as error:
        raise ResumeParseError("ASTRA could not read that PDF.") from error
    if not text.strip():
        raise ResumeParseError(
            "No selectable text was found. Upload a text-based PDF rather than a scanned image."
        )
    if len(text.strip()) < 40 or len(text.split()) < 6:
        raise ResumeParseError("Too little readable text was found. Upload a complete, text-based resume PDF.")
    return text
