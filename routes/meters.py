from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, joinedload
from db import get_db
from models import Meter, MeterBox, MeterEvent, ContainerMeterMap, TruckContainerMap, User, Location
from schemas import (
    MeterCreate, MeterUpdate, MeterResponse, MeterDetailResponse,
    MeterBulkImportResponse, QRExportRequest
)
from auth import get_current_user, require_admin_or_operator, require_any_role
from crypto_qr import generate_meter_qr, create_qr_data_url, generate_box_qr
from utils import (
    parse_csv_meters, export_meters_csv, generate_qr_images_zip,
    derive_meter_status
)
import io

router = APIRouter()


@router.get("/", response_model=List[MeterResponse])
def list_meters(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    status: Optional[str] = None,
    search: Optional[str] = None,
    origin_location_id: Optional[str] = None,
    container_id: Optional[str] = None,
    truck_id: Optional[str] = None,
    batch_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    query = db.query(Meter)
    
    if status:
        query = query.filter(Meter.status == status)
    
    if search:
        query = query.filter(Meter.meter_id.ilike(f"%{search}%"))
    
    if origin_location_id:
        query = query.filter(Meter.origin_location_id == origin_location_id)
    
    if batch_id:
        query = query.filter(Meter.batch_id == batch_id)
    
    if container_id:
        # Find meters in a specific container
        meter_ids = db.query(ContainerMeterMap.meter_id).filter(
            ContainerMeterMap.container_id == container_id,
            ContainerMeterMap.unassigned_at.is_(None)
        ).all()
        query = query.filter(Meter.id.in_([m[0] for m in meter_ids]))
    
    if truck_id:
        # Find meters in containers on a specific truck
        container_ids = db.query(TruckContainerMap.container_id).filter(
            TruckContainerMap.truck_id == truck_id,
            TruckContainerMap.unassigned_at.is_(None)
        ).all()
        meter_ids = db.query(ContainerMeterMap.meter_id).filter(
            ContainerMeterMap.container_id.in_([c[0] for c in container_ids]),
            ContainerMeterMap.unassigned_at.is_(None)
        ).all()
        query = query.filter(Meter.id.in_([m[0] for m in meter_ids]))
    
    return query.order_by(Meter.created_at.desc()).offset(skip).limit(limit).all()


@router.get("/{meter_id}", response_model=MeterDetailResponse)
def get_meter(
    meter_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Get meter details including current container and truck."""
    meter = db.query(Meter).options(
        joinedload(Meter.origin_location)
    ).filter(Meter.id == meter_id).first()
    if not meter:
        # Try by meter_id string
        meter = db.query(Meter).options(
            joinedload(Meter.origin_location)
        ).filter(Meter.meter_id == meter_id).first()
    
    if not meter:
        raise HTTPException(status_code=404, detail="Meter not found")
    
    # Get current container
    container_assignment = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.meter_id == meter.id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .first()
    )
    
    current_container = None
    current_truck = None
    
    if container_assignment:
        current_container = container_assignment.container
        
        # Get current truck for this container
        truck_assignment = (
            db.query(TruckContainerMap)
            .filter(TruckContainerMap.container_id == container_assignment.container_id)
            .filter(TruckContainerMap.unassigned_at.is_(None))
            .first()
        )
        if truck_assignment:
            current_truck = truck_assignment.truck
    
    # Count events
    events_count = db.query(MeterEvent).filter(MeterEvent.meter_id == meter.id).count()
    
    # Get derived status from latest event
    latest_event = (
        db.query(MeterEvent)
        .filter(MeterEvent.meter_id == meter.id)
        .order_by(MeterEvent.created_at.desc())
        .first()
    )
    derived_status = derive_meter_status(latest_event.event_type if latest_event else None)
    
    return MeterDetailResponse(
        id=meter.id,
        meter_id=meter.meter_id,
        qr_payload=meter.qr_payload,
        qr_signature=meter.qr_signature,
        status=meter.status,
        batch_id=meter.batch_id,
        origin_location_id=meter.origin_location_id,
        origin_location=meter.origin_location,
        created_at=meter.created_at,
        current_container=current_container,
        current_truck=current_truck,
        derived_status=derived_status,
        events_count=events_count
    )


@router.post("/", response_model=MeterResponse)
def create_meter(
    payload: MeterCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    # Check if meter_id exists
    existing = db.query(Meter).filter(Meter.meter_id == payload.meter_id).first()
    if existing:
        raise HTTPException(status_code=400, detail="Meter ID already exists")
    
    # Validate origin location if provided
    if payload.origin_location_id:
        location = db.query(Location).filter(Location.id == payload.origin_location_id).first()
        if not location:
            raise HTTPException(status_code=400, detail="Origin location not found")
    
    # Generate cryptographic QR
    qr_payload, qr_signature = generate_meter_qr(payload.meter_id, payload.batch_id)
    
    meter = Meter(
        meter_id=payload.meter_id,
        batch_id=payload.batch_id,
        status=payload.status or "created",
        origin_location_id=payload.origin_location_id,
        qr_payload=qr_payload,
        qr_signature=qr_signature
    )
    db.add(meter)
    db.flush()  # Get meter.id before committing
    
    # Auto-create MeterBox with QR
    box_code = f"BOX-{payload.meter_id}"
    box_payload, box_signature = generate_box_qr(box_code, payload.meter_id, payload.batch_id)
    box = MeterBox(
        box_code=box_code,
        meter_id=meter.id,
        qr_payload=box_payload,
        qr_signature=box_signature,
        packed_by_user_id=current_user.id,
        status="packed",
        batch_id=payload.batch_id,
        location_id=payload.origin_location_id,
    )
    db.add(box)
    
    db.commit()
    db.refresh(meter)
    
    return meter


@router.put("/{meter_id}", response_model=MeterResponse)
def update_meter(
    meter_id: str,
    payload: MeterUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    meter = db.query(Meter).filter(Meter.id == meter_id).first()
    if not meter:
        raise HTTPException(status_code=404, detail="Meter not found")
    
    if payload.meter_id is not None:
        # Check uniqueness
        existing = db.query(Meter).filter(Meter.meter_id == payload.meter_id, Meter.id != meter_id).first()
        if existing:
            raise HTTPException(status_code=400, detail="Meter ID already exists")
        meter.meter_id = payload.meter_id
        # Regenerate QR
        qr_payload, qr_signature = generate_meter_qr(payload.meter_id, meter.batch_id)
        meter.qr_payload = qr_payload
        meter.qr_signature = qr_signature
    
    if payload.status is not None:
        meter.status = payload.status
    
    if payload.batch_id is not None:
        meter.batch_id = payload.batch_id
    
    db.commit()
    db.refresh(meter)
    
    return meter


@router.delete("/{meter_id}")
def delete_meter(
    meter_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    meter = db.query(Meter).filter(Meter.id == meter_id).first()
    if not meter:
        raise HTTPException(status_code=404, detail="Meter not found")
    
    db.delete(meter)
    db.commit()
    
    return {"message": "Meter deleted"}


@router.get("/{meter_id}/qr")
def get_meter_qr(
    meter_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Get QR code data for a meter."""
    meter = db.query(Meter).filter(Meter.id == meter_id).first()
    if not meter:
        meter = db.query(Meter).filter(Meter.meter_id == meter_id).first()
    
    if not meter:
        raise HTTPException(status_code=404, detail="Meter not found")
    
    if not meter.qr_payload or not meter.qr_signature:
        raise HTTPException(status_code=400, detail="Meter has no QR data")
    
    qr_data_url = create_qr_data_url(meter.meter_id, meter.qr_payload, meter.qr_signature)
    
    return {
        "meter_id": meter.meter_id,
        "qr_payload": meter.qr_payload,
        "qr_signature": meter.qr_signature,
        "qr_data_url": qr_data_url
    }


# ==================== BULK OPERATIONS ====================

@router.post("/bulk-import", response_model=MeterBulkImportResponse)
async def bulk_import_meters(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """
    Bulk import meters from CSV file.
    Expected columns: meter_id, batch_id, origin_location, status
    """
    # Read file content
    content = await file.read()
    csv_content = content.decode('utf-8')
    
    # Parse CSV
    meters_data, parse_errors = parse_csv_meters(csv_content)
    
    imported = 0
    failed = 0
    errors = parse_errors.copy()
    
    for meter_data in meters_data:
        try:
            # Check if meter exists
            existing = db.query(Meter).filter(Meter.meter_id == meter_data['meter_id']).first()
            if existing:
                errors.append(f"Meter {meter_data['meter_id']} already exists")
                failed += 1
                continue
            
            # Find origin location by name if provided
            origin_location_id = None
            if meter_data.get('origin_location'):
                location = db.query(Location).filter(
                    Location.name == meter_data['origin_location']
                ).first()
                if location:
                    origin_location_id = location.id
            
            # Generate QR
            qr_payload, qr_signature = generate_meter_qr(
                meter_data['meter_id'], 
                meter_data.get('batch_id')
            )
            
            # Create meter
            meter = Meter(
                meter_id=meter_data['meter_id'],
                batch_id=meter_data.get('batch_id'),
                status=meter_data.get('status', 'created'),
                origin_location_id=origin_location_id,
                qr_payload=qr_payload,
                qr_signature=qr_signature
            )
            db.add(meter)
            imported += 1
            
        except Exception as e:
            errors.append(f"Error importing {meter_data.get('meter_id', 'unknown')}: {str(e)}")
            failed += 1
    
    db.commit()
    
    return MeterBulkImportResponse(
        imported=imported,
        failed=failed,
        errors=errors[:50]  # Limit errors to prevent huge responses
    )


@router.get("/export/csv")
def export_meters_to_csv(
    status: Optional[str] = None,
    origin_location_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Export meters to CSV file with full QR data."""
    import csv
    query = db.query(Meter).options(joinedload(Meter.origin_location))

    if status:
        query = query.filter(Meter.status == status)
    if origin_location_id:
        query = query.filter(Meter.origin_location_id == origin_location_id)

    meters = query.all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "meter_id", "batch_id", "status", "origin_location",
        "qr_payload", "qr_signature", "qr_data_url", "created_at"
    ])
    for m in meters:
        qr_url = ""
        if m.qr_payload and m.qr_signature:
            qr_url = create_qr_data_url(m.meter_id, m.qr_payload, m.qr_signature)
        writer.writerow([
            m.meter_id,
            m.batch_id or "",
            m.status,
            m.origin_location.name if m.origin_location else "",
            m.qr_payload or "",
            m.qr_signature or "",
            qr_url,
            m.created_at.isoformat() if m.created_at else "",
        ])

    return StreamingResponse(
        io.StringIO(output.getvalue()),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=meters_export.csv"}
    )


@router.post("/export-qrs")
def export_meter_qr_codes(
    payload: QRExportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Export QR codes for selected meters as ZIP file."""
    # Get meters
    meters = db.query(Meter).filter(Meter.id.in_(payload.meter_ids)).all()
    
    if not meters:
        raise HTTPException(status_code=404, detail="No meters found")
    
    # Build QR data
    qr_data_list = []
    for meter in meters:
        if meter.qr_payload and meter.qr_signature:
            qr_data_url = create_qr_data_url(meter.meter_id, meter.qr_payload, meter.qr_signature)
            qr_data_list.append({
                'meter_id': meter.meter_id,
                'qr_data_url': qr_data_url
            })
    
    if not qr_data_list:
        raise HTTPException(status_code=400, detail="No QR data available for selected meters")
    
    try:
        zip_content = generate_qr_images_zip(qr_data_list)
        
        return StreamingResponse(
            io.BytesIO(zip_content),
            media_type="application/zip",
            headers={"Content-Disposition": "attachment; filename=meter_qr_codes.zip"}
        )
    except ValueError as e:
        raise HTTPException(status_code=500, detail=str(e))
