from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, joinedload
from db import get_db
from models import Container, ContainerMeterMap, TruckContainerMap, User, Trip, TripContainerMap
from schemas import (
    ContainerCreate, ContainerUpdate, ContainerResponse, ContainerDetailResponse,
    MeterResponse, TruckResponse, TripResponse
)
from auth import get_current_user, require_admin_or_operator, require_any_role
from utils import generate_container_qr, export_containers_csv, generate_qr_image_base64
import io

router = APIRouter()


@router.get("/", response_model=List[ContainerResponse])
def list_containers(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    status: Optional[str] = None,
    search: Optional[str] = None,
    truck_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    query = db.query(Container)
    
    if status:
        query = query.filter(Container.status == status)
    
    if search:
        query = query.filter(Container.container_code.ilike(f"%{search}%"))
    
    if truck_id:
        container_ids = db.query(TruckContainerMap.container_id).filter(
            TruckContainerMap.truck_id == truck_id,
            TruckContainerMap.unassigned_at.is_(None)
        ).all()
        query = query.filter(Container.id.in_([c[0] for c in container_ids]))
    
    return query.order_by(Container.created_at.desc()).offset(skip).limit(limit).all()


@router.get("/{container_id}", response_model=ContainerDetailResponse)
def get_container(
    container_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Get container details including meters inside."""
    container = db.query(Container).filter(Container.id == container_id).first()
    if not container:
        container = db.query(Container).filter(Container.container_code == container_id).first()
    
    if not container:
        raise HTTPException(status_code=404, detail="Container not found")
    
    # Get meters in container
    assignments = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.container_id == container.id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .all()
    )
    meters = [MeterResponse.model_validate(a.meter) for a in assignments]
    
    # Get current truck
    truck_assignment = (
        db.query(TruckContainerMap)
        .filter(TruckContainerMap.container_id == container.id)
        .filter(TruckContainerMap.unassigned_at.is_(None))
        .first()
    )
    current_truck = TruckResponse.model_validate(truck_assignment.truck) if truck_assignment else None
    
    # Get active trip
    active_trip_assignment = (
        db.query(TripContainerMap)
        .join(Trip)
        .filter(TripContainerMap.container_id == container.id)
        .filter(Trip.status.in_(["PLANNED", "STARTED"]))
        .first()
    )
    active_trip = TripResponse.model_validate(active_trip_assignment.trip) if active_trip_assignment else None
    
    # Get trip history
    trip_assignments = (
        db.query(TripContainerMap)
        .join(Trip)
        .filter(TripContainerMap.container_id == container.id)
        .filter(Trip.status.in_(["COMPLETED", "CANCELLED"]))
        .order_by(Trip.ended_at.desc())
        .limit(10)
        .all()
    )
    trip_history = [TripResponse.model_validate(ta.trip) for ta in trip_assignments]
    
    return ContainerDetailResponse(
        id=container.id,
        container_code=container.container_code,
        qr_code=container.qr_code,
        capacity=container.capacity,
        status=container.status,
        created_at=container.created_at,
        meters=meters,
        current_truck=current_truck,
        active_trip=active_trip,
        trip_history=trip_history
    )


@router.post("/", response_model=ContainerResponse)
def create_container(
    payload: ContainerCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    existing = db.query(Container).filter(Container.container_code == payload.container_code).first()
    if existing:
        raise HTTPException(status_code=400, detail="Container code already exists")
    
    container = Container(
        container_code=payload.container_code,
        capacity=payload.capacity,
        status=payload.status or "empty"
    )
    db.add(container)
    db.flush()  # Get ID
    
    # Generate simple QR code
    container.qr_code = generate_container_qr(container.container_code, container.id)
    
    db.commit()
    db.refresh(container)
    
    return container


@router.put("/{container_id}", response_model=ContainerResponse)
def update_container(
    container_id: str,
    payload: ContainerUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    container = db.query(Container).filter(Container.id == container_id).first()
    if not container:
        raise HTTPException(status_code=404, detail="Container not found")
    
    if payload.container_code is not None:
        existing = db.query(Container).filter(
            Container.container_code == payload.container_code,
            Container.id != container_id
        ).first()
        if existing:
            raise HTTPException(status_code=400, detail="Container code already exists")
        container.container_code = payload.container_code
        # Regenerate QR
        container.qr_code = generate_container_qr(payload.container_code, container.id)
    
    if payload.capacity is not None:
        container.capacity = payload.capacity
    
    if payload.status is not None:
        container.status = payload.status
    
    db.commit()
    db.refresh(container)
    
    return container


@router.delete("/{container_id}")
def delete_container(
    container_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    container = db.query(Container).filter(Container.id == container_id).first()
    if not container:
        raise HTTPException(status_code=404, detail="Container not found")
    
    db.delete(container)
    db.commit()
    
    return {"message": "Container deleted"}


@router.get("/{container_id}/qr")
def get_container_qr(
    container_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Get QR code data for a container."""
    container = db.query(Container).filter(Container.id == container_id).first()
    if not container:
        container = db.query(Container).filter(Container.container_code == container_id).first()
    
    if not container:
        raise HTTPException(status_code=404, detail="Container not found")
    
    # Generate QR if not exists
    if not container.qr_code:
        container.qr_code = generate_container_qr(container.container_code, container.id)
        db.commit()
    
    # Generate base64 image
    qr_image_base64 = generate_qr_image_base64(container.qr_code)
    
    return {
        "container_code": container.container_code,
        "qr_code": container.qr_code,
        "qr_image": f"data:image/png;base64,{qr_image_base64}" if qr_image_base64 else None
    }


@router.get("/export/csv")
def export_containers_to_csv(
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Export containers to CSV file with QR codes."""
    import csv
    query = db.query(Container)

    if status:
        query = query.filter(Container.status == status)

    containers = query.all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "container_code", "capacity", "status", "meter_count",
        "qr_code", "created_at"
    ])
    for c in containers:
        meter_count = db.query(ContainerMeterMap).filter(
            ContainerMeterMap.container_id == c.id,
            ContainerMeterMap.unassigned_at.is_(None)
        ).count()
        writer.writerow([
            c.container_code,
            c.capacity or "",
            c.status,
            meter_count,
            c.qr_code or "",
            c.created_at.isoformat() if c.created_at else "",
        ])

    return StreamingResponse(
        io.StringIO(output.getvalue()),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=containers_export.csv"}
    )
