from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from db import get_db
from models import Truck, TruckContainerMap, User, Trip
from schemas import TruckCreate, TruckUpdate, TruckResponse, TruckDetailResponse, ContainerResponse, TripResponse
from auth import get_current_user, require_admin_or_operator, require_any_role
from utils import generate_truck_qr, export_trucks_csv, generate_qr_image_base64
import io

router = APIRouter()


@router.get("/", response_model=List[TruckResponse])
def list_trucks(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    status: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    query = db.query(Truck)
    
    if status:
        query = query.filter(Truck.status == status)
    
    if search:
        query = query.filter(Truck.truck_code.ilike(f"%{search}%"))
    
    return query.order_by(Truck.created_at.desc()).offset(skip).limit(limit).all()


@router.get("/{truck_id}/containers", response_model=List[ContainerResponse])
def get_truck_containers(
    truck_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user)
):
    """Get only the active containers assigned to a truck."""
    truck = db.query(Truck).filter(Truck.id == truck_id).first()
    if not truck:
        truck = db.query(Truck).filter(Truck.truck_code == truck_id).first()
    if not truck:
        raise HTTPException(status_code=404, detail="Truck not found")

    assignments = (
        db.query(TruckContainerMap)
        .filter(TruckContainerMap.truck_id == truck.id)
        .filter(TruckContainerMap.unassigned_at.is_(None))
        .all()
    )
    return [ContainerResponse.model_validate(a.container) for a in assignments]


@router.get("/{truck_id}", response_model=TruckDetailResponse)
def get_truck(
    truck_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Get truck details including containers on it."""
    truck = db.query(Truck).filter(Truck.id == truck_id).first()
    if not truck:
        truck = db.query(Truck).filter(Truck.truck_code == truck_id).first()
    
    if not truck:
        raise HTTPException(status_code=404, detail="Truck not found")
    
    # Get containers on truck
    assignments = (
        db.query(TruckContainerMap)
        .filter(TruckContainerMap.truck_id == truck.id)
        .filter(TruckContainerMap.unassigned_at.is_(None))
        .all()
    )
    containers = [ContainerResponse.model_validate(a.container) for a in assignments]
    
    # Get active trip
    active_trip = (
        db.query(Trip)
        .filter(Trip.truck_id == truck.id)
        .filter(Trip.status.in_(["PLANNED", "STARTED"]))
        .first()
    )
    
    # Get trip history
    trip_history = (
        db.query(Trip)
        .filter(Trip.truck_id == truck.id)
        .filter(Trip.status.in_(["COMPLETED", "CANCELLED"]))
        .order_by(Trip.ended_at.desc())
        .limit(10)
        .all()
    )
    
    return TruckDetailResponse(
        id=truck.id,
        truck_code=truck.truck_code,
        qr_code=truck.qr_code,
        driver_name=truck.driver_name,
        driver_phone=truck.driver_phone,
        status=truck.status,
        created_at=truck.created_at,
        containers=containers,
        active_trip=TripResponse.model_validate(active_trip) if active_trip else None,
        trip_history=[TripResponse.model_validate(t) for t in trip_history]
    )


@router.post("/", response_model=TruckResponse)
def create_truck(
    payload: TruckCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    existing = db.query(Truck).filter(Truck.truck_code == payload.truck_code).first()
    if existing:
        raise HTTPException(status_code=400, detail="Truck code already exists")
    
    truck = Truck(
        truck_code=payload.truck_code,
        driver_name=payload.driver_name,
        driver_phone=payload.driver_phone,
        status=payload.status or "available"
    )
    db.add(truck)
    db.flush()  # Get ID
    
    # Generate simple QR code
    truck.qr_code = generate_truck_qr(truck.truck_code, truck.id)
    
    db.commit()
    db.refresh(truck)
    
    return truck


@router.put("/{truck_id}", response_model=TruckResponse)
def update_truck(
    truck_id: str,
    payload: TruckUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    truck = db.query(Truck).filter(Truck.id == truck_id).first()
    if not truck:
        raise HTTPException(status_code=404, detail="Truck not found")
    
    if payload.truck_code is not None:
        existing = db.query(Truck).filter(
            Truck.truck_code == payload.truck_code,
            Truck.id != truck_id
        ).first()
        if existing:
            raise HTTPException(status_code=400, detail="Truck code already exists")
        truck.truck_code = payload.truck_code
        # Regenerate QR
        truck.qr_code = generate_truck_qr(payload.truck_code, truck.id)
    
    if payload.driver_name is not None:
        truck.driver_name = payload.driver_name
    
    if payload.driver_phone is not None:
        truck.driver_phone = payload.driver_phone
    
    if payload.status is not None:
        truck.status = payload.status
    
    db.commit()
    db.refresh(truck)
    
    return truck


@router.delete("/{truck_id}")
def delete_truck(
    truck_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    truck = db.query(Truck).filter(Truck.id == truck_id).first()
    if not truck:
        raise HTTPException(status_code=404, detail="Truck not found")
    
    db.delete(truck)
    db.commit()
    
    return {"message": "Truck deleted"}


@router.get("/{truck_id}/qr")
def get_truck_qr(
    truck_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Get QR code data for a truck."""
    truck = db.query(Truck).filter(Truck.id == truck_id).first()
    if not truck:
        truck = db.query(Truck).filter(Truck.truck_code == truck_id).first()
    
    if not truck:
        raise HTTPException(status_code=404, detail="Truck not found")
    
    # Generate QR if not exists
    if not truck.qr_code:
        truck.qr_code = generate_truck_qr(truck.truck_code, truck.id)
        db.commit()
    
    # Generate base64 image
    qr_image_base64 = generate_qr_image_base64(truck.qr_code)
    
    return {
        "truck_code": truck.truck_code,
        "qr_code": truck.qr_code,
        "qr_image": f"data:image/png;base64,{qr_image_base64}" if qr_image_base64 else None
    }


@router.get("/export/csv")
def export_trucks_to_csv(
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Export trucks to CSV file with QR codes."""
    import csv
    query = db.query(Truck)

    if status:
        query = query.filter(Truck.status == status)

    trucks = query.all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "truck_code", "driver_name", "driver_phone", "status",
        "qr_code", "created_at"
    ])
    for t in trucks:
        writer.writerow([
            t.truck_code,
            t.driver_name or "",
            t.driver_phone or "",
            t.status,
            t.qr_code or "",
            t.created_at.isoformat() if t.created_at else "",
        ])

    return StreamingResponse(
        io.StringIO(output.getvalue()),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=trucks_export.csv"}
    )
