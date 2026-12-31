"""`GET /v1/reports/ncc-kyc?month=YYYY-MM` (contract `bss_ncc_kyc_report`), admins only.

The NCC monthly KYC report as an Excel file (decided 2026-12-14). It holds NINs and NIMC records,
so only staff who may decide KYC may download it, and each download is in the audit log and the
service log with who and which month, never what the file holds.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.bss_lines.api.deps import get_db, require
from app.bss_lines.domain import ncc_kyc, xlsx
from app.bss_lines.domain.staff import Permission
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.bss_lines.repositories.desk_sql import record_desk_event
from app.bss_lines.repositories.ncc_report import SqlNccReportRepository
from common.logging import log_event

router = APIRouter(prefix="/v1")
log = logging.getLogger("ratel.bss.lines.reports")

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/reports/ncc-kyc")
def ncc_kyc_report(
    month: Annotated[str, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
    staff: Annotated[StaffRecord, Depends(require(Permission.VERIFY_KYC))],
    session: Annotated[Session, Depends(get_db)],
) -> Response:
    start, end = ncc_kyc.month_bounds(month)
    subjects = SqlNccReportRepository(session).kyc_subjects(start, end)
    table = ncc_kyc.rows(subjects)
    record_desk_event(
        session,
        area="report",
        action="ncc_kyc_downloaded",
        actor=f"staff:{staff.staff_id}",
        detail=f"{month}, {len(table) - 1} rows",
    )
    log_event(
        log,
        logging.INFO,
        "ncc_kyc.exported",
        month=month,
        rows=len(table) - 1,
        staff_id=staff.staff_id,
    )
    return Response(
        content=xlsx.workbook(f"NCC KYC {month}", table),
        media_type=XLSX,
        headers={
            "Content-Disposition": f'attachment; filename="ratelplus-ncc-kyc-{month}.xlsx"',
            "Cache-Control": "no-store",
        },
    )
