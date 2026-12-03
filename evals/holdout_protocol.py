"""Offline gate for the level holdout protocol. Validation never initializes a provider or authorizes spend.

`tonescope-holdout-v1` is separate from the reviewed `tonescope-live-v1`
protocol (`live_protocol.py`), which stays unchanged.
"""
import argparse
import json
from pathlib import Path
import re

from holdout_gates import GATES
from level_tasks import (HOLDOUT, HOLDOUT_CLASSIFICATION, HOLDOUT_LOCK, MODEL_ARMS, ROOT, canonical_hash,
                         load_holdout, strict_json, text_sha256)
from live_protocol import production_limits

PROTOCOL = ROOT / "evals/holdout_protocol.json"
LOCK = ROOT / "evals/holdout_protocol.lock.json"
SPEC = ROOT / "docs/evaluation/holdout-live-path-spec.md"
# The paid route is OpenAI's own endpoint through AI Gateway with the team's stored
# OpenAI key (BYOK). Other creators, other hosts of the same model (for example
# Azure) and Vercel-key fallback would bill a different account.
ROUTE = {"model_creator": "openai", "provider_slug": "openai", "credential_source": "byok",
         "fallback_to_vercel_keys": "disabled", "pricing_source": "https://ai-gateway.vercel.sh/v1/models"}


def route_errors(verified_model, provider_slug):
    """Reasons a consent's model and provider fall outside the frozen route; empty when allowed."""
    errors = []
    creator, _, name = str(verified_model).partition("/")
    if creator != ROUTE["model_creator"] or not name or "/" in name:
        errors.append("model_creator_not_openai")
    if provider_slug != ROUTE["provider_slug"]:
        errors.append("provider_not_openai")
    return errors


def validate(protocol=PROTOCOL, lock=LOCK, holdout=HOLDOUT, holdout_lock=HOLDOUT_LOCK):
    protocol, lock = Path(protocol), Path(lock)
    if protocol.stat().st_size > 32768 or lock.stat().st_size > 4096:
        raise ValueError("oversized protocol")
    value = strict_json(protocol.read_text(encoding="utf-8"))
    pinned = strict_json(lock.read_text(encoding="utf-8"))
    digest = canonical_hash(value)
    if digest != pinned.get("protocol_sha256"):
        raise ValueError("frozen protocol digest mismatch")
    if text_sha256(SPEC) != pinned.get("spec_sha256"):
        raise ValueError("frozen protocol specification digest mismatch")
    if (value.get("schema_version") != 1 or value.get("protocol_id") != "tonescope-holdout-v1"
            or value.get("live_authorized") is not False):
        raise ValueError("protocol cannot authorize live execution")
    corpus = load_holdout(holdout, holdout_lock)
    frozen = strict_json(Path(holdout_lock).read_text(encoding="utf-8"))
    if value["holdout"] != {"corpus": HOLDOUT.relative_to(ROOT).as_posix(), "corpus_sha256": frozen["corpus_sha256"],
                            "capability_spec_sha256": frozen["capability_spec_sha256"],
                            "classification": HOLDOUT_CLASSIFICATION}:
        raise ValueError("holdout identity mismatch")
    source = (ROOT / "services/audio-assistant/agent/lib/service.ts").read_text(encoding="utf-8")
    policy_source = (ROOT / "services/audio-assistant/agent/lib/live-policy.ts").read_text(encoding="utf-8")
    actual = production_limits(source, policy_source)
    if any(actual.get(key) != number for key, number in value["limits"].items()):
        raise ValueError("production limits drift")
    schedule = value["schedule"]
    if (schedule["holdout_tasks"] != len(corpus["tasks"]) or schedule["repetitions"] != corpus["model_repetitions"]
            or schedule["primary_arm"] != GATES["primary_arm"] or schedule["primary_arm"] not in MODEL_ARMS
            or schedule["paired_arms"] != ["unchanged", "rules"] or schedule["retries"] != 0):
        raise ValueError("holdout schedule drift")
    scored = schedule["holdout_tasks"] * schedule["repetitions"]
    maximum = scored + schedule["setup_requests"] + schedule["lifecycle_requests"]
    if (scored != schedule["scored_requests"] or maximum != schedule["maximum_requests"]
            or maximum * value["limits"]["tool_calls"] != schedule["maximum_generations"]):
        raise ValueError("request or generation denominator mismatch")
    if value["provider_route"] != ROUTE:
        raise ValueError("provider route drift")
    if value["gates_sha256"] != canonical_hash(GATES):
        raise ValueError("holdout gates drift")
    accepted = re.search(r"export const HOLDOUT_PROTOCOL_SHA256='([a-f0-9]{64})';", policy_source)
    if not accepted or accepted[1] != digest:
        raise ValueError("service does not accept this protocol digest")
    return {"status": "passed", "protocol_sha256": digest, "scored_requests": scored,
            "maximum_requests": maximum, "maximum_generations": schedule["maximum_generations"],
            "provider_route": ROUTE, "live_authorized": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", type=Path, default=PROTOCOL)
    parser.add_argument("--lock", type=Path, default=LOCK)
    args = parser.parse_args()
    print(json.dumps(validate(args.protocol, args.lock), indent=2))
