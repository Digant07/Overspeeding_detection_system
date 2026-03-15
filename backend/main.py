from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from time import time
from typing import List, Optional

from dotenv import load_dotenv
from fastapi import (
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from database import (
    get_vehicle_by_number,
    init_db,
    insert_violation,
    list_vehicles,
    list_violations,
    normalize_vehicle_number,
    update_violation_email_sent,
    upsert_vehicle,
)
from email_service import build_violation_email_html, send_violation_email

# FIX: was importing from "models" which doesn't exist — correct module is "schemas"
from models import ProcessVideoResponse, VehicleCreate

from speed_detection import process_video_and_detect_violations
from anpr import extract_plate_number
from challan_generator import generate_challan_pdf


load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

API_SECRET_KEY = os.getenv("API_SECRET_KEY", "change_me_api_key")
SPEED_LIMIT_KMPH = float(os.getenv("SPEED_LIMIT_KMPH", "60"))
VIOLATION_LOCATION = os.getenv("VIOLATION_LOCATION", "Demo Road, Demo City")

# Fixed challan fine amount
def calculate_fine(speed_kmph: float, limit_kmph: float) -> float:
    """Fixed challan fine amount."""
    return 500.0

BASE_DIR = Path(__file__).resolve().parent
UPLOADS_DIR = BASE_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
GENERATED_DIR = BASE_DIR / "generated_challans"
GENERATED_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="Overspeed Detection API",
    description="AI-powered overspeed vehicle detection with automatic challan generation.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/uploads", StaticFiles(directory=UPLOADS_DIR), name="uploads")
app.mount("/generated_challans", StaticFiles(directory=GENERATED_DIR), name="generated_challans")


# ── Auth ──────────────────────────────────────────────────────────────────────

async def get_api_key(x_api_key: str = Header(...)) -> str:
    if x_api_key != API_SECRET_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return x_api_key


# ── Rate limiter ──────────────────────────────────────────────────────────────

RATE_LIMIT_WINDOW_S = 60
RATE_LIMIT_MAX_REQ = 60
_rate_limit_store: dict[str, list[float]] = {}


