"""Human-in-the-Loop Approval Gate state machine & Audit Log endpoints."""

from __future__ import annotations

import csv
import io
import json
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from auth import get_current_user
from database import get_db
from models import AuditLog, PendingApproval, SKU, User
from schemas import (
    ApprovalActionResponse,
    ApprovalApproveRequest,
    ApprovalEditRequest,
    ApprovalRejectRequest,
    AuditLogListResponse,
    AuditLogOut,
    PendingApprovalOut,
    SKUOut,
)
from services.agent_orchestrator import serialize_pending_approval
from services.margin_engine import calculate_sku_margin, evaluate_sku
from services.telegram_service import send_rfq_message

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Approval Gate & Audit Logs"])


def _apply_revisions(
    db: Session,
    user: User,
    proposed: dict[str, Any],
    price_updates_rev: list | None,
    bundle_price_rev: float | None,
) -> dict[str, Any]:
    """Apply manual edits to proposed prices/bundles and recompute margins deterministically."""
    updated = dict(proposed)

    if price_updates_rev:
        rev_map = {
            r.sku_code.strip().upper(): float(r.proposed_price)
            for r in price_updates_rev
        }
        new_price_updates: list[dict[str, Any]] = []
        total_lift = 0.0
        for item in updated.get("price_updates", []):
            code = str(item.get("sku_code", "")).upper()
            entry = dict(item)
            if code in rev_map:
                new_price = rev_map[code]
                hpp = float(entry.get("current_hpp", 0.0))
                admin_pct = float(entry.get("admin_fee_pct", 6.0))
                metrics = calculate_sku_margin(
                    selling_price=new_price,
                    hpp=hpp,
                    admin_fee_pct=admin_pct,
                )
                entry["proposed_price"] = new_price
                entry["projected_margin_bersih"] = metrics["margin_bersih"]
                entry["projected_margin_pct"] = metrics["margin_pct"]
                cur_margin = float(entry.get("current_margin_bersih", 0.0))
                stock = int(entry.get("stock", 1))
                entry["projected_monthly_lift_idr"] = round(
                    max(0.0, metrics["margin_bersih"] - cur_margin) * max(stock, 1) * 2.0,
                    2,
                )
            total_lift += float(entry.get("projected_monthly_lift_idr", 0.0))
            new_price_updates.append(entry)
        updated["price_updates"] = new_price_updates
        updated["monthly_repricing_lift_idr"] = round(total_lift, 2)

    if bundle_price_rev is not None:
        new_bundles: list[dict[str, Any]] = []
        for b in updated.get("bundle_promotions", []):
            entry = dict(b)
            normal_total = float(entry.get("normal_total_price", bundle_price_rev))
            primary_sku = (
                db.query(SKU)
                .filter(
                    SKU.user_id == user.id,
                    SKU.sku_code == str(entry.get("primary_sku_code", "")).upper(),
                )
                .first()
            )
            dead_sku = (
                db.query(SKU)
                .filter(
                    SKU.user_id == user.id,
                    SKU.sku_code == str(entry.get("deadstock_sku_code", "")).upper(),
                )
                .first()
            )
            combined_hpp = (
                (float(primary_sku.hpp) if primary_sku else 0.0)
                + (float(dead_sku.hpp) if dead_sku else 0.0)
            )
            avg_admin = (
                (
                    (float(primary_sku.admin_fee_pct) if primary_sku else 6.0)
                    + (float(dead_sku.admin_fee_pct) if dead_sku else 6.0)
                )
                / 2.0
            )
            metrics = calculate_sku_margin(
                selling_price=bundle_price_rev,
                hpp=combined_hpp,
                admin_fee_pct=avg_admin,
            )
            entry["bundle_price"] = float(bundle_price_rev)
            entry["discount_pct"] = (
                round(((normal_total - bundle_price_rev) / normal_total) * 100.0, 1)
                if normal_total > 0
                else 0.0
            )
            entry["bundle_margin_bersih"] = metrics["margin_bersih"]
            entry["bundle_margin_pct"] = metrics["margin_pct"]
            new_bundles.append(entry)
        updated["bundle_promotions"] = new_bundles

    return updated


