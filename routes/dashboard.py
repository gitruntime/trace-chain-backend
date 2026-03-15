from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import func
from db import get_db
from models import Meter, Container, Truck, MeterEvent, Alert, User, Trip, Location, ContainerScan, TripCheckpoint, TripContainerMap, ContainerMeterMap, MeterBox, ContainerSeal
from schemas import DashboardStats
from auth import get_current_user, require_any_role

router = APIRouter()


@router.get("/stats", response_model=DashboardStats)
def get_dashboard_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    # Total counts
    total_meters = db.query(Meter).count()
    total_containers = db.query(Container).count()
    total_trucks = db.query(Truck).count()
    total_events = db.query(MeterEvent).count()
    open_alerts = db.query(Alert).filter(Alert.resolved == "false").count()
    total_locations = db.query(Location).filter(Location.active == True).count()
    total_trips = db.query(Trip).count()
    active_trips = db.query(Trip).filter(Trip.status.in_(["STARTED", "IN_TRANSIT"])).count()
    
    # Status breakdowns
    meters_by_status = {}
    meter_statuses = db.query(Meter.status, func.count(Meter.id)).group_by(Meter.status).all()
    for status, count in meter_statuses:
        meters_by_status[status or "unknown"] = count
    
    containers_by_status = {}
    container_statuses = db.query(Container.status, func.count(Container.id)).group_by(Container.status).all()
    for status, count in container_statuses:
        containers_by_status[status or "unknown"] = count
    
    trucks_by_status = {}
    truck_statuses = db.query(Truck.status, func.count(Truck.id)).group_by(Truck.status).all()
    for status, count in truck_statuses:
        trucks_by_status[status or "unknown"] = count
    
    trips_by_status = {}
    trip_statuses = db.query(Trip.status, func.count(Trip.id)).group_by(Trip.status).all()
    for status, count in trip_statuses:
        trips_by_status[status or "unknown"] = count

    # Meter Box stats
    total_meter_boxes = db.query(MeterBox).count()
    boxes_by_status = {}
    box_statuses = db.query(MeterBox.status, func.count(MeterBox.id)).group_by(MeterBox.status).all()
    for status, count in box_statuses:
        boxes_by_status[status or "unknown"] = count

    total_seals = db.query(ContainerSeal).count()
    
    return DashboardStats(
        total_meters=total_meters,
        total_containers=total_containers,
        total_trucks=total_trucks,
        total_events=total_events,
        open_alerts=open_alerts,
        meters_by_status=meters_by_status,
        containers_by_status=containers_by_status,
        trucks_by_status=trucks_by_status,
        total_locations=total_locations,
        total_trips=total_trips,
        active_trips=active_trips,
        trips_by_status=trips_by_status,
        total_meter_boxes=total_meter_boxes,
        total_seals=total_seals,
        boxes_by_status=boxes_by_status,
    )


