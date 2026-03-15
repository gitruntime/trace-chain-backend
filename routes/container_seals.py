from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional
from db import get_db
from models import ContainerSeal, Container, ContainerBoxMap, MeterBox
from schemas import (
    ContainerSealCreate, ContainerSealResponse,
    ContainerSealVerifyRequest, ContainerSealVerifyResponse,
    ContainerSealBreakRequest,
)
from auth import get_current_user, require_any_role, require_can_seal
from crypto_qr import generate_seal_number, generate_container_seal_hash, verify_container_seal

router = APIRouter(prefix="/container-seals", tags=["Container Seals"])


def _get_box_signatures(container_id: str, db: Session) -> List[str]:
    """Get sorted list of box QR signatures for a container."""
    assignments = (
        db.query(ContainerBoxMap)
        .filter(ContainerBoxMap.container_id == container_id, ContainerBoxMap.unloaded_at.is_(None))
        .all()
    )
    sigs = []
    for a in assignments:
        box = db.query(MeterBox).filter(MeterBox.id == a.meter_box_id).first()
        if box and box.qr_signature:
            sigs.append(box.qr_signature)
    return sigs



@router.get("", response_model=List[ContainerSealResponse])
async def list_seals(
    container_id: Optional[str] = None,
    status_filter: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user=Depends(require_any_role),
):
    q = db.query(ContainerSeal)
    if container_id:
        q = q.filter(ContainerSeal.container_id == container_id)
    if status_filter:
        q = q.filter(ContainerSeal.status == status_filter)
    return q.order_by(ContainerSeal.created_at.desc()).offset(skip).limit(limit).all()



@router.post("", response_model=ContainerSealResponse, status_code=201)
async def seal_container(
    data: ContainerSealCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_can_seal),
):
    """
    Create a tamper-evident seal on a container.
    The seal hash is an HMAC of all box QR signatures inside the container.
    """
    container = db.query(Container).filter(
        (Container.id == data.container_id) | (Container.container_code == data.container_id)
    ).first()
    if not container:
        raise HTTPException(404, "Container not found")

    # Check for existing active seal
    active_seal = (
        db.query(ContainerSeal)
        .filter(ContainerSeal.container_id == container.id, ContainerSeal.status == "SEALED")
        .first()
    )
    if active_seal:
        raise HTTPException(400, f"Container already has active seal: {active_seal.seal_number}")

    # Get box signatures
    box_sigs = _get_box_signatures(container.id, db)
    if not box_sigs:
        raise HTTPException(400, "Container has no boxes loaded — cannot seal")

    seal_number = generate_seal_number()
    seal_hash = generate_container_seal_hash(container.id, box_sigs)

    seal = ContainerSeal(
        container_id=container.id,
        seal_number=seal_number,
        seal_hash=seal_hash,
        sealed_by_user_id=current_user.id,
        status="SEALED",
    )
    db.add(seal)

    # Update container status
    container.status = "sealed"

    db.commit()
    db.refresh(seal)
    return seal



@router.post("/verify", response_model=ContainerSealVerifyResponse)
async def verify_seal(
    data: ContainerSealVerifyRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_any_role),
):
    """Verify a container seal by recalculating the HMAC from current box contents."""
    container = db.query(Container).filter(
        (Container.id == data.container_id) | (Container.container_code == data.container_id)
    ).first()
    if not container:
        raise HTTPException(404, "Container not found")

    seal = db.query(ContainerSeal).filter(
        ContainerSeal.seal_number == data.seal_number,
        ContainerSeal.container_id == container.id,
    ).first()
    if not seal:
        raise HTTPException(404, "Seal not found")

    if seal.status == "BROKEN":
        return {"valid": False, "seal": seal, "message": "Seal has been broken"}
    if seal.status == "TAMPERED":
        return {"valid": False, "seal": seal, "message": "Seal marked as TAMPERED"}

    box_sigs = _get_box_signatures(container.id, db)
    valid, message = verify_container_seal(container.id, box_sigs, seal.seal_hash)

    if valid:
        seal.verified_count += 1
        seal.status = "VERIFIED"
    else:
        seal.status = "TAMPERED"
        # Create alert
        from models import Alert
        alert = Alert(
            alert_type="SEAL_TAMPER",
            severity="critical",
            container_id=container.id,
            message=f"Container {container.container_code} seal {seal.seal_number} TAMPERED! Contents changed.",
        )
        db.add(alert)

    db.commit()
    db.refresh(seal)
    return {"valid": valid, "seal": seal, "message": message}



@router.post("/break", response_model=ContainerSealResponse)
async def break_seal(
    data: ContainerSealBreakRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_any_role),
):
    """Record breaking a container seal (at destination)."""
    from auth import get_user_permissions
    perms = get_user_permissions(current_user)
    if not perms.get("can_break_seal", False):
        raise HTTPException(403, "You don't have permission to break seals")

    seal = db.query(ContainerSeal).filter(
        (ContainerSeal.id == data.seal_id) | (ContainerSeal.seal_number == data.seal_id)
    ).first()
    if not seal:
        raise HTTPException(404, "Seal not found")
    if seal.status == "BROKEN":
        raise HTTPException(400, "Seal already broken")

    seal.status = "BROKEN"
    seal.broken_by_user_id = current_user.id
    seal.broken_at = datetime.utcnow()
    seal.break_reason = data.reason

    # Update container
    container = db.query(Container).filter(Container.id == seal.container_id).first()
    if container:
        container.status = "unsealed"

    db.commit()
    db.refresh(seal)
    return seal



@router.get("/{seal_id}", response_model=ContainerSealResponse)
async def get_seal(
    seal_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(require_any_role),
):
    seal = db.query(ContainerSeal).filter(
        (ContainerSeal.id == seal_id) | (ContainerSeal.seal_number == seal_id)
    ).first()
    if not seal:
        raise HTTPException(404, "Seal not found")
    return seal
