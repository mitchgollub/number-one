"""Shared risk-routing resolver and model route selection."""

from __future__ import annotations

from .util import N1Error, match_path

TIERS = ("mechanical", "standard", "high-risk")


def resolve_tier(
    task_type: str,
    targets: list[str],
    config,
    requested: str = "auto",
) -> tuple[str, str]:
    """Resolve a risk tier and a human-readable rationale.

    Explicit requests always win. Automatic routing is deliberately simple:
    sensitive targets escalate, away-team investigations default to standard
    (read-only), repairs default to standard, and small engagements are
    mechanical.
    """
    if requested in TIERS:
        return requested, "explicit risk tier"

    sensitive = config.get("sensitivePatterns", [])
    hits = [target for target in targets if match_path(target, sensitive)]
    if hits:
        return "high-risk", "target touches sensitive path: " + ", ".join(hits)

    if task_type == "away":
        return "standard", "away-team investigation is read-only by default"

    if task_type == "repair":
        return "standard", "repair work defaults to standard risk"

    if len(targets) <= 2:
        return "mechanical", "small, non-sensitive engage scope"

    return "standard", "multi-path engage scope"


def model_for(tier: str, task_type: str, config) -> str:
    models = config.get("models", {})
    key = tier
    if task_type == "away" and tier != "high-risk":
        key = "away"
    model = models.get(key) or models.get("standard")
    if not model:
        raise N1Error(f"no model route configured for {key}; set models.{key}")
    return model


def requires_review(config, tier: str, delivery: str) -> bool:
    rules = config.get("requireReview", {})
    if tier == "high-risk" and rules.get("highRisk", True):
        return True
    if delivery == "github-pr" and rules.get("githubPr", True):
        return True
    return False
