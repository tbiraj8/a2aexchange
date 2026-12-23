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
    for data, mime in [
        (sample_pdf(2, repeat=1600), "application/pdf"),
        (sample_pdf(encrypted=True), "application/pdf"),
        (b"\xff", "text/plain"),
        ("text\u202e".encode(), "text/plain"),
        (sample_pdf(6), "application/pdf"),
        (sample_pdf(text=False), "application/pdf"),
        (sample_pdf(), "text/plain"),
        (b"%PDF-broken", "application/pdf"),
        (b"Invoice", "image/png"),
        (b"x" * 32769, "text/plain"),
    ]:
        with pytest.raises(HTTPException):
            extract_text(data, mime)


@pytest.mark.parametrize("feature", ["/OpenAction", "/AA", "/AcroForm", "/Names", "/Annots"])
def test_rejects_interactive_pdf(feature):
    with pytest.raises(HTTPException) as error:
        extract_text(sample_pdf(feature=feature), "application/pdf")
    assert error.value.status_code == 422
