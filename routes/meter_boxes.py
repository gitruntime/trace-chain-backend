from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List, Optional
from db import get_db
from models import MeterBox, Meter, ContainerBoxMap, Container
from schemas import (
    MeterBoxCreate, MeterBoxUpdate, MeterBoxResponse,
    MeterBoxDetailResponse, MeterBoxBulkPackRequest, MeterBoxBulkPackResponse,
    MeterResponse, ContainerResponse, UserResponse, LocationResponse,
)
from auth import get_current_user, require_any_role, require_can_pack, get_user_location_ids
from crypto_qr import generate_box_qr, create_box_qr_data_url

router = APIRouter(prefix="/meter-boxes", tags=["Meter Boxes"])


def _box_detail(box: MeterBox) -> dict:
    """Build a detail dict for a meter box."""
    data = {
        "id": box.id,
        "box_code": box.box_code,
        "qr_payload": box.qr_payload,
        "qr_signature": box.qr_signature,
        "meter_id": box.meter_id,
        "packed_by_user_id": box.packed_by_user_id,
        "packed_at": box.packed_at,
        "status": box.status,
        "batch_id": box.batch_id,
        "location_id": box.location_id,
        "created_at": box.created_at,
    }
    if box.meter:
        data["meter"] = box.meter
    if box.packed_by:
        data["packed_by"] = box.packed_by
    if box.location:
        data["location"] = box.location
    # Find current container
    active = [a for a in (box.container_assignments or []) if a.unloaded_at is None]
    if active:
        data["current_container"] = active[0].container
    return data



@router.get("", response_model=List[MeterBoxResponse])
async def list_meter_boxes(
    status_filter: Optional[str] = None,
    batch_id: Optional[str] = None,
    location_id: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user=Depends(require_any_role),
):
    q = db.query(MeterBox)
    if status_filter:
        q = q.filter(MeterBox.status == status_filter)
    if batch_id:
        q = q.filter(MeterBox.batch_id == batch_id)

    # Location-based RBAC filtering
    loc_ids = get_user_location_ids(current_user, db)
    if loc_ids is not None:
        if location_id and location_id in loc_ids:
            q = q.filter(MeterBox.location_id == location_id)
        elif location_id:
            raise HTTPException(403, "No access to this location")
        else:
            q = q.filter(MeterBox.location_id.in_(loc_ids))
    elif location_id:
        q = q.filter(MeterBox.location_id == location_id)

    return q.order_by(MeterBox.created_at.desc()).offset(skip).limit(limit).all()



@router.get("/{box_id}", response_model=MeterBoxDetailResponse)
async def get_meter_box(
    box_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(require_any_role),
):
    box = db.query(MeterBox).filter(
        (MeterBox.id == box_id) | (MeterBox.box_code == box_id)
    ).first()
    if not box:
        raise HTTPException(404, "Meter box not found")
    return _box_detail(box)



@router.post("", response_model=MeterBoxResponse, status_code=201)
async def pack_meter_into_box(
    data: MeterBoxCreate,
    db: Session = Depends(get_db),
    current_user=Depends(require_can_pack),
):
    """Pack a single meter into a new box."""
    # Check meter exists
    meter = db.query(Meter).filter(
        (Meter.id == data.meter_id) | (Meter.meter_id == data.meter_id)
    ).first()
    if not meter:
        raise HTTPException(404, "Meter not found")

    # Check not already boxed
    existing = db.query(MeterBox).filter(MeterBox.meter_id == meter.id).first()
    if existing:
        raise HTTPException(400, f"Meter already packed in box {existing.box_code}")

    # Check box code unique
    if db.query(MeterBox).filter(MeterBox.box_code == data.box_code).first():
        raise HTTPException(400, f"Box code {data.box_code} already exists")

    # Generate QR
    payload, signature = generate_box_qr(data.box_code, meter.meter_id, data.batch_id)

    box = MeterBox(
        box_code=data.box_code,
        meter_id=meter.id,
        qr_payload=payload,
        qr_signature=signature,
        packed_by_user_id=current_user.id,
        status="packed",
        batch_id=data.batch_id,
        location_id=data.location_id,
    )
    db.add(box)

    # Update meter status
    meter.status = "packed"

    db.commit()
    db.refresh(box)
    return box



