"""Scan-driven automation engine.
Matches scans to active trips, updates checkpoints, transitions trip status,
and generates alerts for anomalies (off-route, skipped checkpoint, etc.).
"""

import uuid
from datetime import datetime
from typing import Optional, List, Tuple
from sqlalchemy.orm import Session
from models import (
    MeterEvent, Meter, Trip, TripCheckpoint, TripContainerMap,
    ContainerMeterMap, TruckContainerMap, Alert, Location, Container,
    ContainerScan, MeterVerification
)
from utils import haversine_distance


def generate_uuid():
    return str(uuid.uuid4())


# Proximity threshold in km for matching a scan to a checkpoint location
# Set generous for demo — real deployment would use 1-5 km
CHECKPOINT_PROXIMITY_KM = 50.0


class AutomationEngine:
    """
    Core automation: given a scan event, figure out what trip it belongs to,
    update checkpoints, and transition trip states.
    """

    def __init__(self, db: Session):
        self.db = db
        self.alerts: List[str] = []

    def process_event(self, event: MeterEvent) -> dict:
        """
        Main entry point. Called after every event creation.
        Returns a dict describing what automation actions were taken.
        """
        result = {
            "trip_id": None,
            "trip_code": None,
            "checkpoint_reached": None,
            "checkpoint_type": None,
            "trip_status_changed": None,
            "alerts_generated": [],
            "message": "No active trip automation triggered"
        }

        # Step 1: Find the active trip for this meter's container/truck
        trip = self._find_active_trip(event)
        if not trip:
            return result

        result["trip_id"] = trip.id
        result["trip_code"] = trip.trip_code

        # Step 2: Link the event to the trip if not already
        if not event.trip_id:
            event.trip_id = trip.id

        # Step 3: Try to match the scan location to a checkpoint
        checkpoint = self._match_checkpoint(trip, event)
        if checkpoint:
            result["checkpoint_reached"] = checkpoint.location.name if checkpoint.location else f"Checkpoint #{int(checkpoint.sequence)}"
            result["checkpoint_type"] = checkpoint.checkpoint_type
            result["message"] = f"Reached {checkpoint.checkpoint_type} checkpoint: {result['checkpoint_reached']}"

            # Step 4: Transition trip status based on which checkpoint was reached
            new_status = self._update_trip_status(trip, checkpoint)
            if new_status:
                result["trip_status_changed"] = new_status
                result["message"] += f" | Trip status → {new_status}"

        # Step 5: Check for off-route scan (has location but doesn't match any checkpoint)
        elif event.location_id:
            off_route_alert = self._check_off_route(trip, event)
            if off_route_alert:
                self.alerts.append(off_route_alert)

        # Step 6: Check for skipped checkpoints
        skip_alerts = self._check_skipped_checkpoints(trip)
        self.alerts.extend(skip_alerts)

        result["alerts_generated"] = self.alerts
        self.db.commit()
        return result

    def _find_active_trip(self, event: MeterEvent) -> Optional[Trip]:
        """
        Find an active trip (STARTED or IN_TRANSIT) that involves this meter.
        Chain: meter → container → truck → trip
        """
        meter = self.db.query(Meter).filter(Meter.id == event.meter_id).first()
        if not meter:
            return None

        # Find active container assignment for this meter
        container_map = (
            self.db.query(ContainerMeterMap)
            .filter(ContainerMeterMap.meter_id == meter.id)
            .filter(ContainerMeterMap.unassigned_at.is_(None))
            .first()
        )
        if not container_map:
            return None

        # Find active trip with this container
        trip_container = (
            self.db.query(TripContainerMap)
            .filter(TripContainerMap.container_id == container_map.container_id)
            .first()
        )

        if trip_container:
            trip = self.db.query(Trip).filter(
                Trip.id == trip_container.trip_id,
                Trip.status.in_(["STARTED", "IN_TRANSIT"])
            ).first()
            if trip:
                return trip

        # Also try via truck assignment
        truck_map = (
            self.db.query(TruckContainerMap)
            .filter(TruckContainerMap.container_id == container_map.container_id)
            .filter(TruckContainerMap.unassigned_at.is_(None))
            .first()
        )
        if truck_map:
            trip = self.db.query(Trip).filter(
                Trip.truck_id == truck_map.truck_id,
                Trip.status.in_(["STARTED", "IN_TRANSIT"])
            ).first()
            if trip:
                return trip

        return None

    def _match_checkpoint(self, trip: Trip, event: MeterEvent) -> Optional[TripCheckpoint]:
        """
        Try to match the scan event to a pending checkpoint.
        Matching strategies:
        1. Exact location_id match (if event has location_id)
        2. GPS proximity to checkpoint location (if event has lat/lon)
        """
        checkpoints = (
            self.db.query(TripCheckpoint)
            .filter(TripCheckpoint.trip_id == trip.id)
            .filter(TripCheckpoint.status == "PENDING")
            .order_by(TripCheckpoint.sequence)
            .all()
        )

        if not checkpoints:
            return None

        # Strategy 1: Exact location_id match
        if event.location_id:
            for cp in checkpoints:
                if cp.location_id == event.location_id:
                    self._mark_checkpoint_reached(cp, event)
                    return cp

        # Strategy 2: GPS proximity match
        if event.latitude and event.longitude:
            for cp in checkpoints:
                if cp.location_id:
                    location = self.db.query(Location).filter(Location.id == cp.location_id).first()
                    if location and location.lat and location.lon:
                        dist = haversine_distance(
                            event.latitude, event.longitude,
                            location.lat, location.lon
                        )
                        if dist <= CHECKPOINT_PROXIMITY_KM:
                            self._mark_checkpoint_reached(cp, event)
                            return cp

        return None

    def _mark_checkpoint_reached(self, checkpoint: TripCheckpoint, event: MeterEvent):
        """Mark a checkpoint as REACHED."""
        checkpoint.status = "REACHED"
        checkpoint.reached_at = datetime.utcnow()
        checkpoint.reached_by_user_id = event.user_id
        checkpoint.event_id = event.id

        # Update trip's current_location
        trip = checkpoint.trip
        if checkpoint.location_id:
            trip.current_location_id = checkpoint.location_id

    def _update_trip_status(self, trip: Trip, reached_checkpoint: TripCheckpoint) -> Optional[str]:
        """
        Update trip status based on checkpoint reached.
        - START checkpoint reached → IN_TRANSIT
        - END checkpoint reached → COMPLETED
        - WAYPOINT reached → stays IN_TRANSIT (just updates current location)
        """
        new_status = None

        if reached_checkpoint.checkpoint_type == "START":
            if trip.status == "STARTED":
                trip.status = "IN_TRANSIT"
                trip.started_at = trip.started_at or datetime.utcnow()
                new_status = "IN_TRANSIT"

        elif reached_checkpoint.checkpoint_type == "END":
            trip.status = "COMPLETED"
            trip.ended_at = datetime.utcnow()
            new_status = "COMPLETED"

            # Free up the truck
            if trip.truck_id:
                from models import Truck
                truck = self.db.query(Truck).filter(Truck.id == trip.truck_id).first()
                if truck:
                    truck.status = "available"

        elif reached_checkpoint.checkpoint_type == "WAYPOINT":
            # Keep IN_TRANSIT, just location update
            if trip.status == "STARTED":
                trip.status = "IN_TRANSIT"
                new_status = "IN_TRANSIT"

        return new_status

    def _check_off_route(self, trip: Trip, event: MeterEvent) -> Optional[str]:
        """Check if a scan happened at a location not on the trip route."""
        # Get all checkpoint location IDs for this trip
        checkpoint_location_ids = set()
        checkpoints = (
            self.db.query(TripCheckpoint)
            .filter(TripCheckpoint.trip_id == trip.id)
            .all()
        )
        for cp in checkpoints:
            if cp.location_id:
                checkpoint_location_ids.add(cp.location_id)

        # Also include start/end directly
        if trip.start_location_id:
            checkpoint_location_ids.add(trip.start_location_id)
        if trip.end_location_id:
            checkpoint_location_ids.add(trip.end_location_id)

        if event.location_id and event.location_id not in checkpoint_location_ids:
            # Off-route scan!
            location = self.db.query(Location).filter(Location.id == event.location_id).first()
            loc_name = location.name if location else "Unknown"

            # Create alert
            alert = Alert(
                id=generate_uuid(),
                alert_type="OFF_ROUTE_SCAN",
                severity="warning",
                trip_id=trip.id,
                meter_id=event.meter_id,
                message=f"Scan at '{loc_name}' is not on the planned route for trip {trip.trip_code}"
            )
            self.db.add(alert)
            return f"Off-route scan at {loc_name}"

        return None

    def _check_skipped_checkpoints(self, trip: Trip) -> List[str]:
        """
        If a later checkpoint is reached while earlier ones are still PENDING,
        mark the earlier ones as SKIPPED and generate alerts.
        """
        alerts = []
        checkpoints = (
            self.db.query(TripCheckpoint)
            .filter(TripCheckpoint.trip_id == trip.id)
            .order_by(TripCheckpoint.sequence)
            .all()
        )

        last_reached_seq = -1
        for cp in checkpoints:
            if cp.status == "REACHED":
                last_reached_seq = cp.sequence

        for cp in checkpoints:
            if cp.status == "PENDING" and cp.sequence < last_reached_seq:
                cp.status = "SKIPPED"
                loc_name = cp.location.name if cp.location else f"Checkpoint #{int(cp.sequence)}"

                alert = Alert(
                    id=generate_uuid(),
                    alert_type="CHECKPOINT_SKIPPED",
                    severity="warning",
                    trip_id=trip.id,
                    message=f"Checkpoint '{loc_name}' was skipped on trip {trip.trip_code}"
                )
                self.db.add(alert)
                alerts.append(f"Skipped checkpoint: {loc_name}")

        return alerts


