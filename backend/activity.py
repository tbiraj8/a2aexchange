"""Read-only handoff states derived from committed gateway work."""

# All quotes for a job share one deadline. Later prompts supersede that round.
# Read the prompt and job together so an acknowledgement cannot race this view.
STAGE_SQL = """
CASE
    WHEN j.state NOT IN ('OPEN', 'RESERVED') THEN 'closed'
    WHEN j.review_until IS NOT NULL THEN
        CASE WHEN j.review_until<=now() THEN 'refund_due' ELSE 'review_required' END
    WHEN j.state='RESERVED' AND j.deadline_at <= now() THEN 'refund_due'
    WHEN j.next_action <= now() THEN 'worker_due'
    WHEN j.processing_at IS NOT NULL THEN 'processing'
    ELSE COALESCE((SELECT CASE p.kind
        WHEN 'quote.request' THEN 'quotes'
        WHEN 'counter' THEN 'counter'
        WHEN 'award' THEN 'acknowledgement'
        WHEN 'input' THEN 'delivery'
        END FROM prompts p WHERE p.job_id=j.id AND p.reply IS NULL ORDER BY p.id DESC LIMIT 1), 'unknown')
END
"""


def activity(db, buyer):
    """Count all active jobs and the last 24 hours of settlement samples."""
    return db.execute(
        f"""WITH work AS (
          SELECT {STAGE_SQL} AS stage, j.reserved, j.state, j.reason, j.bids,
                 j.created_at >= now()-interval '24 hours' AS recent_created,
                 j.review_until IS NULL AND j.deadline_at BETWEEN now()-interval '24 hours'
                                   AND now()-interval '2 seconds' AS measured,
                 t.at - j.created_at AS duration, t.at - j.deadline_at AS refund_lag
          FROM jobs j LEFT JOIN transfers t ON t.job_id=j.id AND t.phase='SETTLE'
          WHERE j.buyer_account=%s AND j.transport='inbox'
            AND (j.state IN ('OPEN','RESERVED')
                 OR t.at >= now()-interval '24 hours'
                 OR j.created_at >= now()-interval '24 hours')
        )
        SELECT count(*) FILTER (WHERE stage<>'closed') AS active_jobs,
               count(*) FILTER (WHERE stage='review_required') AS review_required,
               count(*) FILTER (WHERE stage='quotes') AS quotes,
               count(*) FILTER (WHERE stage='counter') AS counter,
               count(*) FILTER (WHERE stage='acknowledgement') AS acknowledgement,
               count(*) FILTER (WHERE stage IN ('delivery','processing')) AS delivery,
               count(*) FILTER (WHERE stage='processing') AS processing,
               count(*) FILTER (WHERE stage='worker_due') AS worker_due,
               count(*) FILTER (WHERE stage='refund_due') AS refund_due,
               count(*) FILTER (WHERE measured AND
                   (reason='Delivery expired' OR stage='refund_due')) AS refund_samples,
               count(*) FILTER (WHERE measured AND reason='Delivery expired'
                   AND refund_lag <= interval '2 seconds') AS refunds_within_2s,
               coalesce(sum(reserved),0) AS held,
               count(*) FILTER (WHERE state='PAID') AS paid,
               count(*) FILTER (WHERE state='REFUNDED') AS refunded,
               count(*) FILTER (WHERE state='UNMATCHED' AND recent_created) AS unmatched,
               count(*) FILTER (WHERE state='UNFUNDED' AND recent_created) AS unfunded,
               count(*) FILTER (WHERE recent_created) AS submitted_24h,
               count(*) FILTER (WHERE recent_created AND jsonb_array_length(bids) > 0) AS quoted_24h,
               count(*) FILTER (WHERE recent_created AND jsonb_array_length(bids) >= 2) AS competing_24h,
               count(*) FILTER (WHERE reason='Delivery expired') AS expired,
               percentile_disc(0.95) WITHIN GROUP (ORDER BY ceil(extract(epoch FROM duration)*1000))
                   FILTER (WHERE duration IS NOT NULL) AS settlement_p95_ms,
               percentile_disc(0.95) WITHIN GROUP (ORDER BY ceil(extract(epoch FROM refund_lag)*1000))
                   FILTER (WHERE reason='Delivery expired') AS expiry_refund_p95_ms
        FROM work""",
        (buyer,),
    ).fetchone()
