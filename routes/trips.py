from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func
from typing import List, Optional
from datetime import datetime
from db import get_db
from models import Trip, TripContainerMap, TripCheckpoint, Container, Truck, Location, TruckContainerMap, MeterEvent, Meter, ContainerMeterMap, ContainerScan, MeterVerification
from schemas import (
    TripCreate, TripUpdate, TripResponse, TripDetailResponse,
    TripContainerAssignRequest, ContainerResponse, LocationResponse,
    CheckpointResponse, CheckpointCheckinRequest, TripLiveResponse,
    ContainerScanResponse, MeterVerificationResponse, ContainerScanSummary
)
from auth import get_current_user, require_role
from automation import create_trip_checkpoints, process_scan_event

router = APIRouter()


@router.get("/", response_model=List[TripResponse])
def list_trips(
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    truck_id: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, le=500),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    query = db.query(Trip)
    
    if search:
        query = query.filter(Trip.trip_code.ilike(f"%{search}%"))
    if status:
        query = query.filter(Trip.status == status)
    if truck_id:
        query = query.filter(Trip.truck_id == truck_id)
    
    return query.order_by(Trip.created_at.desc()).offset(skip).limit(limit).all()


def _build_trip_detail(trip, db):
    """Build a TripDetailResponse with all related data."""
    containers = [tc.container for tc in trip.container_assignments]

    # Resolve waypoint locations from planned_route JSON
    waypoint_locations = []
    if trip.planned_route and isinstance(trip.planned_route, list):
        for loc_id in trip.planned_route:
            loc = db.query(Location).filter(Location.id == loc_id).first()
            if loc:
                waypoint_locations.append(loc)

    return TripDetailResponse(
        id=trip.id,
        trip_code=trip.trip_code,
        truck_id=trip.truck_id,
        start_location_id=trip.start_location_id,
        end_location_id=trip.end_location_id,
        planned_route=trip.planned_route,
        status=trip.status,
        started_at=trip.started_at,
        ended_at=trip.ended_at,
        created_at=trip.created_at,
        truck=trip.truck,
        start_location=trip.start_location,
        end_location=trip.end_location,
        waypoint_locations=waypoint_locations,
        containers=containers
    )


def _build_trip_live(trip, db):
    """Build a TripLiveResponse with checkpoints and progress."""
    base = _build_trip_detail(trip, db)

    # Get checkpoints
    checkpoints = (
        db.query(TripCheckpoint)
        .filter(TripCheckpoint.trip_id == trip.id)
        .order_by(TripCheckpoint.sequence)
        .all()
    )

    checkpoint_responses = []
    for cp in checkpoints:
        loc = db.query(Location).filter(Location.id == cp.location_id).first() if cp.location_id else None
        checkpoint_responses.append(CheckpointResponse(
            id=cp.id,
            trip_id=cp.trip_id,
            location_id=cp.location_id,
            sequence=cp.sequence,
            checkpoint_type=cp.checkpoint_type,
            status=cp.status,
            reached_at=cp.reached_at,
            reached_by_user_id=cp.reached_by_user_id,
            event_id=cp.event_id,
            created_at=cp.created_at,
            location=loc
        ))

    total = len(checkpoints)
    reached = sum(1 for cp in checkpoints if cp.status == "REACHED")
    progress = (reached / total * 100) if total > 0 else 0

    # Current = last reached, Next = first pending
    current_cp = None
    next_cp = None
    for cpr in checkpoint_responses:
        if cpr.status == "REACHED":
            current_cp = cpr
    for cpr in checkpoint_responses:
        if cpr.status == "PENDING":
            next_cp = cpr
            break

    return TripLiveResponse(
        **base.model_dump(),
        checkpoints=checkpoint_responses,
        progress_percent=round(progress, 1),
        current_checkpoint=current_cp,
        next_checkpoint=next_cp
    )