@router.get("/approvals", response_model=list[PendingApprovalOut])
def list_approvals(
    status_filter: str | None = Query(
        default=None,
        alias="status",
        description="Filter status: PENDING_APPROVAL, EXECUTING, EXECUTED, atau REJECTED",
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PendingApprovalOut]:
    """List approval gate items for the active user, newest first."""
    query = db.query(PendingApproval).filter(PendingApproval.user_id == current_user.id)
    if status_filter:
        query = query.filter(PendingApproval.status == status_filter.strip().upper())
    rows = query.order_by(PendingApproval.id.desc()).all()
    return [serialize_pending_approval(row) for row in rows]


@router.post("/approvals/{approval_id}/edit", response_model=PendingApprovalOut)
def edit_approval(
    approval_id: int,
    payload: ApprovalEditRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PendingApprovalOut:
    """Edit proposed prices, bundle price, or RFQ draft while status is PENDING_APPROVAL."""
    approval = (
        db.query(PendingApproval)
        .filter(
            PendingApproval.id == approval_id,
            PendingApproval.user_id == current_user.id,
        )
        .first()
    )
    if approval is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usulan persetujuan tidak ditemukan.",
        )
    if approval.status != "PENDING_APPROVAL":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Usulan tidak dapat diedit karena sudah berstatus {approval.status}.",
        )

    try:
        proposed = json.loads(approval.proposed_changes_json)
    except json.JSONDecodeError:
        proposed = {}

    revised = _apply_revisions(
        db=db,
        user=current_user,
        proposed=proposed,
        price_updates_rev=payload.price_updates,
        bundle_price_rev=payload.bundle_price,
    )

    approval.proposed_changes_json = json.dumps(revised, ensure_ascii=False)
    approval.projected_savings_idr = round(
        float(revised.get("monthly_repricing_lift_idr", 0.0))
        + float(revised.get("bundle_cashflow_unlock_idr", 0.0)),
        2,
    )
    if payload.rfq_message is not None:
        approval.rfq_message = payload.rfq_message.strip()

    db.commit()
    db.refresh(approval)
    return serialize_pending_approval(approval)


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalActionResponse)
def approve_and_execute(
    approval_id: int,
    payload: ApprovalApproveRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApprovalActionResponse:
    """
    Atomically lock approval (PENDING_APPROVAL -> EXECUTING -> EXECUTED),
    apply SKU price/bundle updates, send Telegram RFQ, and record audit logs.
    """
    # Strict atomic state lock to prevent double-click / race conditions
    locked_rows = (
        db.query(PendingApproval)
        .filter(
            PendingApproval.id == approval_id,
            PendingApproval.user_id == current_user.id,
            PendingApproval.status == "PENDING_APPROVAL",
        )
        .update({"status": "EXECUTING"}, synchronize_session=False)
    )
    db.commit()

    if locked_rows == 0:
        existing = (
            db.query(PendingApproval)
            .filter(
                PendingApproval.id == approval_id,
                PendingApproval.user_id == current_user.id,
            )
            .first()
        )
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Usulan persetujuan tidak ditemukan.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Aksi sudah diproses atau sedang dieksekusi (status: {existing.status}).",
        )

    approval = (
        db.query(PendingApproval)
        .filter(PendingApproval.id == approval_id, PendingApproval.user_id == current_user.id)
        .first()
    )
    assert approval is not None

    try:
        req = payload or ApprovalApproveRequest()
        try:
            proposed = json.loads(approval.proposed_changes_json)
        except json.JSONDecodeError:
            proposed = {}

        if req.price_updates or req.bundle_price is not None:
            proposed = _apply_revisions(
                db=db,
                user=current_user,
                proposed=proposed,
                price_updates_rev=req.price_updates,
                bundle_price_rev=req.bundle_price,
            )
            approval.proposed_changes_json = json.dumps(proposed, ensure_ascii=False)
            approval.projected_savings_idr = round(
                float(proposed.get("monthly_repricing_lift_idr", 0.0))
                + float(proposed.get("bundle_cashflow_unlock_idr", 0.0)),
                2,
            )

        if req.rfq_message is not None:
            approval.rfq_message = req.rfq_message.strip()

        approver = (req.approver_name or f"{current_user.name} ({current_user.store_name})").strip()[:120]
        now = datetime.now(timezone.utc)
        touched_skus: dict[int, SKU] = {}

        # 1. Execute storefront pricing updates in SQLite
        price_updates = proposed.get("price_updates") or []
        for item in price_updates:
            code = str(item.get("sku_code", "")).upper()
            sku = (
                db.query(SKU)
                .filter(SKU.user_id == current_user.id, SKU.sku_code == code)
                .first()
            )
            if sku is not None:
                sku.selling_price = float(item["proposed_price"])
                sku.updated_at = now
                touched_skus[sku.id] = sku

        # 2. Execute dead-stock bundle activation in SQLite
        bundle_promotions = proposed.get("bundle_promotions") or []
        for b in bundle_promotions:
            dead_code = str(b.get("deadstock_sku_code", "")).upper()
            dead_sku = (
                db.query(SKU)
                .filter(SKU.user_id == current_user.id, SKU.sku_code == dead_code)
                .first()
            )
            if dead_sku is not None:
                dead_sku.is_bundled = True
                dead_sku.bundle_price = float(b["bundle_price"])
                dead_sku.updated_at = now
                touched_skus[dead_sku.id] = dead_sku

        # 3. Send Telegram Bot RFQ webhook (graceful fallback if offline)
        rfq_text = approval.rfq_message or ""
        telegram_result = send_rfq_message(
            rfq_message=rfq_text,
            store_name=current_user.store_name,
            approval_id=approval.id,
        )

        # 4. Record audit trail entries
        created_audits: list[AuditLog] = []
        if price_updates:
            codes_str = ", ".join(str(p.get("sku_code")) for p in price_updates)
            audit_price = AuditLog(
                user_id=current_user.id,
                tool_name="update_storefront_pricing",
                trigger_source=f"Margin {codes_str} < {current_user.min_margin_pct:g}%"[:255],
                approver_name=approver,
                financial_impact_idr=float(proposed.get("monthly_repricing_lift_idr", 0.0)),
                status="EXECUTED",
                webhook_response=json.dumps(
                    {"updated_skus": [p.get("sku_code") for p in price_updates]},
                    ensure_ascii=False,
                ),
            )
            db.add(audit_price)
            created_audits.append(audit_price)

        if bundle_promotions:
            bundle_names = ", ".join(
                str(b.get("deadstock_sku_code")) for b in bundle_promotions
            )
            audit_bundle = AuditLog(
                user_id=current_user.id,
                tool_name="create_deadstock_bundle",
                trigger_source=f"Dead-Stock {bundle_names} > {current_user.deadstock_days} Hari"[:255],
                approver_name=approver,
                financial_impact_idr=float(proposed.get("bundle_cashflow_unlock_idr", 0.0)),
                status="EXECUTED",
                webhook_response=json.dumps(bundle_promotions, ensure_ascii=False),
            )
            db.add(audit_bundle)
            created_audits.append(audit_bundle)

        audit_webhook = AuditLog(
            user_id=current_user.id,
            tool_name="send_supplier_webhook",
            trigger_source=f"RFQ Approval #{approval.id} — {current_user.store_name}",
            approver_name=approver,
            financial_impact_idr=0.0,
            status="EXECUTED",
            webhook_response=json.dumps(telegram_result, ensure_ascii=False),
        )
        db.add(audit_webhook)
        created_audits.append(audit_webhook)

        # 5. Transition state lock EXECUTING -> EXECUTED
        approval.status = "EXECUTED"
        db.commit()

        db.refresh(approval)
        for a in created_audits:
            db.refresh(a)

        updated_sku_outs: list[SKUOut] = []
        for sku in touched_skus.values():
            db.refresh(sku)
            updated_sku_outs.append(
                evaluate_sku(
                    sku=sku,
                    min_margin_pct=current_user.min_margin_pct,
                    deadstock_days=current_user.deadstock_days,
                )
            )

        return ApprovalActionResponse(
            approval=serialize_pending_approval(approval),
            updated_skus=updated_sku_outs,
            telegram_result=telegram_result,
            audit_logs=[AuditLogOut.model_validate(a) for a in created_audits],
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Approval %s gagal dieksekusi", approval_id)
        db.rollback()
        # Restore state lock to PENDING_APPROVAL if execution aborted unexpectedly
        db.query(PendingApproval).filter(
            PendingApproval.id == approval_id,
            PendingApproval.user_id == current_user.id,
            PendingApproval.status == "EXECUTING",
        ).update({"status": "PENDING_APPROVAL"}, synchronize_session=False)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Gagal mengeksekusi approval. Coba lagi.",
        ) from exc


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalActionResponse)
def reject_approval(
    approval_id: int,
    payload: ApprovalRejectRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApprovalActionResponse:
    """Atomically reject a pending approval and record an audit trail entry."""
    rejected_rows = (
        db.query(PendingApproval)
        .filter(
            PendingApproval.id == approval_id,
            PendingApproval.user_id == current_user.id,
            PendingApproval.status == "PENDING_APPROVAL",
        )
        .update({"status": "REJECTED"}, synchronize_session=False)
    )
    db.commit()

    if rejected_rows == 0:
        existing = (
            db.query(PendingApproval)
            .filter(
                PendingApproval.id == approval_id,
                PendingApproval.user_id == current_user.id,
            )
            .first()
        )
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Usulan persetujuan tidak ditemukan.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Aksi sudah diproses atau sedang dieksekusi (status: {existing.status}).",
        )

    approval = (
        db.query(PendingApproval)
        .filter(PendingApproval.id == approval_id, PendingApproval.user_id == current_user.id)
        .first()
    )
    assert approval is not None

    req = payload or ApprovalRejectRequest()
    approver = (req.approver_name or f"{current_user.name} ({current_user.store_name})").strip()[:120]
    audit_reject = AuditLog(
        user_id=current_user.id,
        tool_name="approval_gate_reject",
        trigger_source=f"Approval #{approval.id} Ditolak",
        approver_name=approver,
        financial_impact_idr=0.0,
        status="REJECTED",
        webhook_response=json.dumps(
            {"reason": req.reason or "Ditolak oleh pemilik toko"}, ensure_ascii=False
        ),
    )
    db.add(audit_reject)
    db.commit()
    db.refresh(approval)
    db.refresh(audit_reject)

    return ApprovalActionResponse(
        approval=serialize_pending_approval(approval),
        updated_skus=[],
        telegram_result=None,
        audit_logs=[AuditLogOut.model_validate(audit_reject)],
    )


