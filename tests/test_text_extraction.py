import pytest

from app.core.exceptions import InvalidDocumentError, UnsupportedFileTypeError
from app.services.text_extraction import extract_text


def make_pdf(text: str) -> bytes:
    """Builds a tiny one-page PDF with the given text, so no extra library is needed."""
    stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_at}\n%%EOF\n"
    ).encode()
    return out


def test_text_file_is_read():
    assert extract_text("policy.txt", "Refunds take 5 days.".encode()) == "Refunds take 5 days."


def test_markdown_file_is_read():
    assert extract_text("faq.MD", "# Title\n\nHello".encode()) == "# Title\n\nHello"


def test_non_utf8_text_is_rejected():
    with pytest.raises(InvalidDocumentError, match="UTF-8"):
        extract_text("old.txt", "café".encode("latin-1"))


def test_pdf_text_is_extracted():
    pdf = make_pdf("Refunds are issued within ten days")

    text = extract_text("guide.pdf", pdf)

    assert "Refunds are issued within ten days" in text


def test_broken_pdf_is_rejected_without_internal_details():
    with pytest.raises(InvalidDocumentError) as info:
        extract_text("broken.pdf", b"this is not a pdf")

    assert str(info.value) == "The PDF could not be read"


@pytest.mark.parametrize("name", ["notes.docx", "image.png", "no_extension"])
def test_other_file_types_are_rejected(name):
    with pytest.raises(UnsupportedFileTypeError):
        extract_text(name, b"data")