@router.post("/bulk-pack", response_model=MeterBoxBulkPackResponse)
async def bulk_pack_meters(
    data: MeterBoxBulkPackRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_can_pack),
):
    """Bulk pack multiple meters into boxes."""
    packed = 0
    failed = 0
    boxes = []
    errors = []

    for mid in data.meter_ids:
        meter = db.query(Meter).filter(
            (Meter.id == mid) | (Meter.meter_id == mid)
        ).first()
        if not meter:
            errors.append(f"Meter {mid} not found")
            failed += 1
            continue

        existing = db.query(MeterBox).filter(MeterBox.meter_id == meter.id).first()
        if existing:
            errors.append(f"Meter {meter.meter_id} already in box {existing.box_code}")
            failed += 1
            continue

        # Auto-generate box code
        box_code = f"BOX-{meter.meter_id}"
        if db.query(MeterBox).filter(MeterBox.box_code == box_code).first():
            box_code = f"BOX-{meter.meter_id}-{meter.id[:8]}"

        payload, signature = generate_box_qr(box_code, meter.meter_id, data.batch_id)

        box = MeterBox(
            box_code=box_code,
            meter_id=meter.id,
            qr_payload=payload,
            qr_signature=signature,
            packed_by_user_id=current_user.id,
            status="packed",
            batch_id=data.batch_id,
            location_id=data.location_id,
        )
        db.add(box)
        meter.status = "packed"
        packed += 1
        boxes.append(box)

    db.commit()
    for b in boxes:
        db.refresh(b)

    return {"packed": packed, "failed": failed, "boxes": boxes, "errors": errors}



@router.put("/{box_id}", response_model=MeterBoxResponse)
async def update_meter_box(
    box_id: str,
    data: MeterBoxUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(require_any_role),
):
    box = db.query(MeterBox).filter(
        (MeterBox.id == box_id) | (MeterBox.box_code == box_id)
    ).first()
    if not box:
        raise HTTPException(404, "Meter box not found")

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(box, field, value)
    db.commit()
    db.refresh(box)
    return box



@router.delete("/{box_id}", status_code=204)
async def delete_meter_box(
    box_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(require_can_pack),
):
    box = db.query(MeterBox).filter(
        (MeterBox.id == box_id) | (MeterBox.box_code == box_id)
    ).first()
    if not box:
        raise HTTPException(404, "Meter box not found")

    # Unpack: reset meter status
    meter = db.query(Meter).filter(Meter.id == box.meter_id).first()
    if meter:
        meter.status = "manufactured"

    db.delete(box)
    db.commit()



@router.get("/{box_id}/qr")
async def get_box_qr(
    box_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(require_any_role),
):
    """Get QR code data for a meter box."""
    box = db.query(MeterBox).filter(
        (MeterBox.id == box_id) | (MeterBox.box_code == box_id)
    ).first()
    if not box:
        raise HTTPException(404, "Meter box not found")
    if not box.qr_payload or not box.qr_signature:
        raise HTTPException(400, "Box has no QR data")

    qr_data_url = create_box_qr_data_url(box.box_code, box.qr_payload, box.qr_signature)
    return {
        "box_code": box.box_code,
        "meter_id": box.meter.meter_id if box.meter else None,
        "qr_payload": box.qr_payload,
        "qr_signature": box.qr_signature,
        "qr_data_url": qr_data_url,
    }



@router.get("/export/csv")
async def export_boxes_csv(
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user=Depends(require_any_role),
):
    """Export meter boxes as CSV with full QR data."""
    import io, csv
    from fastapi.responses import StreamingResponse

    q = db.query(MeterBox)
    if status_filter:
        q = q.filter(MeterBox.status == status_filter)
    boxes = q.order_by(MeterBox.created_at.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "box_code", "meter_id", "status", "batch_id",
        "qr_payload", "qr_signature", "qr_data_url", "packed_at"
    ])
    for b in boxes:
        qr_url = ""
        if b.qr_payload and b.qr_signature:
            qr_url = create_box_qr_data_url(b.box_code, b.qr_payload, b.qr_signature)
        writer.writerow([
            b.box_code,
            b.meter.meter_id if b.meter else "",
            b.status,
            b.batch_id or "",
            b.qr_payload or "",
            b.qr_signature or "",
            qr_url,
            b.packed_at.isoformat() if b.packed_at else "",
        ])

    return StreamingResponse(
        io.StringIO(output.getvalue()),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=meter_boxes_export.csv"},
    )



@router.post("/{box_id}/verify")
async def verify_box(
    box_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(require_any_role),
):
    from crypto_qr import verify_box_qr

    box = db.query(MeterBox).filter(
        (MeterBox.id == box_id) | (MeterBox.box_code == box_id)
    ).first()
    if not box:
        raise HTTPException(404, "Meter box not found")
    if not box.qr_payload or not box.qr_signature:
        raise HTTPException(400, "Box has no QR data")

    valid, payload, error = verify_box_qr(box.qr_payload, box.qr_signature)
    return {
        "valid": valid,
        "box_code": box.box_code,
        "meter_id": box.meter.meter_id if box.meter else None,
        "error": error,
    }
