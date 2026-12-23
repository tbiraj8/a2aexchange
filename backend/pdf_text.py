"""Disposable parser process. Only bounded text crosses back to the gateway."""
import io
import resource
import sys

from pypdf import PdfReader


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()), strict=True)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= 5:
        return 1
    root = reader.trailer["/Root"]
    if any(k in root for k in ("/OpenAction", "/AA", "/AcroForm", "/Names")):
        return 1
    pages = []
    for page in reader.pages:
        if "/AA" in page or "/Annots" in page:
            return 1
        text = page.extract_text().strip()
        if not text or len(text.encode()) > 32768:
            return 1
        pages.append(text)
    sys.stdout.buffer.write("\n".join(pages).encode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
