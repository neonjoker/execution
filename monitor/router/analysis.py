"""GET /api/analysis endpoints for child-order analysis."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from monitor import db
from monitor.models import AnalysisResponse, ParentOrderListResponse
from monitor.services.analysis_service import (
    get_parent_order_analysis,
    get_parent_orders_for_run,
)

router = APIRouter()


@router.get("/api/analysis/{run_id}/parent-orders", tags=["analysis"])
async def list_parent_orders(
    run_id: str,
    task_id: Optional[str] = Query(default=None),
) -> ParentOrderListResponse:
    """List all parent orders for a completed run."""
    run_row = await db.get_run(run_id)
    if not run_row:
        raise HTTPException(status_code=404, detail="Run not found")
    if run_row["status"] not in ("complete", "error"):
        raise HTTPException(
            status_code=400,
            detail="Run is not completed (analysis only available for completed runs)",
        )

    try:
        orders = await get_parent_orders_for_run(run_id, task_id_filter=task_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return ParentOrderListResponse(
        parent_orders=orders,
        run_id=run_id,
        run_status=run_row["status"],
        total_count=len(orders),
    )


@router.get("/api/analysis/{parent_order_id:path}", tags=["analysis"])
async def get_analysis(
    parent_order_id: str,
    run_id: Optional[str] = Query(default=None),
    include_tca: bool = Query(default=True),
    tca_tolerance_sec: int = Query(default=5),
) -> AnalysisResponse:
    """Get analysis data for a specific parent order."""
    try:
        return await get_parent_order_analysis(
            parent_order_id,
            run_id=run_id,
            include_tca=include_tca,
            tca_tolerance_sec=tca_tolerance_sec,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