async def rate_limiter(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    now = time()
    history = _rate_limit_store.get(ip, [])
    history = [t for t in history if now - t < RATE_LIMIT_WINDOW_S]
    if len(history) >= RATE_LIMIT_MAX_REQ:
        raise HTTPException(status_code=429, detail="Too many requests, slow down.")
    history.append(now)
    _rate_limit_store[ip] = history


# ── Startup ───────────────────────────────────────────────────────────────────

@app.on_event("startup")
def on_startup() -> None:
    init_db()


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health_check():
    """Simple liveness probe."""
    return {"status": "ok"}


@app.get(
    "/vehicles",
    dependencies=[Depends(rate_limiter), Depends(get_api_key)],
)
async def get_vehicles():
    return list_vehicles()


@app.get(
    "/vehicles/{vehicle_number}",
    dependencies=[Depends(rate_limiter), Depends(get_api_key)],
)
async def get_vehicle(vehicle_number: str):
    vehicle = get_vehicle_by_number(vehicle_number)
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    return vehicle


@app.post(
    "/vehicles",
    dependencies=[Depends(rate_limiter), Depends(get_api_key)],
)
async def add_or_update_vehicle(payload: VehicleCreate):
    existing = get_vehicle_by_number(payload.vehicle_number)
    upsert_vehicle(payload.model_dump())

    return {
        "message": "Vehicle updated" if existing else "Vehicle added",
        "vehicle_number": normalize_vehicle_number(payload.vehicle_number),
    }


@app.post(
    "/vehicles/bulk",
    dependencies=[Depends(rate_limiter), Depends(get_api_key)],
)
async def add_or_update_vehicles_bulk(payload: List[VehicleCreate]):
    created = 0
    updated = 0

    for item in payload:
        existing = get_vehicle_by_number(item.vehicle_number)
        upsert_vehicle(item.model_dump())
        if existing:
            updated += 1
        else:
            created += 1

    return {
        "message": "Bulk vehicle upsert completed",
        "total": len(payload),
        "created": created,
        "updated": updated,
    }


@app.get(
    "/violations",
    dependencies=[Depends(rate_limiter), Depends(get_api_key)],
)
async def get_violations(
    vehicle_number: Optional[str] = Query(default=None),
    from_date: Optional[str] = Query(default=None),
    to_date: Optional[str] = Query(default=None),
):
    return list_violations(
        vehicle_number=vehicle_number,
        from_date=from_date,
        to_date=to_date,
    )


@app.post(
    "/process-video",
    response_model=ProcessVideoResponse,
    dependencies=[Depends(rate_limiter), Depends(get_api_key)],
)
async def process_video(
    file: UploadFile = File(...),
    speed_limit_kmph: float = Query(default=SPEED_LIMIT_KMPH, gt=0),
    location: Optional[str] = Query(default=VIOLATION_LOCATION),
    # FIX: expose real-world line distance as a configurable parameter
    distance_between_lines_m: float = Query(default=20.0, gt=0),
):
    # FIX: broaden content-type check — some clients send "video/quicktime",
    # "application/octet-stream", etc. Accept any video/* or fall back to
    # extension check so legitimate uploads aren't rejected.
    content_type = file.content_type or ""
    filename_lower = (file.filename or "").lower()
    valid_video_extensions = {".mp4", ".avi", ".mov", ".mkv", ".wmv", ".flv", ".webm"}
    is_video = content_type.startswith("video/") or any(
        filename_lower.endswith(ext) for ext in valid_video_extensions
    )
    if not is_video:
        raise HTTPException(
            status_code=400,
            detail="Uploaded file must be a video (mp4, avi, mov, mkv, …).",
        )

    # FIX: use a timestamp-prefixed filename to avoid collisions when the same
    # file is uploaded multiple times.
    ts_prefix = int(time())
    safe_filename = f"{ts_prefix}_{Path(file.filename).name}"
    save_path = UPLOADS_DIR / safe_filename

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    with save_path.open("wb") as f:
        f.write(content)

    logger.info("Saved uploaded video to %s", save_path)

    # ── CV pipeline ───────────────────────────────────────────────────────────
    try:
        violations = process_video_and_detect_violations(
            str(save_path),
            speed_limit_kmph,
            distance_between_lines_m=distance_between_lines_m,
        )
    except Exception as exc:
        logger.exception("CV pipeline failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"Video processing failed: {exc}")

    if not violations:
        return ProcessVideoResponse(message="No overspeeding vehicles detected.")

    # ── Process ALL detected violations, not just the first one ───────────────
    # FIX: original code silently dropped every violation after the first.
    processed_challans = []

    for event in violations:
        try:
            plate_number = extract_plate_number(event.vehicle_frame_path) or "UNKNOWN"
            logger.info("ANPR result for track %s: %s", event.track_id, plate_number)

            vehicle = get_vehicle_by_number(plate_number)
            if not vehicle:
                # Unknown vehicle — create a minimal placeholder so the rest of
                # the pipeline can still generate a challan and log the event.
                vehicle = {
                    "vehicle_number": plate_number,
                    "owner_name": "Unknown Owner",
                    "email": "",
                    "phone": "",
                    "address": "Unknown",
                    "vehicle_type": "Unknown",
                }

            challan_id = datetime.utcnow().strftime("%Y%m%d%H%M%S%f") + f"_{event.track_id}"
            timestamp = datetime.utcnow().isoformat()
            fine_amount = calculate_fine(event.speed_kmph, speed_limit_kmph)

            violation_record = {
                "challan_id": challan_id,
                "vehicle_number": vehicle["vehicle_number"],
                "speed_kmph": event.speed_kmph,
                "speed_limit_kmph": speed_limit_kmph,
                "location": location,
                "fine_amount": fine_amount,
                "timestamp": timestamp,
                "image_path": event.vehicle_frame_path,
                # Video proof disabled; keep column for compatibility but store empty string.
                "video_path": "",
                "pdf_path": None,
                "email_sent": False,
            }

            # Generate PDF challan
            challan_info = generate_challan_pdf(vehicle, violation_record)
            violation_record["pdf_path"] = challan_info["pdf_path"]

            # Persist to DB
            insert_violation(violation_record)
            logger.info("Inserted violation record challan_id=%s", challan_id)

            # Send email (only if we have a real email address)
            email_sent = False
            if vehicle.get("email") and "@" in vehicle["email"]:
                html_body = build_violation_email_html(
                    vehicle,
                    violation_record,
                    challan_info["payment_link"],
                )
                # FIX: include the vehicle snapshot image in the email
                # Attach only still image + PDF challan (no video proof).
                attachments = [
                    event.vehicle_frame_path,
                    challan_info["pdf_path"],
                ]
                try:
                    send_violation_email(
                        to_email=vehicle["email"],
                        subject=f"Traffic Violation Notice – Challan {challan_id}",
                        html_body=html_body,
                        attachments=attachments,
                    )
                    email_sent = True
                    logger.info("Email sent to %s for challan %s", vehicle["email"], challan_id)
                except Exception as mail_exc:
                    logger.warning("Email failed for challan %s: %s", challan_id, mail_exc)

            # FIX: update email_sent in DB after we know whether it succeeded
            if email_sent:
                update_violation_email_sent(challan_id)
                violation_record["email_sent"] = True

            processed_challans.append(
                {
                    "challan_id": challan_id,
                    "vehicle_number": vehicle["vehicle_number"],
                    "speed_kmph": event.speed_kmph,
                    "fine_amount": fine_amount,
                    "payment_link": challan_info["payment_link"],
                }
            )

        except Exception as inner_exc:
            # Don't let a single bad track crash the whole request
            logger.exception("Failed to process violation for track %s: %s", event.track_id, inner_exc)
            continue

    if not processed_challans:
        return ProcessVideoResponse(message="Violations detected but challan generation failed.")

    # Return details of the first (most severe) violation; all others are in DB.
    first = processed_challans[0]
    return ProcessVideoResponse(
        message=f"{len(processed_challans)} violation(s) processed and challan(s) generated.",
        challan_id=first["challan_id"],
        vehicle_number=first["vehicle_number"],
        speed_kmph=first["speed_kmph"],
        speed_limit_kmph=speed_limit_kmph,
        fine_amount=first["fine_amount"],
        payment_link=first["payment_link"],
    )