def create_trip_checkpoints(db: Session, trip: Trip):
    """
    Auto-create checkpoints when a trip is started.
    Sequence: start(0) → waypoints(1..N) → end(N+1)
    """
    # Delete existing checkpoints for this trip (in case of re-start)
    db.query(TripCheckpoint).filter(TripCheckpoint.trip_id == trip.id).delete()

    seq = 0

    # Start checkpoint
    start_cp = TripCheckpoint(
        id=generate_uuid(),
        trip_id=trip.id,
        location_id=trip.start_location_id,
        sequence=seq,
        checkpoint_type="START",
        status="PENDING"
    )
    db.add(start_cp)
    seq += 1

    # Waypoint checkpoints from planned_route JSON
    if trip.planned_route and isinstance(trip.planned_route, list):
        for loc_id in trip.planned_route:
            wp_cp = TripCheckpoint(
                id=generate_uuid(),
                trip_id=trip.id,
                location_id=loc_id,
                sequence=seq,
                checkpoint_type="WAYPOINT",
                status="PENDING"
            )
            db.add(wp_cp)
            seq += 1

    # End checkpoint
    end_cp = TripCheckpoint(
        id=generate_uuid(),
        trip_id=trip.id,
        location_id=trip.end_location_id,
        sequence=seq,
        checkpoint_type="END",
        status="PENDING"
    )
    db.add(end_cp)

    db.flush()
    return seq + 1  # total checkpoints created