@router.get("/recent-events")
def get_recent_events(
    limit: int = 10,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Get recent tracking events."""
    events = (
        db.query(MeterEvent)
        .order_by(MeterEvent.created_at.desc())
        .limit(limit)
        .all()
    )
    
    return [
        {
            "id": e.id,
            "meter_id": e.meter_id,
            "event_type": e.event_type,
            "created_at": e.created_at,
            "user_role": e.user_role,
            "notes": e.notes,
            "location_name": (db.query(Location).filter(Location.id == e.location_id).first().name if e.location_id else None),
            "meter_code": (db.query(Meter).filter(Meter.id == e.meter_id).first().meter_id if e.meter_id else None),
            "trip_code": (db.query(Trip).filter(Trip.id == e.trip_id).first().trip_code if e.trip_id else None),
        }
        for e in events
    ]


@router.get("/recent-alerts")
def get_recent_alerts(
    limit: int = 5,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Get recent alerts."""
    alerts = (
        db.query(Alert)
        .filter(Alert.resolved == "false")
        .order_by(Alert.created_at.desc())
        .limit(limit)
        .all()
    )
    
    return [
        {
            "id": a.id,
            "alert_type": a.alert_type,
            "severity": a.severity,
            "message": a.message,
            "created_at": a.created_at
        }
        for a in alerts
    ]


@router.get("/active-trips")
def get_dashboard_active_trips(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_role)
):
    """Get active trips summary for dashboard widget."""
    active_trips = (
        db.query(Trip)
        .filter(Trip.status.in_(["STARTED", "IN_TRANSIT"]))
        .order_by(Trip.started_at.desc())
        .all()
    )
    
    result = []
    for trip in active_trips:
        # Get checkpoint progress
        total_checkpoints = db.query(TripCheckpoint).filter(TripCheckpoint.trip_id == trip.id).count()
        reached_checkpoints = db.query(TripCheckpoint).filter(
            TripCheckpoint.trip_id == trip.id,
            TripCheckpoint.status == "REACHED"
        ).count()
        
        progress = (reached_checkpoints / total_checkpoints * 100) if total_checkpoints > 0 else 0
        
        # Get current location name
        current_loc_name = None
        if trip.current_location_id:
            loc = db.query(Location).filter(Location.id == trip.current_location_id).first()
            if loc:
                current_loc_name = loc.name
        
        # Get truck info
        truck_code = None
        if trip.truck_id:
            truck = db.query(Truck).filter(Truck.id == trip.truck_id).first()
            if truck:
                truck_code = truck.truck_code

        # Container scan summary
        total_containers = db.query(TripContainerMap).filter(TripContainerMap.trip_id == trip.id).count()
        containers_scanned = (
            db.query(ContainerScan.container_id)
            .filter(ContainerScan.trip_id == trip.id)
            .distinct()
            .count()
        )
        # Count actual meters assigned to trip containers (via ContainerMeterMap)
        trip_container_ids = [
            tcm.container_id for tcm in
            db.query(TripContainerMap).filter(TripContainerMap.trip_id == trip.id).all()
        ]
        total_meters = (
            db.query(ContainerMeterMap)
            .filter(ContainerMeterMap.container_id.in_(trip_container_ids))
            .filter(ContainerMeterMap.unassigned_at == None)
            .count()
        ) if trip_container_ids else 0
        
        verified_meters = 0
        for scan in db.query(ContainerScan).filter(ContainerScan.trip_id == trip.id).all():
            verified_meters += int(scan.verified_meters or 0)

        # Last scan location  
        last_scan = (
            db.query(ContainerScan)
            .filter(ContainerScan.trip_id == trip.id)
            .order_by(ContainerScan.scanned_at.desc())
            .first()
        )
        last_scan_location = None
        last_scan_time = None
        if last_scan:
            last_scan_time = last_scan.scanned_at
            if last_scan.location_id:
                scan_loc = db.query(Location).filter(Location.id == last_scan.location_id).first()
                if scan_loc:
                    last_scan_location = scan_loc.name
        
        result.append({
            "id": trip.id,
            "trip_code": trip.trip_code,
            "status": trip.status,
            "truck_code": truck_code,
            "current_location": current_loc_name,
            "progress_percent": round(progress, 1),
            "total_checkpoints": total_checkpoints,
            "reached_checkpoints": reached_checkpoints,
            "started_at": trip.started_at,
            "total_containers": total_containers,
            "containers_scanned": containers_scanned,
            "total_meters": total_meters,
            "verified_meters": verified_meters,
            "last_scan_location": last_scan_location,
            "last_scan_time": last_scan_time,
            "checkpoints": [
                {
                    "name": (db.query(Location).filter(Location.id == cp.location_id).first().name if cp.location_id else f"CP #{int(cp.sequence)}"),
                    "type": cp.checkpoint_type,
                    "status": cp.status,
                    "reached_at": cp.reached_at,
                    "sequence": cp.sequence
                }
                for cp in db.query(TripCheckpoint)
                    .filter(TripCheckpoint.trip_id == trip.id)
                    .order_by(TripCheckpoint.sequence)
                    .all()
            ],
            "container_scans": [
                {
                    "container_code": (db.query(Container).filter(Container.id == scan.container_id).first().container_code if scan.container_id else "?"),
                    "location": (db.query(Location).filter(Location.id == scan.location_id).first().name if scan.location_id else None),
                    "status": scan.status,
                    "total_meters": int(scan.total_meters or 0),
                    "verified_meters": int(scan.verified_meters or 0),
                    "scanned_at": scan.scanned_at
                }
                for scan in db.query(ContainerScan)
                    .filter(ContainerScan.trip_id == trip.id)
                    .order_by(ContainerScan.scanned_at)
                    .all()
            ]
        })
    
    return result
