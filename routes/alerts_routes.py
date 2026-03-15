from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from db import get_db
from models import Alert, User
from schemas import AlertResponse, AlertResolveRequest
from auth import get_current_user, require_admin_or_operator, require_any_role
from alerts import run_alert_checks

router = APIRouter()


@router.get("/", response_model=List[AlertResponse])
def list_alerts(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    resolved: Optional[str] = None,
    severity: Optional[str] = None,
    alert_type: Optional[str] = None,
    meter_id: Optional[str] = None,
    container_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    query = db.query(Alert)
    
    if resolved is not None:
        query = query.filter(Alert.resolved == resolved)
    
    if severity:
        query = query.filter(Alert.severity == severity)
    
    if alert_type:
        query = query.filter(Alert.alert_type == alert_type)
    
    if meter_id:
        query = query.filter(Alert.meter_id == meter_id)
    
    if container_id:
        query = query.filter(Alert.container_id == container_id)
    
    return query.order_by(Alert.created_at.desc()).offset(skip).limit(limit).all()


@router.get("/open", response_model=List[AlertResponse])
def list_open_alerts(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    return (
        db.query(Alert)
        .filter(Alert.resolved == "false")
        .order_by(Alert.created_at.desc())
        .all()
    )


@router.get("/{alert_id}", response_model=AlertResponse)
def get_alert(
    alert_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    return alert


@router.post("/{alert_id}/resolve", response_model=AlertResponse)
def resolve_alert(
    alert_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    
    alert.resolved = "true"
    alert.resolved_at = datetime.utcnow()
    db.commit()
    db.refresh(alert)
    
    return alert


@router.post("/check")
def run_checks(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """Run all alert checks and return new alerts."""
    new_alerts = run_alert_checks(db)
    return {
        "message": f"Alert check completed. {len(new_alerts)} new alerts generated.",
        "new_alerts": len(new_alerts)
    }


@router.delete("/{alert_id}")
def delete_alert(
    alert_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    
    db.delete(alert)
    db.commit()
    
    return {"message": "Alert deleted"}
