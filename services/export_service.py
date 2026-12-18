"""Generate a private, in-memory PDF using the existing PyMuPDF dependency."""
from io import BytesIO
import pymupdf


def render_pdf(html):
    output = BytesIO()
    writer = pymupdf.DocumentWriter(output)
    story = pymupdf.Story(html=html, user_css=".no-print {display:none} body {margin:0;padding:0} .export-section {page-break-before:always} article {page-break-inside:avoid} h2,h3 {page-break-after:avoid}")

    def page_rect(_number, _filled):
        page = pymupdf.paper_rect("a4")
        return page, page + (42,48,-42,-48), None

    story.write(writer, page_rect)
    writer.close()
    with pymupdf.open(stream=output.getvalue(), filetype="pdf") as document:
        for index, page in enumerate(document):
            page.insert_text((42,820), f"ASTRA | Private career report                                      {index+1} / {len(document)}", fontsize=9, color=(.3,.38,.45))
        return BytesIO(document.tobytes(garbage=3, deflate=True))