def process_scan_event(db: Session, event: MeterEvent) -> dict:
    """Convenience function: process a scan event through the automation engine."""
    engine = AutomationEngine(db)
    return engine.process_event(event)


# ==================== CONTAINER SCAN AUTOMATION ====================

def process_container_scan(db: Session, container, location_id: str, lat: float, lon: float, user) -> dict:
    """
    Process a container QR scan at a checkpoint.
    1. Find the active trip for this container
    2. Match scan location to a pending checkpoint
    3. Create a ContainerScan record
    4. Update checkpoint status
    5. Transition trip status
    """
    result = {
        "trip_id": None,
        "trip_code": None,
        "checkpoint_reached": None,
        "checkpoint_type": None,
        "trip_status_changed": None,
        "container_scan_id": None,
        "total_meters": 0,
        "verified_meters": 0,
        "alerts_generated": [],
        "message": "No active trip found for this container",
        "already_scanned": False
    }

    # Step 1: Find active trip for this container
    trip = _find_active_trip_for_container(db, container)

    # Count meters in this container (needed for both trip and no-trip cases)
    meter_count = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.container_id == container.id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .count()
    )

    if not trip:
        # Still create a ContainerScan so meter verification works without a trip
        container_scan = ContainerScan(
            id=generate_uuid(),
            trip_id=None,
            checkpoint_id=None,
            container_id=container.id,
            location_id=location_id,
            scanned_by_user_id=user.id if user else None,
            status="SCANNED",
            total_meters=meter_count,
            verified_meters=0
        )
        db.add(container_scan)
        db.flush()
        result["container_scan_id"] = container_scan.id
        result["total_meters"] = meter_count
        result["message"] = f"Container {container.container_code} scanned (no active trip linked)"
        return result

    result["trip_id"] = trip.id
    result["trip_code"] = trip.trip_code

    # Step 2: Match location to checkpoint
    checkpoint = _match_checkpoint_for_location(db, trip, location_id, lat, lon)

    # Check for duplicate: same container at same checkpoint already scanned
    if checkpoint:
        existing_scan = (
            db.query(ContainerScan)
            .filter(ContainerScan.trip_id == trip.id)
            .filter(ContainerScan.container_id == container.id)
            .filter(ContainerScan.checkpoint_id == checkpoint.id)
            .first()
        )
        if existing_scan:
            loc_name = None
            if checkpoint.location_id:
                loc = db.query(Location).filter(Location.id == checkpoint.location_id).first()
                loc_name = loc.name if loc else None
            result["trip_id"] = trip.id
            result["trip_code"] = trip.trip_code
            result["checkpoint_reached"] = loc_name or f"Checkpoint #{int(checkpoint.sequence)}"
            result["checkpoint_type"] = checkpoint.checkpoint_type
            result["container_scan_id"] = existing_scan.id
            result["total_meters"] = existing_scan.total_meters
            result["verified_meters"] = existing_scan.verified_meters
            result["message"] = f"Container {container.container_code} already scanned at {result['checkpoint_reached']}"
            result["already_scanned"] = True
            return result

    # Step 3: Create ContainerScan record
    # Resolve location_id from checkpoint if not provided
    scan_location_id = location_id
    if not scan_location_id and checkpoint and checkpoint.location_id:
        scan_location_id = checkpoint.location_id
    
    container_scan = ContainerScan(
        id=generate_uuid(),
        trip_id=trip.id,
        checkpoint_id=checkpoint.id if checkpoint else None,
        container_id=container.id,
        location_id=scan_location_id,
        scanned_by_user_id=user.id if user else None,
        status="SCANNED",
        total_meters=meter_count,
        verified_meters=0
    )
    db.add(container_scan)
    db.flush()  # Make scan visible for subsequent queries (autoflush=False)
    result["container_scan_id"] = container_scan.id
    result["total_meters"] = meter_count

    if checkpoint:
        # Only mark reached if still PENDING
        if checkpoint.status == "PENDING":
            # Step 4: Mark checkpoint REACHED
            checkpoint.status = "REACHED"
            checkpoint.reached_at = datetime.utcnow()
            checkpoint.reached_by_user_id = user.id if user else None

            # Update trip current location
            if checkpoint.location_id:
                trip.current_location_id = checkpoint.location_id

        loc_name = None
        if checkpoint.location_id:
            loc = db.query(Location).filter(Location.id == checkpoint.location_id).first()
            loc_name = loc.name if loc else None

        result["checkpoint_reached"] = loc_name or f"Checkpoint #{int(checkpoint.sequence)}"
        result["checkpoint_type"] = checkpoint.checkpoint_type
        result["message"] = f"Container {container.container_code} scanned at {result['checkpoint_reached']}"

        # Step 5: Transition trip status (only if checkpoint was PENDING)
        if checkpoint.status == "REACHED":
            new_status = None
            if checkpoint.checkpoint_type == "START" and trip.status in ("STARTED",):
                trip.status = "IN_TRANSIT"
                new_status = "IN_TRANSIT"
            elif checkpoint.checkpoint_type == "END":
                # Only complete trip when ALL containers have been scanned at this END checkpoint
                total_trip_containers = db.query(TripContainerMap).filter(
                    TripContainerMap.trip_id == trip.id
                ).count()
                containers_scanned_at_end = (
                    db.query(ContainerScan.container_id)
                    .filter(ContainerScan.trip_id == trip.id)
                    .filter(ContainerScan.checkpoint_id == checkpoint.id)
                    .distinct()
                    .count()
                )
                # Current scan adds 1 more (already committed above)
                if containers_scanned_at_end >= total_trip_containers:
                    trip.status = "COMPLETED"
                    trip.ended_at = datetime.utcnow()
                    new_status = "COMPLETED"
                    if trip.truck_id:
                        from models import Truck
                        truck = db.query(Truck).filter(Truck.id == trip.truck_id).first()
                        if truck:
                            truck.status = "available"
            elif checkpoint.checkpoint_type == "WAYPOINT" and trip.status == "STARTED":
                trip.status = "IN_TRANSIT"
                new_status = "IN_TRANSIT"

            if new_status:
                result["trip_status_changed"] = new_status
                result["message"] += f" | Trip → {new_status}"

            # Step 6: Check for skipped checkpoints
            all_cps = (
                db.query(TripCheckpoint)
                .filter(TripCheckpoint.trip_id == trip.id)
                .order_by(TripCheckpoint.sequence)
                .all()
            )
            for cp in all_cps:
                if cp.status == "PENDING" and cp.sequence < checkpoint.sequence:
                    cp.status = "SKIPPED"
                    skip_loc = db.query(Location).filter(Location.id == cp.location_id).first() if cp.location_id else None
                    skip_name = skip_loc.name if skip_loc else f"Checkpoint #{int(cp.sequence)}"
                    alert = Alert(
                        id=generate_uuid(),
                        alert_type="CHECKPOINT_SKIPPED",
                        severity="warning",
                        trip_id=trip.id,
                        message=f"Checkpoint '{skip_name}' was skipped on trip {trip.trip_code}"
                    )
                    db.add(alert)
                    result["alerts_generated"].append(f"Skipped checkpoint: {skip_name}")
    else:
        result["message"] = f"Container {container.container_code} scanned (no matching checkpoint at this location)"

    if meter_count > 0:
        result["message"] += f" | {meter_count} meters to verify"

    # Create CHECKPOINT_SCAN MeterEvent for each meter in this container
    # Use checkpoint's location_id if we matched a checkpoint, otherwise use the passed location_id
    resolved_location_id = None
    if checkpoint and checkpoint.location_id:
        resolved_location_id = checkpoint.location_id
    elif location_id:
        resolved_location_id = location_id

    meter_assignments = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.container_id == container.id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .all()
    )
    for ma in meter_assignments:
        event = MeterEvent(
            id=generate_uuid(),
            meter_id=ma.meter_id,
            event_type="CHECKPOINT_SCAN",
            user_id=user.id if user else None,
            user_role=user.role if user else None,
            latitude=lat,
            longitude=lon,
            location_id=resolved_location_id,
            trip_id=trip.id,
            container_id_snapshot=container.id,
            truck_id_snapshot=trip.truck_id,
            notes=f"Container {container.container_code} scanned at checkpoint"
        )
        db.add(event)

    db.commit()
    return result


