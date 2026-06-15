"""AI data validation API — POST /api/ai/data-validate."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.ai_data_validate import DataValidateRequest, run_ai_data_validation
from app.utils.auth import get_current_user

router = APIRouter(prefix="/api/ai", tags=["AI Data Validate"])


@router.post("/data-validate")
async def data_validate(
    body: DataValidateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """AI-powered data validation for import data."""
    return await run_ai_data_validation(body, db)
