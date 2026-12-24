"""Gradebook and UTB 3-sheet Excel export endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas import ApiResponse, ErrorDetail
from ..services.excel_exporter import (
    content_disposition_attachment,
    export_utb_excel_bytes,
    get_gradebook_payload,
)

router = APIRouter(tags=["Export"])
DB = Annotated[Session, Depends(get_db)]

XLSX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)


@router.get("/courses/{course_id}/gradebook")
def get_course_gradebook(
    course_id: int,
    db: DB,
    include_ai_draft_in_dtp: bool = Query(default=False),
) -> ApiResponse[dict]:
    try:
        payload = get_gradebook_payload(
            db, course_id, include_ai_draft_in_dtp=include_ai_draft_in_dtp
        )
    except LookupError as exc:
        raise HTTPException(
            404, detail=ErrorDetail(code="NOT_FOUND", message=str(exc))
        ) from None
    return ApiResponse(data=payload)


@router.get("/courses/{course_id}/export-utb-excel")
def export_course_utb_excel(
    course_id: int,
    db: DB,
    include_ai_draft_in_dtp: bool = Query(default=False),
) -> Response:
    try:
        xlsx_bytes, shortname = export_utb_excel_bytes(
            db, course_id, include_ai_draft_in_dtp=include_ai_draft_in_dtp
        )
    except LookupError as exc:
        raise HTTPException(
            404, detail=ErrorDetail(code="NOT_FOUND", message=str(exc))
        ) from None
    return Response(
        content=xlsx_bytes,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": content_disposition_attachment(shortname),
            "X-Content-Type-Options": "nosniff",
        },
    )