def process_meter_verification(db: Session, container_scan_id: str, meter, user, notes: str = None) -> dict:
    """
    Verify a meter is present in a container at a checkpoint.
    Called when operator scans individual meter QR after scanning the container.
    """
    container_scan = db.query(ContainerScan).filter(ContainerScan.id == container_scan_id).first()
    if not container_scan:
        return {"error": "Container scan not found"}

    # Check meter is actually assigned to this container
    assignment = (
        db.query(ContainerMeterMap)
        .filter(ContainerMeterMap.container_id == container_scan.container_id)
        .filter(ContainerMeterMap.meter_id == meter.id)
        .filter(ContainerMeterMap.unassigned_at.is_(None))
        .first()
    )

    if not assignment:
        # Meter NOT assigned to this container — flag it
        alert = Alert(
            id=generate_uuid(),
            alert_type="METER_WRONG_CONTAINER",
            severity="critical",
            trip_id=container_scan.trip_id,
            meter_id=meter.id,
            container_id=container_scan.container_id,
            message=f"Meter {meter.meter_id} scanned in container but is not assigned to it"
        )
        db.add(alert)
        db.commit()
        return {
            "status": "WRONG_CONTAINER",
            "meter_id": meter.meter_id,
            "message": f"Meter {meter.meter_id} is NOT assigned to this container!",
            "alert": True
        }

    # Check if already verified in this scan
    existing = (
        db.query(MeterVerification)
        .filter(MeterVerification.container_scan_id == container_scan_id)
        .filter(MeterVerification.meter_id == meter.id)
        .first()
    )
    if existing:
        return {
            "status": "ALREADY_VERIFIED",
            "meter_id": meter.meter_id,
            "message": f"Meter {meter.meter_id} already verified",
            "verification_id": existing.id
        }

    # Create verification record
    verification = MeterVerification(
        id=generate_uuid(),
        container_scan_id=container_scan_id,
        meter_id=meter.id,
        verified_by_user_id=user.id if user else None,
        status="PRESENT",
        notes=notes
    )
    db.add(verification)

    # Update container scan counts
    container_scan.verified_meters = (container_scan.verified_meters or 0) + 1
    if container_scan.verified_meters >= container_scan.total_meters:
        container_scan.status = "VERIFIED"
    else:
        container_scan.status = "PARTIAL"

    # Create METER_VERIFIED MeterEvent
    # Resolve location from checkpoint if available
    resolved_loc_id = container_scan.location_id
    if not resolved_loc_id and container_scan.checkpoint_id:
        cp = db.query(TripCheckpoint).filter(TripCheckpoint.id == container_scan.checkpoint_id).first()
        if cp:
            resolved_loc_id = cp.location_id

    event = MeterEvent(
        id=generate_uuid(),
        meter_id=meter.id,
        event_type="METER_VERIFIED",
        user_id=user.id if user else None,
        user_role=user.role if user else None,
        location_id=resolved_loc_id,
        trip_id=container_scan.trip_id,
        container_id_snapshot=container_scan.container_id,
        notes=f"Meter {meter.meter_id} verified in container ({int(container_scan.verified_meters)}/{int(container_scan.total_meters)})"
    )
    db.add(event)

    db.commit()

    return {
        "status": "PRESENT",
        "meter_id": meter.meter_id,
        "verification_id": verification.id,
        "verified_count": int(container_scan.verified_meters),
        "total_count": int(container_scan.total_meters),
        "container_status": container_scan.status,
        "message": f"Meter {meter.meter_id} verified ({int(container_scan.verified_meters)}/{int(container_scan.total_meters)})"
    }


