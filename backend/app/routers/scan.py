import time
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.scan_log import ScanLog
from app.models.user import User, UserRole
from app.auth.dependencies import require_role
from app.schemas.scan import ScanResponse
from app.services.textract import extract_text_from_image
from app.services.parser import parse_medicine_strip

router = APIRouter(tags=["Scan"])

ALLOWED_CONTENT_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/tiff",
    "application/octet-stream",
}


@router.post("/scan", response_model=ScanResponse, status_code=status.HTTP_200_OK)
async def scan_medicine_strip(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DONOR)),
):
    """Scan medicine strip photo via AWS Textract, parse details, and log to scan_log."""
    content_type = file.content_type or ""
    filename = (file.filename or "").lower()
    is_image_ext = any(
        filename.endswith(ext)
        for ext in [".jpg", ".jpeg", ".png", ".webp", ".tiff", ".bmp"]
    )

    if not (content_type.startswith("image/") or content_type in ALLOWED_CONTENT_TYPES or is_image_ext):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must be an image (JPEG, PNG, WebP, TIFF)",
        )

    image_bytes = await file.read()
    if not image_bytes or len(image_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty",
        )

    start_time = time.perf_counter()
    try:
        lines = extract_text_from_image(image_bytes)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AWS Textract text extraction failed: {str(e)}",
        )

    parsed = parse_medicine_strip(lines)
    latency_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

    scan_log = ScanLog(
        user_id=current_user.id,
        parsed_name=parsed["name"],
        parsed_strength=parsed["strength"],
        parsed_expiry=parsed["expiry"],
        is_expired=parsed["is_expired"],
        latency_ms=latency_ms,
    )
    db.add(scan_log)
    db.commit()

    return ScanResponse(
        name=parsed["name"],
        strength=parsed["strength"],
        expiry=parsed["expiry"],
        is_expired=parsed["is_expired"],
        raw_text="\n".join(lines) if lines else None,
    )
