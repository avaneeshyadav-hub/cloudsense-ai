"""GET /security/findings — Security Analysis endpoint."""
import asyncio
import json
import os
from pathlib import Path
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from app.providers.aws.s3_compliance_fetcher import fetch_all_buckets_compliance
from app.providers.aws.s3_compliance_llm import analyse_compliance

router = APIRouter()


def _get_credentials() -> dict:
    """
    Load S3 credentials from the project root .env.

    Directory layout:
        <project-root>/
            .env
            server/
                app/
                    api/
                        routes/
                            security.py  ← this file
    """
    for level in (5, 4, 3):
        candidate = Path(__file__).resolve().parents[level]
        env_file  = candidate / ".env"
        if env_file.exists():
            load_dotenv(env_file)
            break
    else:
        load_dotenv()

    access_key    = os.environ.get("S3_COMPLIANCE_ACCESS_KEY_ID")
    secret_key    = os.environ.get("S3_COMPLIANCE_SECRET_ACCESS_KEY")
    session_token = os.environ.get("S3_COMPLIANCE_SESSION_TOKEN")

    if not access_key or not secret_key:
        raise ValueError(
            "S3_COMPLIANCE_ACCESS_KEY_ID and S3_COMPLIANCE_SECRET_ACCESS_KEY "
            "must be set in the project root .env file."
        )

    return {
        "accessKeyId":     access_key,
        "secretAccessKey": secret_key,
        "sessionToken":    session_token or None,
    }


@router.get("/security/findings")
async def get_security_findings():
    """
    1. Fetches raw compliance snapshots for all S3 buckets.
    2. Sends them to the LLM (analyse_compliance).
    3. Returns the parsed LLM analysis as JSON.
    """
    try:
        credentials = _get_credentials()

        # Step 1 — fetch raw compliance data (blocking boto3 calls → run in thread)
        raw_results: list[dict] = await asyncio.to_thread(
            fetch_all_buckets_compliance,
            credentials,
            None,  # bucket_names=None → auto-discover
        )

        if not raw_results:
            raise HTTPException(
                status_code=404,
                detail="No S3 buckets found or accessible with the provided credentials.",
            )

        # Step 2 — send to LLM for analysis (also blocking → run in thread)
        llm_result: str = await asyncio.to_thread(
            analyse_compliance,
            raw_results[:6],   # ← only first 5 buckets
        )

        # Step 3 — parse the LLM JSON string back to a dict and return
        try:
            parsed = json.loads(llm_result)
            print("parsed:",parsed)
        except json.JSONDecodeError:
            # LLM returned non-JSON — return as plain text wrapped in a dict
            parsed = {"analysis": llm_result}

        return JSONResponse(content=parsed)

    except HTTPException:
        raise  # re-raise 404/403 cleanly

    except ValueError as exc:
        raise HTTPException(status_code=500, detail=f"Configuration error: {exc}")

    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=f"AWS permission error: {exc}")

    except RuntimeError as exc:
        # analyse_compliance raises RuntimeError on LLM failure
        raise HTTPException(status_code=502, detail=f"LLM error: {exc}")

    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Unexpected error: {exc}")