"""Universal Data Ingestion endpoints (/api/ingest/csv, /chat-parser, /confirm)."""

from __future__ import annotations

import anyio
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from auth import auth_rate_limiter, get_current_user
from database import get_db
from models import User
from schemas import (
    ChatParserRequest,
    IngestConfirmRequest,
    IngestConfirmResponse,
    IngestPreviewResponse,
)
from services.ingestion_service import (
    confirm_ingested_skus,
    preview_chat_text,
    preview_csv_upload,
)

router = APIRouter(prefix="/api/ingest", tags=["Universal Data Ingestion"])

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def _limit_ai_import(user: User) -> None:
    """Each import can spend Gemini quota."""
    auth_rate_limiter.check(f"ingest:{user.id}", max_requests=20, window_seconds=300)


@router.post("/csv", response_model=IngestPreviewResponse)
async def ingest_csv_or_excel(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IngestPreviewResponse:
    """Upload a CSV/Excel file and map columns via Gemini Structured Output for preview."""
    _limit_ai_import(current_user)
    raw_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Ukuran file maksimal 5 MB.",
        )
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File kosong atau tidak dapat dibaca.",
        )

    filename = file.filename or "upload.csv"
    if not filename.lower().endswith((".csv", ".txt", ".tsv", ".xlsx", ".xlsm")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Format file tidak didukung. Gunakan .csv atau .xlsx.",
        )

    return await anyio.to_thread.run_sync(
        preview_csv_upload,
        db,
        current_user,
        filename,
        raw_bytes,
    )


@router.post("/chat-parser", response_model=IngestPreviewResponse)
def ingest_chat_parser(
    payload: ChatParserRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IngestPreviewResponse:
    """Parse WA supplier chat or invoice text via Gemini Structured Output for preview."""
    _limit_ai_import(current_user)
    return preview_chat_text(
        db=db,
        user=current_user,
        text=payload.text,
        source_hint=payload.source_hint,
    )


@router.post("/confirm", response_model=IngestConfirmResponse)
def ingest_confirm(
    payload: IngestConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IngestConfirmResponse:
    """Persist confirmed SKUs (with verified HPP & selling price) into the database."""
    return confirm_ingested_skus(
        db=db,
        user=current_user,
        items=payload.items,
    )
