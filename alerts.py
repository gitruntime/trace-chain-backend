from datetime import datetime, timedelta
from typing import List
from sqlalchemy.orm import Session
from sqlalchemy import func
from models import Alert, Meter, MeterEvent, Container, ContainerMeterMap, TruckContainerMap
from utils import haversine_distance


def generate_uuid():
    import uuid
    return str(uuid.uuid4())


class AlertEngine:
    """Alert detection and generation engine."""
    
    # Alert types
    MISSING_COMMISSION = "missing_commission"
    UNASSIGNED_TRANSIT = "unassigned_transit"
    EMPTY_CONTAINER_ON_TRUCK = "empty_container_on_truck"
    DUPLICATE_LOCATION = "duplicate_location"
    ORPHAN_CONTAINER = "orphan_container"
    
    def __init__(self, db: Session):
        self.db = db
    
    def run_all_checks(self) -> List[Alert]:
        """Run all alert checks and return new alerts."""
        alerts = []
        alerts.extend(self.check_missing_commissioning())
        alerts.extend(self.check_unassigned_transit())
        alerts.extend(self.check_empty_container_on_truck())
        alerts.extend(self.check_duplicate_locations())
        alerts.extend(self.check_orphan_containers())
        return alerts
    
    def check_missing_commissioning(self, hours: int = 48) -> List[Alert]:
        """
        Check for meters that have SITE_SCAN but no COMMISSIONED event after X hours.
        """
        alerts = []
        cutoff = datetime.utcnow() - timedelta(hours=hours)
        
        # Get meters with SITE_SCAN events
        site_scans = (
            self.db.query(MeterEvent)
            .filter(MeterEvent.event_type == "SITE_SCAN")
            .filter(MeterEvent.created_at < cutoff)
            .all()
        )
        
        for scan in site_scans:
            # Check if there's a COMMISSIONED event after the scan
            commissioned = (
                self.db.query(MeterEvent)
                .filter(MeterEvent.meter_id == scan.meter_id)
                .filter(MeterEvent.event_type == "COMMISSIONED")
                .filter(MeterEvent.created_at > scan.created_at)
                .first()
            )
            
            if not commissioned:
                # Check if alert already exists
                existing = (
                    self.db.query(Alert)
                    .filter(Alert.meter_id == scan.meter_id)
                    .filter(Alert.alert_type == self.MISSING_COMMISSION)
                    .filter(Alert.resolved == "false")
                    .first()
                )
                
                if not existing:
                    alert = Alert(
                        id=generate_uuid(),
                        alert_type=self.MISSING_COMMISSION,
                        severity="warning",
                        meter_id=scan.meter_id,
                        message=f"Meter has SITE_SCAN but no COMMISSIONED event after {hours} hours"
                    )
                    self.db.add(alert)
                    alerts.append(alert)
        
        self.db.commit()
        return alerts
    
    def check_unassigned_transit(self) -> List[Alert]:
        """
        Check for meters scanned in transit but not assigned to any container.
        """
        alerts = []
        
        # Get recent transit events
        transit_events = (
            self.db.query(MeterEvent)
            .filter(MeterEvent.event_type.in_(["FIELDSTORE_IN", "TRANSIT_SCAN"]))
            .order_by(MeterEvent.created_at.desc())
            .limit(100)
            .all()
        )
        
        for event in transit_events:
            # Check if meter is assigned to a container
            assignment = (
                self.db.query(ContainerMeterMap)
                .filter(ContainerMeterMap.meter_id == event.meter_id)
                .filter(ContainerMeterMap.unassigned_at.is_(None))
                .first()
            )
            
            if not assignment:
                # Check if alert exists
                existing = (
                    self.db.query(Alert)
                    .filter(Alert.meter_id == event.meter_id)
                    .filter(Alert.alert_type == self.UNASSIGNED_TRANSIT)
                    .filter(Alert.resolved == "false")
                    .first()
                )
                
                if not existing:
                    alert = Alert(
                        id=generate_uuid(),
                        alert_type=self.UNASSIGNED_TRANSIT,
                        severity="warning",
                        meter_id=event.meter_id,
                        message="Meter scanned in transit but not assigned to any container"
                    )
                    self.db.add(alert)
                    alerts.append(alert)
        
        self.db.commit()
        return alerts
    
    def check_empty_container_on_truck(self) -> List[Alert]:
        """
        Check for empty containers still assigned to trucks.
        """
        alerts = []
        
        # Get all truck-container assignments
        truck_containers = (
            self.db.query(TruckContainerMap)
            .filter(TruckContainerMap.unassigned_at.is_(None))
            .all()
        )
        
        for tc in truck_containers:
            # Count meters in container
            meter_count = (
                self.db.query(ContainerMeterMap)
                .filter(ContainerMeterMap.container_id == tc.container_id)
                .filter(ContainerMeterMap.unassigned_at.is_(None))
                .count()
            )
            
            if meter_count == 0:
                # Check if alert exists
                existing = (
                    self.db.query(Alert)
                    .filter(Alert.alert_type == self.EMPTY_CONTAINER_ON_TRUCK)
                    .filter(Alert.message.contains(tc.container_id))
                    .filter(Alert.resolved == "false")
                    .first()
                )
                
                if not existing:
                    alert = Alert(
                        id=generate_uuid(),
                        alert_type=self.EMPTY_CONTAINER_ON_TRUCK,
                        severity="info",
                        message=f"Empty container {tc.container_id} still assigned to truck {tc.truck_id}"
                    )
                    self.db.add(alert)
                    alerts.append(alert)
        
        self.db.commit()
        return alerts
    
    def check_duplicate_locations(self, time_window_hours: float = 1, distance_threshold_km: float = 50) -> List[Alert]:
        """
        Check for same meter scanned at distant locations in short time.
        Uses haversine formula for accurate distance calculation.
        Triggers when distance > threshold AND time difference < window.
        """
        alerts = []
        cutoff = datetime.utcnow() - timedelta(hours=time_window_hours * 2)
        
        # Get recent events with location
        events = (
            self.db.query(MeterEvent)
            .filter(MeterEvent.created_at >= cutoff)
            .filter(MeterEvent.latitude.isnot(None))
            .filter(MeterEvent.longitude.isnot(None))
            .order_by(MeterEvent.meter_id, MeterEvent.created_at)
            .all()
        )
        
        # Group by meter_id
        meter_events = {}
        for event in events:
            if event.meter_id not in meter_events:
                meter_events[event.meter_id] = []
            meter_events[event.meter_id].append(event)
        
        for meter_id, events_list in meter_events.items():
            if len(events_list) < 2:
                continue
            
            for i in range(1, len(events_list)):
                prev = events_list[i - 1]
                curr = events_list[i]
                
                # Calculate time difference in hours
                time_diff = abs((curr.created_at - prev.created_at).total_seconds() / 3600)
                
                # Only check if within time window
                if time_diff >= time_window_hours:
                    continue
                
                # Calculate distance using haversine
                distance = haversine_distance(
                    prev.latitude, prev.longitude,
                    curr.latitude, curr.longitude
                )
                
                # Alert if distance > threshold AND time < window
                if distance > distance_threshold_km:
                    existing = (
                        self.db.query(Alert)
                        .filter(Alert.meter_id == meter_id)
                        .filter(Alert.alert_type == self.DUPLICATE_LOCATION)
                        .filter(Alert.resolved == "false")
                        .first()
                    )
                    
                    if not existing:
                        alert = Alert(
                            id=generate_uuid(),
                            alert_type=self.DUPLICATE_LOCATION,
                            severity="critical",
                            meter_id=meter_id,
                            message=f"Meter scanned {distance:.1f}km apart within {time_diff:.1f} hours"
                        )
                        self.db.add(alert)
                        alerts.append(alert)
        
        self.db.commit()
        return alerts
    
    def check_orphan_containers(self) -> List[Alert]:
        """
        Check for containers with meters that are not assigned to any truck
        but have transit-related events.
        """
        alerts = []
        
        # Get all containers with meters
        containers_with_meters = (
            self.db.query(ContainerMeterMap.container_id)
            .filter(ContainerMeterMap.unassigned_at.is_(None))
            .distinct()
            .all()
        )
        
        for (container_id,) in containers_with_meters:
            # Check if container is assigned to a truck
            truck_assignment = (
                self.db.query(TruckContainerMap)
                .filter(TruckContainerMap.container_id == container_id)
                .filter(TruckContainerMap.unassigned_at.is_(None))
                .first()
            )
            
            if truck_assignment:
                continue  # Container is assigned to a truck
            
            # Check if any meters in this container have transit events
            meter_ids = (
                self.db.query(ContainerMeterMap.meter_id)
                .filter(ContainerMeterMap.container_id == container_id)
                .filter(ContainerMeterMap.unassigned_at.is_(None))
                .all()
            )
            
            transit_events = (
                self.db.query(MeterEvent)
                .filter(MeterEvent.meter_id.in_([m[0] for m in meter_ids]))
                .filter(MeterEvent.event_type.in_([
                    "WAREHOUSE_OUT", "LOADED", "TRANSIT_SCAN", "FIELDSTORE_IN"
                ]))
                .first()
            )
            
            if transit_events:
                # Check if alert exists
                existing = (
                    self.db.query(Alert)
                    .filter(Alert.container_id == container_id)
                    .filter(Alert.alert_type == self.ORPHAN_CONTAINER)
                    .filter(Alert.resolved == "false")
                    .first()
                )
                
                if not existing:
                    alert = Alert(
                        id=generate_uuid(),
                        alert_type=self.ORPHAN_CONTAINER,
                        severity="warning",
                        container_id=container_id,
                        message=f"Container has meters with transit events but is not assigned to any truck"
                    )
                    self.db.add(alert)
                    alerts.append(alert)
        
        self.db.commit()
        return alerts


def run_alert_checks(db: Session) -> List[Alert]:
    """Convenience function to run all alert checks."""
    engine = AlertEngine(db)
    return engine.run_all_checks()
