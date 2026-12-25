"""Approved workspace inputs. Raw uploads never enter storage or agent prompts."""
import hashlib
import logging
import subprocess
import sys
import threading
from pathlib import Path
from uuid import uuid4

import psycopg
from fastapi import HTTPException

logger = logging.getLogger(__name__)
TRANSIENT_DB_ERRORS = (psycopg.OperationalError, psycopg.InterfaceError)
MAX_ACTIVE_UPLOADS = 100
MAX_UPLOAD = 2 * 1024 * 1024
MAX_TEXT = 32768
PURGE_BATCH_SIZE = 20
PDF_SEMAPHORE = threading.BoundedSemaphore(2)


def extract_text(data, mime):
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Upload exceeds 2 MiB")
    if mime == "application/pdf" and data.startswith(b"%PDF-"):
        if not PDF_SEMAPHORE.acquire(blocking=False):
            raise HTTPException(
                503,
                "PDF parser busy. Retry shortly.",
                headers={"Retry-After": "1"},
            )
        try:
            data = subprocess.run(
                [sys.executable, "-I", str(Path(__file__).with_name("pdf_text.py"))],
                input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={}, timeout=5, check=True,
            ).stdout
        except subprocess.CalledProcessError as exc:
            if exc.returncode == 2:
                raise HTTPException(413, "Extracted text exceeds 32 KiB") from None
            raise HTTPException(422, "Use a simple text PDF with 1–5 pages") from None
        except (subprocess.SubprocessError, OSError):
            raise HTTPException(422, "Use a simple text PDF with 1–5 pages") from None
        finally:
            PDF_SEMAPHORE.release()
    elif mime != "text/plain" or data.startswith(b"%PDF-"):
        raise HTTPException(415, "Expected a PDF or UTF-8 text")
    if len(data) > MAX_TEXT:
        raise HTTPException(413, "Extracted text exceeds 32 KiB")
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n").strip()
    except UnicodeError:
        raise HTTPException(422, "Invalid UTF-8 text") from None
    if mime == "text/plain" and text.startswith("%PDF-"):
        raise HTTPException(415, "Expected a PDF or UTF-8 text")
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


def purge_due(db, *, exclude_ids=(), failed_ids=None, skipped_ids=None):
    params = []
    exclude_sql = ""
    if exclude_ids:
        exclude_sql = " AND NOT (i.id = ANY(%s))"
        params.append(list(exclude_ids))
    rows = db.execute(
        f"""SELECT id,buyer_account FROM invoices i WHERE purge_at <= clock_timestamp()
           AND document <> '' AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.invoice_id=i.id
           AND state IN ('OPEN','RESERVED')){exclude_sql}
           ORDER BY purge_at,id LIMIT %s FOR UPDATE SKIP LOCKED""",
        [*params, PURGE_BATCH_SIZE],
    ).fetchall()
    progressed = 0
    for row in rows:
        try:
            # With autocommit=True (worker), each row commits and releases locks immediately.
            # Inside an outer transaction, this creates a per-row savepoint.
            with db.transaction():
                locked = db.execute(
                    """SELECT 1 FROM invoices i WHERE id=%s AND buyer_account=%s
                       AND purge_at <= clock_timestamp() AND document <> ''
                       AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.invoice_id=i.id
                           AND state IN ('OPEN','RESERVED')) FOR UPDATE SKIP LOCKED""",
                    (row["id"], row["buyer_account"]),
                ).fetchone()
                if not locked:
                    if skipped_ids is not None:
                        skipped_ids.append(row["id"])
                    continue
                erase(db, row["buyer_account"], row["id"])
                progressed += 1
        except TRANSIENT_DB_ERRORS:
            raise
        except Exception:
            if db.closed or db.broken:
                raise
            if failed_ids is not None:
                failed_ids.append(row["id"])
                progressed += 1
            logger.exception("Upload cleanup failed for %s", row["id"])
    return progressed
