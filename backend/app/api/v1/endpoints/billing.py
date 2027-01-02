"""Billing subscriptions and Marketplace plugin revenue-share endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user
from backend.app.models.entities import BillingSubscriptionRecord, PluginRecord, User

router = APIRouter(prefix="/billing", tags=["Billing & Marketplace Revenue"])
_audit = AuditService()

_PLAN_QUOTAS_USD: dict[str, float] = {
    "free": 0.0,
    "pro": 49.0,
    "enterprise": 299.0,
}


class SubscriptionUpdateRequest(BaseModel):
    plan_tier: str = Field(pattern="^(free|pro|enterprise)$")
    organization_id: str | None = None
    stripe_customer_id: str | None = Field(default=None, max_length=120)


class PayoutSplitRequest(BaseModel):
    author_share_pct: float = Field(ge=50.0, le=95.0)


@router.get("/subscription", response_model=dict)
def get_subscription(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = (
        db.query(BillingSubscriptionRecord)
        .filter(BillingSubscriptionRecord.user_id == current_user.id)
        .first()
    )
    if not row:
        return {
            "plan_tier": "free",
            "status": "active",
            "monthly_quota_usd": 0.0,
            "marketplace_rev_share_pct": 70.0,
            "stripe_configured": False,
        }
    return {
        "id": row.id,
        "plan_tier": row.plan_tier,
        "status": row.status,
        "monthly_quota_usd": row.monthly_quota_usd,
        "marketplace_rev_share_pct": row.marketplace_rev_share_pct,
        "stripe_customer_id": row.stripe_customer_id,
        "stripe_configured": bool(row.stripe_customer_id),
    }


@router.put("/subscription", response_model=dict)
def update_subscription(
    payload: SubscriptionUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = (
        db.query(BillingSubscriptionRecord)
        .filter(BillingSubscriptionRecord.user_id == current_user.id)
        .first()
    )
    if not row:
        row = BillingSubscriptionRecord(
            user_id=current_user.id,
            organization_id=payload.organization_id,
            plan_tier=payload.plan_tier,
            monthly_quota_usd=_PLAN_QUOTAS_USD[payload.plan_tier],
            stripe_customer_id=payload.stripe_customer_id,
        )
        db.add(row)
    else:
        row.plan_tier = payload.plan_tier
        row.monthly_quota_usd = _PLAN_QUOTAS_USD[payload.plan_tier]
        if payload.organization_id is not None:
            row.organization_id = payload.organization_id
        if payload.stripe_customer_id is not None:
            row.stripe_customer_id = payload.stripe_customer_id
    db.commit()
    db.refresh(row)
    _audit.record(
        db,
        action="billing.subscription.updated",
        resource_type="billing_subscription",
        resource_id=row.id,
        actor_id=current_user.id,
        details={"plan_tier": row.plan_tier},
    )
    return {
        "id": row.id,
        "plan_tier": row.plan_tier,
        "status": row.status,
        "monthly_quota_usd": row.monthly_quota_usd,
        "marketplace_rev_share_pct": row.marketplace_rev_share_pct,
    }


@router.get("/marketplace/revenue", response_model=dict)
def get_marketplace_revenue(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    sub = (
        db.query(BillingSubscriptionRecord)
        .filter(BillingSubscriptionRecord.user_id == current_user.id)
        .first()
    )
    author_pct = sub.marketplace_rev_share_pct if sub else 70.0
    approved_plugins = db.query(PluginRecord).filter(PluginRecord.status == "approved").all()
    return {
        "author_share_pct": author_pct,
        "platform_share_pct": round(100.0 - author_pct, 2),
        "approved_plugins_count": len(approved_plugins),
        "plugins": [{"id": p.id, "name": p.name, "version": p.version} for p in approved_plugins],
    }


@router.post("/marketplace/payout-split", response_model=dict)
def update_marketplace_payout_split(
    payload: PayoutSplitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    row = (
        db.query(BillingSubscriptionRecord)
        .filter(BillingSubscriptionRecord.user_id == current_user.id)
        .first()
    )
    if not row:
        row = BillingSubscriptionRecord(
            user_id=current_user.id,
            plan_tier="free",
            marketplace_rev_share_pct=payload.author_share_pct,
        )
        db.add(row)
    else:
        row.marketplace_rev_share_pct = payload.author_share_pct
    db.commit()
    db.refresh(row)
    return {
        "author_share_pct": row.marketplace_rev_share_pct,
        "platform_share_pct": round(100.0 - row.marketplace_rev_share_pct, 2),
    }
