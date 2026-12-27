"""Rank feasible offers without consulting the current result or provider identity."""

from fractions import Fraction
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.policies import ranked

LAYOUT_PATTERN = r"^[a-zA-Z0-9_-]{1,40}$"
Strategy = Literal["best_value", "cheapest", "fastest", "highest_quality", "custom"]
DEFAULT_WEIGHTS = {"quality": 60, "cost": 30, "speed": 10}


class Weights(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    quality: int = Field(ge=0, le=100)
    cost: int = Field(ge=0, le=100)
    speed: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def percentages(self):
        if self.quality + self.cost + self.speed != 100:
            raise ValueError("Weights must total 100")
        return self


def history(db, job):
    rows = db.execute(
        """SELECT seller, count(*) AS samples, count(*) FILTER (WHERE state='PAID') AS paid,
                  round(avg(extract(epoch FROM p.replied_at-j.reserved_at)*1000))::bigint AS mean_ms
           FROM jobs j LEFT JOIN prompts p ON p.job_id=j.id AND p.kind='input' AND p.recipient=j.seller
           WHERE buyer_account=%s AND skill=%s AND state IN ('PAID','REFUNDED')
           AND (%s::text IS NULL OR layout_id=%s)
           AND probe_seller IS NULL AND reason IS DISTINCT FROM 'Review expired' GROUP BY seller""",
        (job["buyer_account"], job["skill"], job.get("layout_id"), job.get("layout_id")),
    )
    return {r["seller"]: (r["paid"], r["samples"], r["mean_ms"]) for r in rows}


def rank_offers(bids, budget, remaining, strategy, history, weights=None):
    eligible = ranked(bids, budget, remaining)
    priorities = {
        "cheapest": {"cost": 100},
        "fastest": {"speed": 100},
        "highest_quality": {"quality": 100},
        "best_value": DEFAULT_WEIGHTS,
        "custom": weights,
    }[strategy]
    scores = {}
    for bid in eligible:
        paid, samples, *timing = history.get(bid["id"], (0, 0))
        eta = Fraction(bid["eta"])
        if timing and timing[0] is not None:
            bid["mean_ms"] = timing[0]
            # Blend observed delivery with the quote for weighted strategies.
            if strategy in ("best_value", "custom"):
                eta = min(Fraction(str(remaining)), (eta + Fraction(timing[0], 1000)) / 2)
        # Neutral beta(2,2) prior reduces the influence of a single trade.
        factors = {
            "quality": Fraction(paid + 2, samples + 4),
            "cost": 1 - Fraction(bid["quote"], budget),
            "speed": 1 - eta / Fraction(str(remaining)),
        }
        score = sum(factors[k] * v for k, v in priorities.items())
        scores[bid["id"]] = score
        bid.update(score=round(float(score), 4), paid=paid, samples=samples, remaining=remaining)
    return sorted(eligible, key=lambda b: (-scores[b["id"]], b["quote"], b["id"]))
