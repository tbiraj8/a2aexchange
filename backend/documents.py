"""Approved workspace inputs. Raw uploads never enter storage or agent prompts."""
import hashlib
import logging
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

logger = logging.getLogger(__name__)
MAX_ACTIVE_UPLOADS = 100
MAX_UPLOAD = 2 * 1024 * 1024
MAX_TEXT = 32768


def extract_text(data, mime):
    if mime == "application/pdf" and data.startswith(b"%PDF-"):
        try:
            data = subprocess.run(
                [sys.executable, "-I", str(Path(__file__).with_name("pdf_text.py"))],
                input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={}, timeout=5, check=True,
            ).stdout
        except (subprocess.SubprocessError, OSError):
            raise HTTPException(422, "Use a simple text PDF with 1–5 pages") from None
    elif mime != "text/plain" or data.startswith(b"%PDF-"):
        raise HTTPException(415, "Expected a PDF or UTF-8 text")
    if len(data) > MAX_TEXT:
        raise HTTPException(413, "Extracted text exceeds 32 KiB")
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n").strip()
    except UnicodeError:
        raise HTTPException(422, "Invalid UTF-8 text") from None
    if not text or any(not c.isprintable() and c not in "\n\t\u00a0" for c in text):
        raise HTTPException(422, "Expected readable invoice text")
    return text


def store(db, buyer, token_hash, text):
    # Serialize concurrent inserts for the last slot without locking the wallet.
    if not db.execute(
        """SELECT account FROM principals WHERE account=%s AND role='buyer'
           AND token_hash=%s AND NOT revoked AND expires_at>clock_timestamp() FOR UPDATE""",
        (buyer, token_hash),
    ).fetchone():
        raise HTTPException(401, "Active buyer credential required")
    used = db.execute(
        "SELECT count(*) AS n FROM invoices WHERE buyer_account=%s AND document<>''",
        (buyer,),
    ).fetchone()["n"]
    if used >= MAX_ACTIVE_UPLOADS:
        raise HTTPException(409, "Upload limit reached. Delete an existing upload first.")
    return db.execute(
        """INSERT INTO invoices(id,document,buyer_account,input_hash,purge_at)
           VALUES (%s,%s,%s,%s,clock_timestamp()+interval '24 hours') RETURNING id,purge_at""",
        ("upload-" + str(uuid4()), text, buyer, hashlib.sha256(text.encode()).hexdigest()),
    ).fetchone()


def erase(db, buyer, key):
    row = db.execute(
        "SELECT id FROM invoices WHERE id=%s AND buyer_account=%s FOR UPDATE",
        (key, buyer),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Unknown upload")
    if db.execute(
        "SELECT 1 FROM jobs WHERE invoice_id=%s AND state IN ('OPEN','RESERVED')", (key,)
    ).fetchone():
        raise HTTPException(409, "Cancel or settle active jobs before deletion")
    db.execute("""UPDATE prompts SET reply='{"deleted":true}' FROM jobs j
                  WHERE j.id=job_id AND j.invoice_id=%s AND kind='input' AND reply IS NOT NULL""",
               (key,))
    db.execute("UPDATE jobs SET delivery='[]',review_reason=NULL WHERE invoice_id=%s", (key,))
    db.execute("UPDATE invoices SET document='' WHERE id=%s", (key,))


def purge_due(db):
    rows = db.execute(
        """SELECT id,buyer_account FROM invoices i WHERE purge_at <= clock_timestamp()
           AND document <> '' AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.invoice_id=i.id
           AND state IN ('OPEN','RESERVED')) ORDER BY purge_at LIMIT 20 FOR UPDATE SKIP LOCKED"""
    ).fetchall()
    for row in rows:
        try:
            # Under the worker transaction this becomes a savepoint per upload.
            with db.transaction():
                erase(db, row["buyer_account"], row["id"])
        except Exception:
            if db.closed:
                raise
            logger.exception("Upload cleanup failed for %s", row["id"])