@router.get("/active/list", response_model=List[TripLiveResponse])
def get_active_trips(
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Get all active (STARTED/IN_TRANSIT) trips with checkpoint progress."""
    trips = (
        db.query(Trip)
        .options(
            joinedload(Trip.truck),
            joinedload(Trip.start_location),
            joinedload(Trip.end_location),
            joinedload(Trip.container_assignments).joinedload(TripContainerMap.container)
        )
        .filter(Trip.status.in_(["STARTED", "IN_TRANSIT"]))
        .order_by(Trip.started_at.desc())
        .all()
    )
    return [_build_trip_live(t, db) for t in trips]


@router.get("/{trip_id}", response_model=TripDetailResponse)
def get_trip(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    trip = db.query(Trip).options(
        joinedload(Trip.truck),
        joinedload(Trip.start_location),
        joinedload(Trip.end_location),
        joinedload(Trip.container_assignments).joinedload(TripContainerMap.container)
    ).filter(Trip.id == trip_id).first()
    
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    
    return _build_trip_detail(trip, db)


@router.post("/", response_model=TripDetailResponse)
def create_trip(
    payload: TripCreate,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin", "operator"))
):
    # Check for duplicate trip code
    existing = db.query(Trip).filter(Trip.trip_code == payload.trip_code).first()
    if existing:
        raise HTTPException(status_code=400, detail="Trip with this code already exists")
    
    # Validate truck if provided
    truck = None
    if payload.truck_id:
        truck = db.query(Truck).filter(Truck.id == payload.truck_id).first()
        if not truck:
            raise HTTPException(status_code=400, detail="Truck not found")
    
    # Validate start location (required)
    loc = db.query(Location).filter(Location.id == payload.start_location_id).first()
    if not loc:
        raise HTTPException(status_code=400, detail="Start location not found")
    
    # Validate end location (required)
    loc = db.query(Location).filter(Location.id == payload.end_location_id).first()
    if not loc:
        raise HTTPException(status_code=400, detail="End location not found")
    
    # Validate waypoint locations if provided
    waypoint_ids = []
    if payload.waypoint_location_ids:
        for wp_id in payload.waypoint_location_ids:
            wp_loc = db.query(Location).filter(Location.id == wp_id).first()
            if not wp_loc:
                raise HTTPException(status_code=400, detail=f"Waypoint location {wp_id} not found")
            waypoint_ids.append(wp_id)
    
    trip = Trip(
        trip_code=payload.trip_code,
        truck_id=payload.truck_id,
        start_location_id=payload.start_location_id,
        end_location_id=payload.end_location_id,
        planned_route=waypoint_ids if waypoint_ids else None,
        status="PLANNED"
    )
    db.add(trip)
    db.flush()  # Get the trip ID before committing
    
    # Auto-assign containers from truck
    if truck:
        truck_containers = (
            db.query(TruckContainerMap)
            .filter(TruckContainerMap.truck_id == truck.id)
            .filter(TruckContainerMap.unassigned_at.is_(None))
            .all()
        )
        for tc in truck_containers:
            assignment = TripContainerMap(
                trip_id=trip.id,
                container_id=tc.container_id
            )
            db.add(assignment)
    
    db.commit()
    
    # Reload with relationships
    trip = db.query(Trip).options(
        joinedload(Trip.truck),
        joinedload(Trip.start_location),
        joinedload(Trip.end_location),
        joinedload(Trip.container_assignments).joinedload(TripContainerMap.container)
    ).filter(Trip.id == trip.id).first()
    
    return _build_trip_detail(trip, db)


@router.put("/{trip_id}", response_model=TripDetailResponse)
def update_trip(
    trip_id: str,
    payload: TripUpdate,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin", "operator"))
):
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    
    if trip.status not in ["PLANNED", "STARTED"] and payload.status is None:
        raise HTTPException(status_code=400, detail="Cannot update completed or cancelled trips")
    
    update_data = payload.model_dump(exclude_unset=True)
    
    # Handle waypoints separately
    new_waypoints = update_data.pop("waypoint_location_ids", None)
    if new_waypoints is not None:
        # Validate waypoint locations
        for wp_id in new_waypoints:
            wp_loc = db.query(Location).filter(Location.id == wp_id).first()
            if not wp_loc:
                raise HTTPException(status_code=400, detail=f"Waypoint location {wp_id} not found")
        trip.planned_route = new_waypoints if new_waypoints else None
    
    # Check if truck is being changed
    truck_changed = "truck_id" in update_data and update_data["truck_id"] != trip.truck_id
    
    for key, value in update_data.items():
        setattr(trip, key, value)
    
    # If truck changed, re-assign containers from new truck
    if truck_changed and trip.status == "PLANNED":
        # Remove old container assignments
        db.query(TripContainerMap).filter(TripContainerMap.trip_id == trip_id).delete()
        
        # Auto-assign from new truck
        if trip.truck_id:
            truck_containers = (
                db.query(TruckContainerMap)
                .filter(TruckContainerMap.truck_id == trip.truck_id)
                .filter(TruckContainerMap.unassigned_at.is_(None))
                .all()
            )
            for tc in truck_containers:
                assignment = TripContainerMap(
                    trip_id=trip.id,
                    container_id=tc.container_id
                )
                db.add(assignment)
    
    db.commit()
    
    # Reload with relationships
    trip = db.query(Trip).options(
        joinedload(Trip.truck),
        joinedload(Trip.start_location),
        joinedload(Trip.end_location),
        joinedload(Trip.container_assignments).joinedload(TripContainerMap.container)
    ).filter(Trip.id == trip.id).first()
    
    return _build_trip_detail(trip, db)


@router.post("/{trip_id}/start", response_model=TripResponse)
def start_trip(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin", "operator"))
):
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    
    if trip.status != "PLANNED":
        raise HTTPException(status_code=400, detail="Can only start planned trips")
    
    if not trip.truck_id:
        raise HTTPException(status_code=400, detail="Trip must have a truck assigned")
    
    trip.status = "STARTED"
    trip.started_at = datetime.utcnow()
    
    # Update truck status
    truck = db.query(Truck).filter(Truck.id == trip.truck_id).first()
    if truck:
        truck.status = "in_transit"
    
    # Auto-create checkpoints from the route
    num_checkpoints = create_trip_checkpoints(db, trip)
    
    db.commit()
    db.refresh(trip)
    return trip


@router.post("/{trip_id}/end", response_model=TripResponse)
def end_trip(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin", "operator"))
):
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    
    if trip.status != "STARTED":
        raise HTTPException(status_code=400, detail="Can only end started trips")
    
    trip.status = "COMPLETED"
    trip.ended_at = datetime.utcnow()
    
    # Update truck status
    truck = db.query(Truck).filter(Truck.id == trip.truck_id).first()
    if truck:
        truck.status = "available"
    
    db.commit()
    db.refresh(trip)
    return trip


@router.post("/{trip_id}/cancel", response_model=TripResponse)
def cancel_trip(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin"))
):
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    
    if trip.status == "COMPLETED":
        raise HTTPException(status_code=400, detail="Cannot cancel completed trips")
    
    trip.status = "CANCELLED"
    trip.ended_at = datetime.utcnow()
    
    # Update truck status if assigned
    if trip.truck_id:
        truck = db.query(Truck).filter(Truck.id == trip.truck_id).first()
        if truck:
            truck.status = "available"
    
    db.commit()
    db.refresh(trip)
    return trip


@router.delete("/{trip_id}")
def delete_trip(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin"))
):
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    
    if trip.status != "PLANNED":
        raise HTTPException(status_code=400, detail="Can only delete planned trips")
    
    # Delete container assignments first
    db.query(TripContainerMap).filter(TripContainerMap.trip_id == trip_id).delete()
    db.delete(trip)
    db.commit()
    return {"message": "Trip deleted"}


# ==================== CONTAINER ASSIGNMENTS ====================

@router.get("/{trip_id}/containers", response_model=List[ContainerResponse])
def get_trip_containers(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Get containers assigned to a trip."""
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    
    assignments = db.query(TripContainerMap).filter(
        TripContainerMap.trip_id == trip_id
    ).all()
    
    container_ids = [a.container_id for a in assignments]
    containers = db.query(Container).filter(Container.id.in_(container_ids)).all()
    return containers


@router.post("/{trip_id}/containers", response_model=dict)
def assign_containers_to_trip(
    trip_id: str,
    payload: TripContainerAssignRequest,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin", "operator"))
):
    """Assign containers to a trip."""
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    
    if trip.status not in ["PLANNED", "STARTED"]:
        raise HTTPException(status_code=400, detail="Cannot modify containers for completed/cancelled trips")
    
    assigned = 0
    for container_id in payload.container_ids:
        # Check if container exists
        container = db.query(Container).filter(Container.id == container_id).first()
        if not container:
            continue
        
        # Check if already assigned
        existing = db.query(TripContainerMap).filter(
            TripContainerMap.trip_id == trip_id,
            TripContainerMap.container_id == container_id
        ).first()
        if existing:
            continue
        
        # Create assignment
        assignment = TripContainerMap(
            trip_id=trip_id,
            container_id=container_id
        )
        db.add(assignment)
        assigned += 1
    
    db.commit()
    return {"message": f"Assigned {assigned} containers to trip"}


@router.delete("/{trip_id}/containers/{container_id}")
def remove_container_from_trip(
    trip_id: str,
    container_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin", "operator"))
):
    """Remove a container from a trip."""
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    
    if trip.status not in ["PLANNED", "STARTED"]:
        raise HTTPException(status_code=400, detail="Cannot modify containers for completed/cancelled trips")
    
    assignment = db.query(TripContainerMap).filter(
        TripContainerMap.trip_id == trip_id,
        TripContainerMap.container_id == container_id
    ).first()
    
    if assignment:
        db.delete(assignment)
        db.commit()
    
    return {"message": "Container removed from trip"}


# ==================== LIVE TRIP & CHECKPOINTS ====================

@router.get("/{trip_id}/live", response_model=TripLiveResponse)
def get_trip_live(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Get live trip status with checkpoint progress."""
    trip = db.query(Trip).options(
        joinedload(Trip.truck),
        joinedload(Trip.start_location),
        joinedload(Trip.end_location),
        joinedload(Trip.container_assignments).joinedload(TripContainerMap.container)
    ).filter(Trip.id == trip_id).first()

    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    return _build_trip_live(trip, db)


@router.get("/{trip_id}/checkpoints", response_model=List[CheckpointResponse])
def get_trip_checkpoints(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Get all checkpoints for a trip."""
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    checkpoints = (
        db.query(TripCheckpoint)
        .filter(TripCheckpoint.trip_id == trip_id)
        .order_by(TripCheckpoint.sequence)
        .all()
    )

    result = []
    for cp in checkpoints:
        loc = db.query(Location).filter(Location.id == cp.location_id).first() if cp.location_id else None
        result.append(CheckpointResponse(
            id=cp.id,
            trip_id=cp.trip_id,
            location_id=cp.location_id,
            sequence=cp.sequence,
            checkpoint_type=cp.checkpoint_type,
            status=cp.status,
            reached_at=cp.reached_at,
            reached_by_user_id=cp.reached_by_user_id,
            event_id=cp.event_id,
            created_at=cp.created_at,
            location=loc
        ))
    return result


@router.post("/{trip_id}/checkin/{checkpoint_id}", response_model=dict)
def manual_checkin(
    trip_id: str,
    checkpoint_id: str,
    payload: CheckpointCheckinRequest = None,
    db: Session = Depends(get_db),
    current_user = Depends(require_role("admin", "operator"))
):
    """
    Manual check-in at a checkpoint (no meter scan required).
    Useful for testing or when operator arrives at location without scanning.
    """
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    if trip.status not in ["STARTED", "IN_TRANSIT"]:
        raise HTTPException(status_code=400, detail="Trip must be active to check in")

    checkpoint = db.query(TripCheckpoint).filter(
        TripCheckpoint.id == checkpoint_id,
        TripCheckpoint.trip_id == trip_id
    ).first()
    if not checkpoint:
        raise HTTPException(status_code=404, detail="Checkpoint not found")

    if checkpoint.status == "REACHED":
        raise HTTPException(status_code=400, detail="Checkpoint already reached")

    # Mark reached
    checkpoint.status = "REACHED"
    checkpoint.reached_at = datetime.utcnow()
    checkpoint.reached_by_user_id = current_user.id

    # Update trip current location
    if checkpoint.location_id:
        trip.current_location_id = checkpoint.location_id

    # Auto-transition trip status
    new_status = None
    if checkpoint.checkpoint_type == "START" and trip.status == "STARTED":
        trip.status = "IN_TRANSIT"
        new_status = "IN_TRANSIT"
    elif checkpoint.checkpoint_type == "END":
        trip.status = "COMPLETED"
        trip.ended_at = datetime.utcnow()
        new_status = "COMPLETED"
        if trip.truck_id:
            truck = db.query(Truck).filter(Truck.id == trip.truck_id).first()
            if truck:
                truck.status = "available"
    elif checkpoint.checkpoint_type == "WAYPOINT" and trip.status == "STARTED":
        trip.status = "IN_TRANSIT"
        new_status = "IN_TRANSIT"

    # Check for skipped checkpoints
    all_checkpoints = (
        db.query(TripCheckpoint)
        .filter(TripCheckpoint.trip_id == trip_id)
        .order_by(TripCheckpoint.sequence)
        .all()
    )
    for cp in all_checkpoints:
        if cp.status == "PENDING" and cp.sequence < checkpoint.sequence:
            cp.status = "SKIPPED"

    db.commit()

    # Build response
    loc_name = None
    if checkpoint.location_id:
        loc = db.query(Location).filter(Location.id == checkpoint.location_id).first()
        if loc:
            loc_name = loc.name

    return {
        "message": f"Checked in at {loc_name or 'checkpoint'}",
        "checkpoint_type": checkpoint.checkpoint_type,
        "trip_status": trip.status,
        "status_changed": new_status is not None,
        "new_status": new_status
    }


# ==================== VERIFICATION STATUS ====================

@router.get("/{trip_id}/verification", response_model=dict)
def get_trip_verification_status(
    trip_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """
    Get full container scan + meter verification status for a trip.
    Shows per-checkpoint: which containers were scanned, which meters verified.
    """
    trip = db.query(Trip).filter(Trip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    checkpoints = (
        db.query(TripCheckpoint)
        .filter(TripCheckpoint.trip_id == trip_id)
        .order_by(TripCheckpoint.sequence)
        .all()
    )

    # Get all containers in this trip
    trip_containers = (
        db.query(TripContainerMap)
        .filter(TripContainerMap.trip_id == trip_id)
        .all()
    )
    total_containers = len(trip_containers)

    # Total meters across all containers
    total_meters = 0
    for tc in trip_containers:
        meter_count = (
            db.query(ContainerMeterMap)
            .filter(ContainerMeterMap.container_id == tc.container_id)
            .filter(ContainerMeterMap.unassigned_at.is_(None))
            .count()
        )
        total_meters += meter_count

    # Build per-checkpoint summaries
    checkpoint_summaries = []
    for cp in checkpoints:
        loc = db.query(Location).filter(Location.id == cp.location_id).first() if cp.location_id else None

        # Get container scans at this checkpoint
        scans = (
            db.query(ContainerScan)
            .filter(ContainerScan.trip_id == trip_id)
            .filter(ContainerScan.checkpoint_id == cp.id)
            .all()
        )

        containers_scanned = len(scans)
        cp_meters_verified = sum(int(s.verified_meters or 0) for s in scans)
        cp_meters_total = sum(int(s.total_meters or 0) for s in scans)

        scan_details = []
        for scan in scans:
            container = db.query(Container).filter(Container.id == scan.container_id).first()
            verifications = (
                db.query(MeterVerification)
                .filter(MeterVerification.container_scan_id == scan.id)
                .all()
            )
            scan_details.append({
                "scan_id": scan.id,
                "container_id": scan.container_id,
                "container_code": container.container_code if container else None,
                "status": scan.status,
                "total_meters": int(scan.total_meters or 0),
                "verified_meters": int(scan.verified_meters or 0),
                "scanned_at": str(scan.scanned_at),
                "verifications": [
                    {
                        "meter_id": v.meter_id,
                        "status": v.status,
                        "verified_at": str(v.verified_at)
                    }
                    for v in verifications
                ]
            })

        checkpoint_summaries.append({
            "checkpoint_id": cp.id,
            "checkpoint_type": cp.checkpoint_type,
            "checkpoint_status": cp.status,
            "location_name": loc.name if loc else None,
            "sequence": cp.sequence,
            "containers_scanned": containers_scanned,
            "containers_total": total_containers,
            "meters_verified": cp_meters_verified,
            "meters_total": cp_meters_total,
            "scans": scan_details
        })

    return {
        "trip_id": trip.id,
        "trip_code": trip.trip_code,
        "status": trip.status,
        "total_containers": total_containers,
        "total_meters": total_meters,
        "checkpoints": checkpoint_summaries
    }
