import io

import pytest
from fastapi import HTTPException
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend.documents import extract_text


def sample_pdf(pages=1, text=True, *, encrypted=False, feature=None, repeat=1):
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=300, height=400)
        if text:
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({
                    NameObject("/F1"): DictionaryObject({
                        NameObject("/Type"): NameObject("/Font"),
                        NameObject("/Subtype"): NameObject("/Type1"),
                        NameObject("/BaseFont"): NameObject("/Helvetica"),
                    })
                })
            })
            stream = DecodedStreamObject()
            stream.set_data(b"BT /F1 12 Tf 20 340 Td (" + b"Invoice ABC" * repeat + b") Tj ET")
            page[NameObject("/Contents")] = writer._add_object(stream)
    if encrypted:
        writer.encrypt("secret")
    if feature:
        target = page if feature == "/Annots" else writer.root_object
        target[NameObject(feature)] = DictionaryObject()
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def test_pdf_converts_to_text_and_rejects_unsupported_uploads():
    assert extract_text(sample_pdf(), "application/pdf") == "Invoice ABC"
    for data, mime, status in [
        (sample_pdf(2, repeat=1600), "application/pdf", 413),
        (sample_pdf(1, repeat=3000), "application/pdf", 413),
        (sample_pdf(encrypted=True), "application/pdf", 422),
        (b"\xef\xbb\xbf%PDF-1.4\n", "text/plain", 415),
        (b"\xff", "text/plain", 422),
        ("text\u202e".encode(), "text/plain", 422),
        (sample_pdf(6), "application/pdf", 422),
        (sample_pdf(text=False), "application/pdf", 422),
        (sample_pdf(), "text/plain", 415),
        (b"%PDF-broken", "application/pdf", 422),
        (b"Invoice", "image/png", 415),
        (b"x" * 32769, "text/plain", 413),
        (b"x" * (2 * 1024 * 1024 + 1), "text/plain", 413),
    ]:
        with pytest.raises(HTTPException) as error:
            extract_text(data, mime)
        assert error.value.status_code == status


def test_pdf_parser_semaphore_returns_503_when_saturated(monkeypatch):
    from backend import documents

    class _BusySemaphore:
        def acquire(self, blocking=True):
            return False

    monkeypatch.setattr(documents, "PDF_SEMAPHORE", _BusySemaphore())
    with pytest.raises(HTTPException) as error:
        extract_text(sample_pdf(), "application/pdf")
    assert error.value.status_code == 503
    assert error.value.headers["Retry-After"] == "1"


@pytest.mark.parametrize("feature", ["/OpenAction", "/AA", "/AcroForm", "/Names", "/Annots"])
def test_rejects_interactive_pdf(feature):
    with pytest.raises(HTTPException) as error:
        extract_text(sample_pdf(feature=feature), "application/pdf")
    assert error.value.status_code == 422
