"""Post-hoc calibration for rules-v1 confidence scores (isotonic regression).

`engines.confidence.score_field` emits a heuristic score, not a calibrated probability
(ADR-005). This module fits a monotone mapping raw score -> observed frequency on an
eval set of (score, was_correct) pairs, so reported confidence matches observed
accuracy on that set. Fit + predict are deterministic and dependency-free.

Pool Adjacent Violators on equal-weight points: observations are sorted by score and
merged into blocks while adjacent block means decrease. predict() is a monotone
piecewise function: flat within each fitted block, linearly interpolated across the
gaps between adjacent blocks, and clamped flat outside the fitted range.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class IsoBlock:
    """One fitted block: raw scores in [x0, x1] map to `mean` observed frequency."""

    x0: float
    x1: float
    mean: float
    n: int


class IsotonicCalibrator:
    """Monotone mapping from a raw confidence score to a calibrated probability."""

    __slots__ = ("blocks", "n_fitted")

    def __init__(self) -> None:
        self.blocks: list[IsoBlock] = []
        self.n_fitted: int = 0

    def fit(self, pairs: list[tuple[float, bool]]) -> "IsotonicCalibrator":
        """pairs: (raw score in [0,1], correct bool). Raises on empty input."""
        pts = sorted((float(c), bool(ok)) for c, ok in pairs)
        if not pts:
            raise ValueError("cannot fit a calibrator on zero pairs")
        for c, _ in pts:
            if not math.isfinite(c) or not 0.0 <= c <= 1.0:
                raise ValueError(f"raw score {c!r} is outside [0, 1]")
        # Pool equal scores first: contradictory labels at one x become one block with
        # the observed frequency, so fitted blocks have strictly increasing x ranges.
        agg: list[list[float]] = []
        for x, y in pts:
            if agg and agg[-1][0] == x:
                agg[-1][2] += float(y)
                agg[-1][3] += 1.0
            else:
                agg.append([x, x, float(y), 1.0])
        # Each aggregated point starts as its own block; merge while a block's mean
        # exceeds its successor's (the only violation of non-decreasing monotonicity).
        blocks: list[list[float]] = []
        for b in agg:
            blocks.append([b[0], b[1], b[2], b[3]])
            while len(blocks) >= 2:
                prev, cur = blocks[-2], blocks[-1]
                if prev[2] / prev[3] <= cur[2] / cur[3]:
                    break
                blocks[-2] = [prev[0], cur[1], prev[2] + cur[2], prev[3] + cur[3]]
                blocks.pop()
        self.blocks = [IsoBlock(b[0], b[1], b[2] / b[3], int(b[3])) for b in blocks]
        self.n_fitted = len(pts)
        return self

    def predict(self, score: float) -> float:
        """Calibrated probability for a raw score. Monotone non-decreasing."""
        x = max(0.0, min(1.0, float(score)))
        b = self.blocks
        if not b:
            raise ValueError("calibrator is not fitted")
        if x <= b[0].x0:
            return b[0].mean
        if x >= b[-1].x1:
            return b[-1].mean
        for i, blk in enumerate(b):
            if x <= blk.x1:
                return blk.mean
            nxt = b[i + 1]
            if x < nxt.x0:
                span = nxt.x0 - blk.x1
                t = (x - blk.x1) / span if span > 0 else 0.0
                return blk.mean + t * (nxt.mean - blk.mean)
        return b[-1].mean

    def to_dict(self) -> dict:
        return {
            "type": "isotonic-pava",
            "n_fitted": self.n_fitted,
            "blocks": [
                {"x0": b.x0, "x1": b.x1, "mean": round(b.mean, 6), "n": b.n}
                for b in self.blocks
            ],
        }

    @classmethod
    def from_dict(cls, doc: dict) -> "IsotonicCalibrator":
        if doc.get("type") != "isotonic-pava":
            raise ValueError(f"unknown calibrator type {doc.get('type')!r}")
        c = cls()
        c.blocks = [IsoBlock(float(b["x0"]), float(b["x1"]), float(b["mean"]), int(b["n"]))
                    for b in doc["blocks"]]
        c.n_fitted = int(doc["n_fitted"])
        if any(blk.mean > c.blocks[i + 1].mean for i, blk in enumerate(c.blocks[:-1])):
            raise ValueError("calibrator blocks are not non-decreasing")
        return c


def expected_calibration_error(pairs: list[tuple[float, bool]], n_buckets: int = 10) -> float:
    """Count-weighted mean |bucket accuracy - bucket mean confidence|, matching
    relayiq.benchmark.calibration.evaluate's bucket scheme (lo <= c < hi; 1.0 -> last)."""
    n = len(pairs)
    if n == 0:
        raise ValueError("ECE is undefined on zero pairs")
    ece = 0.0
    for i in range(n_buckets):
        lo, hi = i / n_buckets, (i + 1) / n_buckets
        inb = [(c, ok) for c, ok in pairs if lo <= c < hi or (i == n_buckets - 1 and c == 1.0)]
        if not inb:
            continue
        mean_c = sum(c for c, _ in inb) / len(inb)
        acc = sum(1 for _, ok in inb if ok) / len(inb)
        ece += (len(inb) / n) * abs(acc - mean_c)
    return ece


def reliability_table(pairs: list[tuple[float, bool]], n_buckets: int = 10) -> list[dict]:
    """Same bucket scheme as calibration.evaluate for side-by-side reporting."""
    n = len(pairs)
    out = []
    for i in range(n_buckets):
        lo, hi = i / n_buckets, (i + 1) / n_buckets
        inb = [(c, ok) for c, ok in pairs if lo <= c < hi or (i == n_buckets - 1 and c == 1.0)]
        if not inb:
            out.append({"bucket": f"{lo:.1f}-{hi:.1f}", "n": 0,
                        "mean_confidence": None, "accuracy": None})
            continue
        out.append({
            "bucket": f"{lo:.1f}-{hi:.1f}", "n": len(inb),
            "mean_confidence": round(sum(c for c, _ in inb) / len(inb), 4),
            "accuracy": round(sum(1 for _, ok in inb if ok) / len(inb), 4),
        })
    return out