def _find_active_trip_for_container(db: Session, container) -> Optional[Trip]:
    """Find an active trip that has this container assigned."""
    # Direct trip-container assignment
    trip_map = (
        db.query(TripContainerMap)
        .filter(TripContainerMap.container_id == container.id)
        .all()
    )
    for tm in trip_map:
        trip = db.query(Trip).filter(
            Trip.id == tm.trip_id,
            Trip.status.in_(["STARTED", "IN_TRANSIT"])
        ).first()
        if trip:
            return trip

    # Via truck assignment
    truck_map = (
        db.query(TruckContainerMap)
        .filter(TruckContainerMap.container_id == container.id)
        .filter(TruckContainerMap.unassigned_at.is_(None))
        .first()
    )
    if truck_map:
        trip = db.query(Trip).filter(
            Trip.truck_id == truck_map.truck_id,
            Trip.status.in_(["STARTED", "IN_TRANSIT"])
        ).first()
        if trip:
            return trip

    return None


def _match_checkpoint_for_location(db: Session, trip: Trip, location_id: str, lat: float, lon: float) -> Optional[TripCheckpoint]:
    """
    Match scan location to a checkpoint.
    First tries PENDING checkpoints (to progress the trip),
    then falls back to already REACHED ones (for additional container scans at same stop).
    If no GPS/location match found, falls back to next PENDING checkpoint in sequence (demo-friendly).
    """
    # Try PENDING first (progresses trip)
    for status_filter in ["PENDING", "REACHED"]:
        checkpoints = (
            db.query(TripCheckpoint)
            .filter(TripCheckpoint.trip_id == trip.id)
            .filter(TripCheckpoint.status == status_filter)
            .order_by(TripCheckpoint.sequence)
            .all()
        )

        if not checkpoints:
            continue

        # Strategy 1: Exact location_id match
        if location_id:
            for cp in checkpoints:
                if cp.location_id == location_id:
                    return cp

        # Strategy 2: GPS proximity (with sorted by distance)
        if lat and lon:
            best_cp = None
            best_dist = float('inf')
            for cp in checkpoints:
                if cp.location_id:
                    location = db.query(Location).filter(Location.id == cp.location_id).first()
                    if location and location.lat and location.lon:
                        dist = haversine_distance(lat, lon, location.lat, location.lon)
                        if dist <= CHECKPOINT_PROXIMITY_KM and dist < best_dist:
                            best_dist = dist
                            best_cp = cp
            if best_cp:
                return best_cp

    # Strategy 3: Fallback — next PENDING checkpoint in sequence (demo-friendly)
    # This ensures trips progress even when scanning from a different physical location
    next_pending = (
        db.query(TripCheckpoint)
        .filter(TripCheckpoint.trip_id == trip.id)
        .filter(TripCheckpoint.status == "PENDING")
        .order_by(TripCheckpoint.sequence)
        .first()
    )
    return next_pending
