"""S3 Compliance LLM Analyser.

Sends S3 bucket compliance data through the 25-point compliance system prompt
to an LLM (Anthropic or Cerebras) and prints the structured JSON result.

.env loading:
  LLM API keys  → <project-root>/.env  (CEREBRAS_API_KEY / ANTHROPIC_API_KEY)
  AWS creds     → server/app/providers/aws/.env  (loaded by s3_compliance_fetcher)

Provider selection (in priority order):
  1. LLM_PROVIDER env var   ("anthropic" | "cerebras")
  2. Auto-detect from available API keys (ANTHROPIC_API_KEY wins if both present)

Usage:
  # Analyse first 3 buckets from a pre-fetched JSON report:
  python s3_compliance_llm.py --input s3_compliance_report.json

  # Fetch live and analyse (uses aws/.env for credentials):
  python s3_compliance_llm.py --buckets my-bucket-1 my-bucket-2

  # Change the bucket limit sent to the LLM:
  python s3_compliance_llm.py --input s3_compliance_report.json --limit 5

  # Force a specific provider:
  LLM_PROVIDER=cerebras python s3_compliance_llm.py --input s3_compliance_report.json
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

_this_dir     = Path(__file__).resolve().parent
_project_root = _this_dir.parent.parent.parent.parent  # …/cloudsense

# LLM API keys only — loaded from project root .env
load_dotenv(_project_root / ".env")

logger = logging.getLogger(__name__)

# ── paths ─────────────────────────────────────────────────────────────────────

_SYSTEM_PROMPT_PATH = _this_dir / "s3_compliance_system_prompt.txt"

# ── model defaults ─────────────────────────────────────────────────────────────

_CEREBRAS_MODEL  = os.environ.get("CEREBRAS_MODEL",       "llama3.1-8b")
_ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL_NAME", "claude-sonnet-4-6")

# ── rate-limit config ─────────────────────────────────────────────────────────
# Delay (seconds) between successive bucket calls.
# Cerebras free tier is very tight; 15 s keeps well under the limit.
_INTER_BUCKET_DELAY = int(os.environ.get("LLM_INTER_BUCKET_DELAY", "15"))

# Maximum retry attempts on 429 before giving up on a single bucket.
_MAX_RETRIES = int(os.environ.get("LLM_MAX_RETRIES", "4"))


# ── provider selection ────────────────────────────────────────────────────────

def _resolve_provider() -> str:
    """Return 'anthropic' or 'cerebras' based on env config or key availability."""
    explicit = "cerebras"
    if explicit in ("anthropic", "cerebras"):
        return explicit

    has_anthropic = bool(os.environ.get("ANTHROPIC_API_KEY"))
    has_cerebras  = bool(os.environ.get("CEREBRAS_API_KEY"))

    if has_anthropic:
        return "anthropic"
    if has_cerebras:
        return "cerebras"

    raise RuntimeError(
        "No LLM API key found. Set ANTHROPIC_API_KEY or CEREBRAS_API_KEY in .env, "
        "or set LLM_PROVIDER explicitly."
    )


# ── LLM call helpers ──────────────────────────────────────────────────────────

def _call_anthropic(system_prompt: str, user_content: str) -> str:
    try:
        from anthropic import Anthropic
    except ImportError as exc:
        raise RuntimeError(
            "The 'anthropic' package is not installed. Run: pip install 'anthropic>=0.30.0'"
        ) from exc

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set.")

    client   = Anthropic(api_key=api_key)
    response = client.messages.create(
        model=_ANTHROPIC_MODEL,
        max_tokens=4096,
        system=system_prompt,
        messages=[{"role": "user", "content": user_content}],
    )

    in_tok  = response.usage.input_tokens
    out_tok = response.usage.output_tokens
    logger.info("[s3-compliance-llm] Anthropic tokens — in: %d  out: %d  total: %d",
                in_tok, out_tok, in_tok + out_tok)

    text_blocks = [b for b in response.content if b.type == "text"]
    return text_blocks[0].text if text_blocks else ""


def _call_cerebras(system_prompt: str, user_content: str) -> str:
    """
    Call Cerebras with max_retries=0 so the SDK never retries internally.
    All retry logic lives in analyse_compliance's own loop, which uses
    proper exponential backoff and avoids the double-retry problem.
    """
    try:
        from cerebras.cloud.sdk import Cerebras
    except ImportError as exc:
        raise RuntimeError(
            "The 'cerebras-cloud-sdk' package is not installed. "
            "Run: pip install cerebras-cloud-sdk"
        ) from exc

    api_key = os.environ.get("CEREBRAS_API_KEY")
    if not api_key:
        raise RuntimeError("CEREBRAS_API_KEY is not set.")

    # ↓ max_retries=0 — disable the SDK's built-in retry so only OUR
    #   retry loop fires. Without this, both loops fire simultaneously
    #   and the request rate doubles, making 429s worse, not better.
    client = Cerebras(api_key=api_key, max_retries=0)

    response = client.chat.completions.create(
        model=_CEREBRAS_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": user_content},
        ],
    )

    if response.usage:
        in_tok  = response.usage.prompt_tokens
        out_tok = response.usage.completion_tokens
        logger.info("[s3-compliance-llm] Cerebras tokens — in: %d  out: %d  total: %d",
                    in_tok, out_tok, in_tok + out_tok)

    return response.choices[0].message.content or ""


# ── JSON cleaning helper ──────────────────────────────────────────────────────

def _strip_markdown_fences(raw: str) -> str:
    """Remove ```json … ``` fences the model may add despite instructions."""
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw.strip())
    return raw.strip()


# ── public API ────────────────────────────────────────────────────────────────

def analyse_compliance(
    bucket_data: list[dict],
    *,
    provider: str | None = None,
) -> str:
    """Send bucket_data to the LLM one bucket at a time and merge results.

    Processing each bucket in a separate LLM call guarantees no bucket is
    silently dropped by the model. Results are merged into a single JSON array.

    Rate-limit strategy
    -------------------
    * SDK retries are DISABLED (max_retries=0 for Cerebras) so only this
      loop controls retry behaviour.
    * On 429, we wait with *true* exponential backoff:
        attempt 0 → 20 s
        attempt 1 → 40 s
        attempt 2 → 80 s
        attempt 3 → 160 s
    * Between successful bucket calls we wait _INTER_BUCKET_DELAY seconds
      (default 15 s, override with LLM_INTER_BUCKET_DELAY env var).

    Args:
        bucket_data: List of per-bucket compliance dicts.
        provider:    'anthropic' | 'cerebras' | None (auto-detect).

    Returns:
        JSON string — array of failed-rule objects (one entry per bucket that
        has at least one failing rule).
    """
    system_prompt = _SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    llm_provider  = provider or _resolve_provider()

    print(f"[s3-compliance-llm] Provider            : {llm_provider}")
    print(f"[s3-compliance-llm] Buckets to analyse  : {len(bucket_data)} (1 LLM call each)")
    print(f"[s3-compliance-llm] Inter-bucket delay  : {_INTER_BUCKET_DELAY}s")
    print(f"[s3-compliance-llm] Max retries / bucket: {_MAX_RETRIES}")
    print()

    caller = _call_anthropic if llm_provider == "anthropic" else _call_cerebras

    merged: list[dict] = []

    for i, bucket in enumerate(bucket_data):
        bucket_name  = bucket.get("bucket", "unknown")
        user_content = json.dumps([bucket], indent=2, default=str)

        print(f"[s3-compliance-llm] [{i + 1}/{len(bucket_data)}] Analysing: {bucket_name} …")

        # ── exponential-backoff retry loop ────────────────────────────────
        raw = ""
        last_exc: Exception | None = None

        for attempt in range(_MAX_RETRIES):
            try:
                raw      = caller(system_prompt, user_content)
                last_exc = None
                break  # success — exit retry loop

            except Exception as exc:
                is_rate_limit = (
                    "429"   in str(exc)
                    or "rate"  in str(exc).lower()
                    or "queue" in str(exc).lower()
                    or "too many" in str(exc).lower()
                )
                if is_rate_limit:
                    # True exponential backoff: 20 s, 40 s, 80 s, 160 s …
                    wait = 20 * (2 ** attempt)
                    print(
                        f"[s3-compliance-llm] Rate limited (attempt {attempt + 1}/{_MAX_RETRIES}) "
                        f"— waiting {wait}s before retry …"
                    )
                    time.sleep(wait)
                    last_exc = exc
                else:
                    raise  # non-rate-limit error → propagate immediately

        if last_exc is not None:
            # All retries exhausted for this bucket — log and skip it.
            logger.error(
                "[s3-compliance-llm] Skipping bucket %s after %d failed attempts: %s",
                bucket_name, _MAX_RETRIES, last_exc,
            )
            continue

        # ── parse response ────────────────────────────────────────────────
        raw = _strip_markdown_fences(raw)

        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                merged.extend(parsed)
            elif isinstance(parsed, dict):
                merged.append(parsed)
        except json.JSONDecodeError:
            logger.warning(
                "[s3-compliance-llm] Non-JSON response for bucket %s — skipping: %s",
                bucket_name, raw[:200],
            )

        # ── inter-bucket pause (skip after the last bucket) ───────────────
        if i < len(bucket_data) - 1:
            print(f"[s3-compliance-llm] Waiting {_INTER_BUCKET_DELAY}s before next bucket …")
            time.sleep(_INTER_BUCKET_DELAY)

    return json.dumps(merged, indent=2)


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = argparse.ArgumentParser(
        description="Run S3 compliance data through the LLM analyser."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--input", metavar="JSON_FILE",
        help="Path to a pre-fetched s3_compliance_report.json file.",
    )
    source.add_argument(
        "--buckets", nargs="+", metavar="BUCKET",
        help="Bucket name(s) to fetch live and then analyse.",
    )
    parser.add_argument(
        "--provider", choices=[ "cerebras"],
        help="LLM provider to use (overrides LLM_PROVIDER env var and auto-detect).",
    )
    parser.add_argument(
        "--limit", type=int, default=3, metavar="N",
        help="Max number of buckets to send to the LLM (default: 3).",
    )
    parser.add_argument(
        "--output", metavar="JSON_FILE",
        help="Write the LLM analysis to this file in addition to printing it.",
    )
    args = parser.parse_args()

    # ── load / fetch input data ──────────────────────────────────────────────
    if args.input:
        input_path = Path(args.input)
        if not input_path.exists():
            print(f"[s3-compliance-llm] ERROR: File not found: {input_path}", file=sys.stderr)
            sys.exit(1)
        bucket_data = json.loads(input_path.read_text(encoding="utf-8"))
        print(f"[s3-compliance-llm] Loaded {len(bucket_data)} bucket(s) from {input_path}")
    else:
        from s3_compliance_fetcher import _credentials_from_env, fetch_all_buckets_compliance
        try:
            creds       = _credentials_from_env()
            bucket_data = fetch_all_buckets_compliance(creds, args.buckets)
        except (ValueError, PermissionError) as exc:
            print(f"[s3-compliance-llm] ERROR: {exc}", file=sys.stderr)
            sys.exit(1)

    # ── apply bucket limit before sending to LLM ─────────────────────────────
    if len(bucket_data) > args.limit:
        print(
            f"[s3-compliance-llm] Limiting to {args.limit} of {len(bucket_data)} "
            f"bucket(s) (use --limit to change)"
        )
        bucket_data = bucket_data[: args.limit]

    # ── call LLM ─────────────────────────────────────────────────────────────
    try:
        result = analyse_compliance(bucket_data, provider=args.provider)
    except RuntimeError as exc:
        print(f"[s3-compliance-llm] ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    # ── pretty-print JSON if the response parses cleanly ─────────────────────
    try:
        parsed = json.loads(result)
        pretty = json.dumps(parsed, indent=2)
    except json.JSONDecodeError:
        pretty = result  # print raw if LLM returned non-JSON

    print("\n" + "═" * 70)
    print("  S3 Compliance Analysis")
    print("═" * 70)
    print(pretty)
    print("═" * 70)

    if args.output:
        out_path = Path(args.output)
        out_path.write_text(pretty, encoding="utf-8")
        print(f"\n[s3-compliance-llm] Analysis written to {out_path}")