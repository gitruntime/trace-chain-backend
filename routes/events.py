from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime

from db import get_db
from models import MeterEvent, Meter, User, ContainerMeterMap, TruckContainerMap, Location, Trip, Container, ContainerScan, MeterVerification, TripContainerMap
from schemas import EventCreate, EventResponse, TimelineEventResponse, ContainerScanRequest, MeterVerifyRequest, ContainerScanResponse, MeterVerificationResponse
from auth import get_current_user, require_admin_or_operator, require_any_role
from utils import validate_photo_type
from automation import process_scan_event, process_container_scan, process_meter_verification

router = APIRouter()


@router.post("/scan", response_model=dict)
def scan_event(
    payload: EventCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    from schemas import AutomationResult

    # Find meter
    meter = db.query(Meter).filter(Meter.id == payload.meter_id).first()
    if not meter:
        meter = db.query(Meter).filter(Meter.meter_id == payload.meter_id).first()
    if not meter:
        raise HTTPException(status_code=404, detail="Meter not found")

    # Validate photo
    if payload.photo_url:
        is_valid, error_msg = validate_photo_type(payload.event_type, payload.photo_type)
        if not is_valid:
            raise HTTPException(status_code=400, detail=error_msg)

    # Snapshot
    container_id_snapshot = None
    truck_id_snapshot = None
    container_assignment = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.meter_id == meter.id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .first()
    )
    if container_assignment:
        container_id_snapshot = container_assignment.container_id
        truck_assignment = (
            db.query(TruckContainerMap)
            .filter(TruckContainerMap.container_id == container_assignment.container_id)
            .filter(TruckContainerMap.unassigned_at.is_(None))
            .first()
        )
        if truck_assignment:
            truck_id_snapshot = truck_assignment.truck_id

    event = MeterEvent(
        meter_id=meter.id,
        event_type=payload.event_type,
        user_id=current_user.id,
        user_role=current_user.role,
        latitude=payload.latitude,
        longitude=payload.longitude,
        photo_url=payload.photo_url,
        photo_type=payload.photo_type,
        notes=payload.notes,
        location_id=payload.location_id,
        trip_id=payload.trip_id,
        container_id_snapshot=container_id_snapshot,
        truck_id_snapshot=truck_id_snapshot
    )
    db.add(event)

    # Update meter status
    status_mapping = {
        "WAREHOUSE_IN": "in_warehouse", "WAREHOUSE_OUT": "in_transit",
        "LOADED": "in_transit", "FIELDSTORE_IN": "in_transit",
        "UNLOADED": "at_site", "SITE_SCAN": "at_site",
        "COMMISSIONED": "installed", "INSTALLED": "installed",
        "DECOMMISSIONED": "decommissioned",
        "CHECKPOINT_SCAN": "in_transit",
    }
    if payload.event_type in status_mapping:
        meter.status = status_mapping[payload.event_type]

    db.commit()
    db.refresh(event)

    # Run automation
    automation_result = process_scan_event(db, event)

    return {
        "event": {
            "id": event.id,
            "meter_id": event.meter_id,
            "event_type": event.event_type,
            "location_id": event.location_id,
            "trip_id": event.trip_id,
            "created_at": str(event.created_at)
        },
        "automation": automation_result
    }


@router.post("/container-scan", response_model=dict)
def container_scan(
    payload: ContainerScanRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """
    Scan a container QR at a checkpoint location.
    This is the PRIMARY scan endpoint for operators at checkpoints.
    1. Finds the active trip for this container
    2. Matches to the next pending checkpoint
    3. Creates a ContainerScan record
    4. Returns list of meters to verify
    """
    # Find container by ID, container_code, or qr_code
    container = db.query(Container).filter(Container.id == payload.container_id).first()
    if not container:
        container = db.query(Container).filter(Container.container_code == payload.container_id).first()
    if not container:
        container = db.query(Container).filter(Container.qr_code == payload.container_id).first()
    if not container:
        raise HTTPException(status_code=404, detail="Container not found in system. Please scan a valid container QR.")

    result = process_container_scan(
        db=db,
        container=container,
        location_id=payload.location_id,
        lat=payload.latitude,
        lon=payload.longitude,
        user=current_user
    )

    # Get meters that need verification
    meters_to_verify = []
    meter_assignments = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.container_id == container.id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .all()
    )
    for ma in meter_assignments:
        meter = db.query(Meter).filter(Meter.id == ma.meter_id).first()
        if meter:
            meters_to_verify.append({
                "id": meter.id,
                "meter_id": meter.meter_id,
                "status": "PENDING"
            })

    result["container_code"] = container.container_code
    result["meters_to_verify"] = meters_to_verify
    result["scan_id"] = result.get("container_scan_id")
    if "already_scanned" not in result:
        result["already_scanned"] = False

    return result


