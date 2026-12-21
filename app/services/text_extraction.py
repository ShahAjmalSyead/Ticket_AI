import io
from pathlib import Path

from pypdf import PdfReader

from app.core.exceptions import InvalidDocumentError, UnsupportedFileTypeError

TEXT_EXTENSIONS = {".txt", ".md", ".markdown"}
PDF_EXTENSION = ".pdf"
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | {PDF_EXTENSION}


def extract_text(filename: str, data: bytes) -> str:
    """Return the readable text of an uploaded PDF, TXT or Markdown file."""
    # Text from a PDF can contain NUL characters. They carry no meaning and PostgreSQL refuses them.
    return _read(filename, data).replace("\x00", "")


def _read(filename: str, data: bytes) -> str:
    extension = Path(filename).suffix.lower()

    if extension in TEXT_EXTENSIONS:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise InvalidDocumentError("Text files must be saved as UTF-8") from exc

    if extension == PDF_EXTENSION:
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise InvalidDocumentError("Password-protected PDFs are not supported")
            pages = [page.extract_text() or "" for page in reader.pages]
        except InvalidDocumentError:
            raise
        except Exception as exc:
            # Keep the library's internal message out of the API response.
            raise InvalidDocumentError("The PDF could not be read") from exc
        return "\n\n".join(pages)

    raise UnsupportedFileTypeError(
        f"Unsupported file type '{extension or 'none'}'. Use PDF, TXT or MD."
    )