@router.get("/audit-logs", response_model=AuditLogListResponse)
def list_audit_logs(
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuditLogListResponse:
    """Return execution audit logs and reliability metrics for the active user."""
    query = db.query(AuditLog).filter(AuditLog.user_id == current_user.id)
    if status_filter:
        query = query.filter(AuditLog.status == status_filter.strip().upper())

    logs = query.order_by(AuditLog.id.desc()).all()
    executed = [l for l in logs if l.status == "EXECUTED"]
    rejected = [l for l in logs if l.status == "REJECTED"]
    total_impact = round(sum(float(l.financial_impact_idr) for l in executed), 2)

    return AuditLogListResponse(
        logs=[AuditLogOut.model_validate(l) for l in logs],
        total=len(logs),
        executed_count=len(executed),
        rejected_count=len(rejected),
        total_financial_impact_idr=total_impact,
    )


@router.get("/audit-logs/export.csv")
def export_audit_logs_csv(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Export all audit logs for the active user as a downloadable CSV file."""
    logs = (
        db.query(AuditLog)
        .filter(AuditLog.user_id == current_user.id)
        .order_by(AuditLog.id.desc())
        .all()
    )

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "id",
            "created_at",
            "tool_name",
            "trigger_source",
            "approver_name",
            "financial_impact_idr",
            "status",
            "webhook_response",
        ]
    )
    for row in logs:
        writer.writerow(
            [
                row.id,
                row.created_at.isoformat() if row.created_at else "",
                row.tool_name,
                row.trigger_source,
                row.approver_name,
                row.financial_impact_idr,
                row.status,
                row.webhook_response or "",
            ]
        )

    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="babari_audit_logs.csv"'
        },
    )