@router.post("/meter-verify/{container_scan_id}", response_model=dict)
def verify_meter(
    container_scan_id: str,
    payload: MeterVerifyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """
    Verify a meter is present inside a container.
    Called after container-scan. Operator scans each meter QR
    to confirm it's physically present.
    """
    # Find the container scan
    container_scan = db.query(ContainerScan).filter(ContainerScan.id == container_scan_id).first()
    if not container_scan:
        raise HTTPException(status_code=404, detail="Container scan not found")

    # Find meter by ID or meter_id code
    meter = db.query(Meter).filter(Meter.id == payload.meter_id).first()
    if not meter:
        meter = db.query(Meter).filter(Meter.meter_id == payload.meter_id).first()
    if not meter:
        raise HTTPException(status_code=404, detail="Meter not found")

    # Process verification
    result = process_meter_verification(
        db=db,
        container_scan_id=container_scan_id,
        meter=meter,
        user=current_user,
        notes=None
    )

    return result


@router.get("/container-scan/{scan_id}", response_model=dict)
def get_container_scan_status(
    scan_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get status of a container scan including meter verification progress."""
    container_scan = db.query(ContainerScan).filter(ContainerScan.id == scan_id).first()
    if not container_scan:
        raise HTTPException(status_code=404, detail="Container scan not found")

    container = db.query(Container).filter(Container.id == container_scan.container_id).first()

    # Get all meter assignments for this container
    meter_assignments = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.container_id == container_scan.container_id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .all()
    )

    # Get verifications
    verifications = (
        db.query(MeterVerification)
        .filter(MeterVerification.container_scan_id == scan_id)
        .all()
    )
    verified_meter_ids = {v.meter_id for v in verifications}

    meters_status = []
    for ma in meter_assignments:
        meter = db.query(Meter).filter(Meter.id == ma.meter_id).first()
        if meter:
            is_verified = meter.id in verified_meter_ids
            meters_status.append({
                "id": meter.id,
                "meter_id": meter.meter_id,
                "status": "VERIFIED" if is_verified else "PENDING",
                "verified_at": next((str(v.verified_at) for v in verifications if v.meter_id == meter.id), None)
            })

    return {
        "id": container_scan.id,
        "trip_id": container_scan.trip_id,
        "checkpoint_id": container_scan.checkpoint_id,
        "container_id": container_scan.container_id,
        "container_code": container.container_code if container else None,
        "status": container_scan.status,
        "total_meters": int(container_scan.total_meters or 0),
        "verified_meters": int(container_scan.verified_meters or 0),
        "scanned_at": str(container_scan.scanned_at),
        "meters": meters_status
    }


@router.post("/", response_model=EventResponse)
def create_event(
    payload: EventCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_operator)
):
    """
    Create a new meter event.
    Records scan events with photo proof, GPS location, and user info.
    Validates photo type requirements per event type.
    """
    # Find meter by meter_id string or UUID
    meter = db.query(Meter).filter(Meter.id == payload.meter_id).first()
    if not meter:
        meter = db.query(Meter).filter(Meter.meter_id == payload.meter_id).first()
    
    if not meter:
        raise HTTPException(status_code=404, detail="Meter not found")
    
    # Validate photo type if photo provided
    if payload.photo_url:
        is_valid, error_msg = validate_photo_type(payload.event_type, payload.photo_type)
        if not is_valid:
            raise HTTPException(status_code=400, detail=error_msg)
    
    # Get current container and truck assignments for snapshot
    container_id_snapshot = None
    truck_id_snapshot = None
    
    container_assignment = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.meter_id == meter.id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .first()
    )
    
    if container_assignment:
        container_id_snapshot = container_assignment.container_id
        
        truck_assignment = (
            db.query(TruckContainerMap)
            .filter(TruckContainerMap.container_id == container_assignment.container_id)
            .filter(TruckContainerMap.unassigned_at.is_(None))
            .first()
        )
        if truck_assignment:
            truck_id_snapshot = truck_assignment.truck_id
    
    event = MeterEvent(
        meter_id=meter.id,
        event_type=payload.event_type,
        user_id=current_user.id,
        user_role=current_user.role,
        latitude=payload.latitude,
        longitude=payload.longitude,
        photo_url=payload.photo_url,
        photo_type=payload.photo_type,
        notes=payload.notes,
        location_id=payload.location_id,
        trip_id=payload.trip_id,
        container_id_snapshot=container_id_snapshot,
        truck_id_snapshot=truck_id_snapshot
    )
    db.add(event)
    
    # Update meter status based on event type
    status_mapping = {
        "WAREHOUSE_IN": "in_warehouse",
        "WAREHOUSE_OUT": "in_transit",
        "LOADED": "in_transit",
        "FIELDSTORE_IN": "in_transit",
        "UNLOADED": "at_site",
        "SITE_SCAN": "at_site",
        "COMMISSIONED": "installed",
        "INSTALLED": "installed",
        "DECOMMISSIONED": "decommissioned"
    }
    if payload.event_type in status_mapping:
        meter.status = status_mapping[payload.event_type]
    
    db.commit()
    db.refresh(event)
    
    # Run automation engine — match scan to trip, update checkpoints, etc.
    automation_result = process_scan_event(db, event)
    
    # Attach automation result as extra attribute (won't break EventResponse serialization)
    event._automation = automation_result
    
    return event


@router.get("/timeline/{meter_id}", response_model=List[TimelineEventResponse])
def get_meter_timeline(
    meter_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """
    Get full chain of custody timeline for a meter.
    Uses snapshot data for container/truck at event time.
    """
    # Find meter
    meter = db.query(Meter).filter(Meter.id == meter_id).first()
    if not meter:
        meter = db.query(Meter).filter(Meter.meter_id == meter_id).first()
    
    if not meter:
        raise HTTPException(status_code=404, detail="Meter not found")
    
    events = (
        db.query(MeterEvent)
        .filter(MeterEvent.meter_id == meter.id)
        .order_by(MeterEvent.created_at)
        .all()
    )
    
    result = []
    for event in events:
        container_code = None
        truck_code = None
        
        # Use snapshots if available, otherwise fall back to time-based lookup
        if event.container_id_snapshot:
            from models import Container, Truck
            container = db.query(Container).filter(Container.id == event.container_id_snapshot).first()
            if container:
                container_code = container.container_code
        
        if event.truck_id_snapshot:
            from models import Truck
            truck = db.query(Truck).filter(Truck.id == event.truck_id_snapshot).first()
            if truck:
                truck_code = truck.truck_code
        
        # Fallback to time-based lookup if no snapshot
        if not container_code:
            container_assignment = (
                db.query(ContainerMeterMap)
                .filter(ContainerMeterMap.meter_id == meter.id)
                .filter(ContainerMeterMap.assigned_at <= event.created_at)
                .filter(
                    (ContainerMeterMap.unassigned_at.is_(None)) | 
                    (ContainerMeterMap.unassigned_at >= event.created_at)
                )
                .first()
            )
            
            if container_assignment:
                container_code = container_assignment.container.container_code
                
                if not truck_code:
                    truck_assignment = (
                        db.query(TruckContainerMap)
                        .filter(TruckContainerMap.container_id == container_assignment.container_id)
                        .filter(TruckContainerMap.assigned_at <= event.created_at)
                        .filter(
                            (TruckContainerMap.unassigned_at.is_(None)) | 
                            (TruckContainerMap.unassigned_at >= event.created_at)
                        )
                        .first()
                    )
                    if truck_assignment:
                        truck_code = truck_assignment.truck.truck_code
        
        # Get username and location/trip info
        username = event.user.username if event.user else None
        location_name = None
        trip_code = None
        
        if event.location_id:
            location = db.query(Location).filter(Location.id == event.location_id).first()
            if location:
                location_name = location.name
        
        if event.trip_id:
            trip = db.query(Trip).filter(Trip.id == event.trip_id).first()
            if trip:
                trip_code = trip.trip_code
        
        result.append(TimelineEventResponse(
            id=event.id,
            meter_id=event.meter_id,
            event_type=event.event_type,
            user_id=event.user_id,
            user_role=event.user_role,
            latitude=event.latitude,
            longitude=event.longitude,
            photo_url=event.photo_url,
            photo_type=event.photo_type,
            notes=event.notes,
            location_id=event.location_id,
            trip_id=event.trip_id,
            container_id_snapshot=event.container_id_snapshot,
            truck_id_snapshot=event.truck_id_snapshot,
            created_at=event.created_at,
            container_code=container_code,
            truck_code=truck_code,
            username=username,
            location_name=location_name,
            trip_code=trip_code
        ))
    
    return result


@router.get("/", response_model=List[EventResponse])
def list_events(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, le=500),
    event_type: Optional[str] = None,
    user_id: Optional[str] = None,
    location_id: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    query = db.query(MeterEvent)
    
    if event_type:
        query = query.filter(MeterEvent.event_type == event_type)
    
    if user_id:
        query = query.filter(MeterEvent.user_id == user_id)
    
    if location_id:
        query = query.filter(MeterEvent.location_id == location_id)
    
    if date_from:
        query = query.filter(MeterEvent.created_at >= date_from)
    
    if date_to:
        query = query.filter(MeterEvent.created_at <= date_to)
    
    return query.order_by(MeterEvent.created_at.desc()).offset(skip).limit(limit).all()
