import uuid
from datetime import datetime
from sqlalchemy import Column, String, Float, DateTime, ForeignKey, Text, Index, Boolean, JSON, Integer
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from db import Base


def generate_uuid():
    return str(uuid.uuid4())



class User(Base):
    
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    username = Column(String(100), unique=True, nullable=False, index=True)
    email = Column(String(255), nullable=True)
    full_name = Column(String(255), nullable=True)
    password_hash = Column(String(255), nullable=False)
    # Roles: super_admin, factory_operator, warehouse_operator,
    #        checkpoint_operator, field_store_manager, field_technician, auditor
    role = Column(String(30), nullable=False, default="factory_operator")
    is_active = Column(Boolean, default=True)
    # Granular permissions (JSON): e.g. {"can_pack":true, "can_dispatch":true, "can_scan":true}
    permissions = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    events = relationship("MeterEvent", back_populates="user")
    location_assignments = relationship("UserLocationMap", back_populates="user", lazy="joined")


class UserLocationMap(Base):
    
    __tablename__ = "user_location_map"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    location_id = Column(String(36), ForeignKey("locations.id", ondelete="CASCADE"), nullable=False, index=True)
    assigned_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="location_assignments")
    location = relationship("Location", back_populates="user_assignments")

    __table_args__ = (
        Index("ix_user_location_unique", "user_id", "location_id", unique=True),
    )



class Location(Base):
    
    __tablename__ = "locations"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    name = Column(String(200), nullable=False, index=True)
    location_type = Column(String(30), nullable=False)
    address = Column(Text, nullable=True)
    lat = Column(Float, nullable=True)
    lon = Column(Float, nullable=True)
    active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    meters_origin = relationship("Meter", back_populates="origin_location", foreign_keys="Meter.origin_location_id")
    trips_start = relationship("Trip", back_populates="start_location", foreign_keys="Trip.start_location_id")
    trips_end = relationship("Trip", back_populates="end_location", foreign_keys="Trip.end_location_id")
    user_assignments = relationship("UserLocationMap", back_populates="location")



class Meter(Base):
    
    __tablename__ = "meters"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    meter_id = Column(String(50), unique=True, nullable=False, index=True)
    qr_payload = Column(Text, nullable=True)
    qr_signature = Column(String(128), nullable=True)
    # MANUFACTURED -> PACKED -> CONTAINERIZED -> IN_TRANSIT -> DELIVERED -> INSTALLED -> COMMISSIONED
    status = Column(String(30), default="manufactured")
    batch_id = Column(String(50), nullable=True)
    model_number = Column(String(100), nullable=True)
    manufacturer = Column(String(200), nullable=True)
    origin_location_id = Column(String(36), ForeignKey("locations.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    origin_location = relationship("Location", back_populates="meters_origin", foreign_keys=[origin_location_id])
    container_assignments = relationship("ContainerMeterMap", back_populates="meter")
    meter_box = relationship("MeterBox", back_populates="meter", uselist=False)
    events = relationship("MeterEvent", back_populates="meter")



class MeterBox(Base):
    """
    Meter Box — 1:1 wrapping around a meter.
    QR generated during packing at the factory.
    Hierarchy: Meter -> MeterBox -> Container -> Truck -> Trip
    """
    __tablename__ = "meter_boxes"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    box_code = Column(String(50), unique=True, nullable=False, index=True)
    qr_payload = Column(Text, nullable=True)
    qr_signature = Column(String(128), nullable=True)
    meter_id = Column(String(36), ForeignKey("meters.id", ondelete="CASCADE"), unique=True, nullable=False)
    packed_by_user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    packed_at = Column(DateTime(timezone=True), server_default=func.now())
    # PACKED -> CONTAINERIZED -> IN_TRANSIT -> DELIVERED -> OPENED -> INSTALLED
    status = Column(String(30), default="packed")
    batch_id = Column(String(50), nullable=True)
    location_id = Column(String(36), ForeignKey("locations.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    meter = relationship("Meter", back_populates="meter_box")
    packed_by = relationship("User")
    location = relationship("Location")
    container_assignments = relationship("ContainerBoxMap", back_populates="meter_box")

    __table_args__ = (
        Index("ix_meter_box_status", "status"),
    )



class Container(Base):
    
    __tablename__ = "containers"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    container_code = Column(String(50), unique=True, nullable=False, index=True)
    qr_code = Column(String(255), nullable=True)
    capacity = Column(String(50), nullable=True)
    status = Column(String(30), default="empty")
    location_id = Column(String(36), ForeignKey("locations.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Keep old meter_assignments for backward compat
    meter_assignments = relationship("ContainerMeterMap", back_populates="container")
    # New: box-level assignments
    box_assignments = relationship("ContainerBoxMap", back_populates="container")
    truck_assignments = relationship("TruckContainerMap", back_populates="container")
    trip_assignments = relationship("TripContainerMap", back_populates="container")
    seals = relationship("ContainerSeal", back_populates="container")
    current_location = relationship("Location")


class ContainerMeterMap(Base):
    """Assignment of meters to containers (legacy, kept for backward compat)."""
    __tablename__ = "container_meter_map"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    container_id = Column(String(36), ForeignKey("containers.id", ondelete="CASCADE"), nullable=False)
    meter_id = Column(String(36), ForeignKey("meters.id", ondelete="CASCADE"), nullable=False)
    assigned_at = Column(DateTime(timezone=True), server_default=func.now())
    unassigned_at = Column(DateTime(timezone=True), nullable=True)

    container = relationship("Container", back_populates="meter_assignments")
    meter = relationship("Meter", back_populates="container_assignments")

    __table_args__ = (
        Index("ix_container_meter_active", "container_id", "meter_id"),
    )


class ContainerBoxMap(Base):
    
    __tablename__ = "container_box_map"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    container_id = Column(String(36), ForeignKey("containers.id", ondelete="CASCADE"), nullable=False)
    meter_box_id = Column(String(36), ForeignKey("meter_boxes.id", ondelete="CASCADE"), nullable=False)
    loaded_by_user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    loaded_at = Column(DateTime(timezone=True), server_default=func.now())
    unloaded_at = Column(DateTime(timezone=True), nullable=True)

    container = relationship("Container", back_populates="box_assignments")
    meter_box = relationship("MeterBox", back_populates="container_assignments")
    loaded_by = relationship("User")

    __table_args__ = (
        Index("ix_container_box_active", "container_id", "meter_box_id"),
    )



class ContainerSeal(Base):
    """
    Tamper-evident seal on a container.
    seal_hash = HMAC of all box QR signatures inside the container.
    Breaking a seal is recorded with who/when.
    """
    __tablename__ = "container_seals"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    container_id = Column(String(36), ForeignKey("containers.id", ondelete="CASCADE"), nullable=False, index=True)
    seal_number = Column(String(100), unique=True, nullable=False)
    seal_hash = Column(String(128), nullable=False)  # HMAC of all box QRs
    sealed_by_user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    sealed_at = Column(DateTime(timezone=True), server_default=func.now())
    # SEALED -> VERIFIED -> BROKEN -> TAMPERED
    status = Column(String(20), default="SEALED")
    broken_by_user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    broken_at = Column(DateTime(timezone=True), nullable=True)
    break_reason = Column(Text, nullable=True)
    verified_count = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    container = relationship("Container", back_populates="seals")
    sealed_by = relationship("User", foreign_keys=[sealed_by_user_id])
    broken_by = relationship("User", foreign_keys=[broken_by_user_id])



class Truck(Base):
    
    __tablename__ = "trucks"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    truck_code = Column(String(50), unique=True, nullable=False, index=True)
    qr_code = Column(String(255), nullable=True)
    driver_name = Column(String(200), nullable=True)
    driver_phone = Column(String(50), nullable=True)
    status = Column(String(30), default="available")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    container_assignments = relationship("TruckContainerMap", back_populates="truck")
    trips = relationship("Trip", back_populates="truck")


class TruckContainerMap(Base):
    
    __tablename__ = "truck_container_map"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    truck_id = Column(String(36), ForeignKey("trucks.id", ondelete="CASCADE"), nullable=False)
    container_id = Column(String(36), ForeignKey("containers.id", ondelete="CASCADE"), nullable=False)
    assigned_at = Column(DateTime(timezone=True), server_default=func.now())
    unassigned_at = Column(DateTime(timezone=True), nullable=True)

    truck = relationship("Truck", back_populates="container_assignments")
    container = relationship("Container", back_populates="truck_assignments")

    __table_args__ = (
        Index("ix_truck_container_active", "truck_id", "container_id"),
    )



class Trip(Base):
    """Trip/Journey model for tracking truck movements."""
    __tablename__ = "trips"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    trip_code = Column(String(50), unique=True, nullable=False, index=True)
    truck_id = Column(String(36), ForeignKey("trucks.id", ondelete="SET NULL"), nullable=True)
    start_location_id = Column(String(36), ForeignKey("locations.id", ondelete="SET NULL"), nullable=True)
    end_location_id = Column(String(36), ForeignKey("locations.id", ondelete="SET NULL"), nullable=True)
    planned_route = Column(JSON, nullable=True)
    status = Column(String(30), default="PLANNED")
    current_location_id = Column(String(36), ForeignKey("locations.id", ondelete="SET NULL"), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    truck = relationship("Truck", back_populates="trips")
    start_location = relationship("Location", back_populates="trips_start", foreign_keys=[start_location_id])
    end_location = relationship("Location", back_populates="trips_end", foreign_keys=[end_location_id])
    current_location = relationship("Location", foreign_keys=[current_location_id])
    container_assignments = relationship("TripContainerMap", back_populates="trip")
    checkpoints = relationship("TripCheckpoint", back_populates="trip", order_by="TripCheckpoint.sequence")
    events = relationship("MeterEvent", back_populates="trip")


class TripContainerMap(Base):
    
    __tablename__ = "trip_container_map"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    trip_id = Column(String(36), ForeignKey("trips.id", ondelete="CASCADE"), nullable=False)
    container_id = Column(String(36), ForeignKey("containers.id", ondelete="CASCADE"), nullable=False)
    assigned_at = Column(DateTime(timezone=True), server_default=func.now())

    trip = relationship("Trip", back_populates="container_assignments")
    container = relationship("Container", back_populates="trip_assignments")

    __table_args__ = (
        Index("ix_trip_container", "trip_id", "container_id"),
    )


class TripCheckpoint(Base):
    """Checkpoints along a trip route."""
    __tablename__ = "trip_checkpoints"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    trip_id = Column(String(36), ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True)
    location_id = Column(String(36), ForeignKey("locations.id", ondelete="SET NULL"), nullable=True)
    sequence = Column(Float, nullable=False)
    checkpoint_type = Column(String(20), nullable=False)
    status = Column(String(20), default="PENDING")
    reached_at = Column(DateTime(timezone=True), nullable=True)
    reached_by_user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    event_id = Column(String(36), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    trip = relationship("Trip", back_populates="checkpoints")
    location = relationship("Location")
    reached_by = relationship("User")

    __table_args__ = (
        Index("ix_trip_checkpoint_trip_seq", "trip_id", "sequence"),
    )



class ContainerScan(Base):
    """Records when a container is scanned at a checkpoint."""
    __tablename__ = "container_scans"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    trip_id = Column(String(36), ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True)
    checkpoint_id = Column(String(36), ForeignKey("trip_checkpoints.id", ondelete="SET NULL"), nullable=True)
    container_id = Column(String(36), ForeignKey("containers.id", ondelete="CASCADE"), nullable=False)
    location_id = Column(String(36), ForeignKey("locations.id", ondelete="SET NULL"), nullable=True)
    scanned_by_user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status = Column(String(20), default="SCANNED")
    total_meters = Column(Float, default=0)
    verified_meters = Column(Float, default=0)
    seal_verified = Column(Boolean, default=False)
    seal_id = Column(String(36), ForeignKey("container_seals.id", ondelete="SET NULL"), nullable=True)
    scanned_at = Column(DateTime(timezone=True), server_default=func.now())

    trip = relationship("Trip")
    checkpoint = relationship("TripCheckpoint")
    container = relationship("Container")
    location = relationship("Location")
    scanned_by = relationship("User")
    seal = relationship("ContainerSeal")
    meter_verifications = relationship("MeterVerification", back_populates="container_scan")

    __table_args__ = (
        Index("ix_container_scan_trip", "trip_id", "checkpoint_id", "container_id"),
    )


class MeterVerification(Base):
    """Individual meter/box QR verification within a container scan."""
    __tablename__ = "meter_verifications"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    container_scan_id = Column(String(36), ForeignKey("container_scans.id", ondelete="CASCADE"), nullable=False, index=True)
    meter_id = Column(String(36), ForeignKey("meters.id", ondelete="CASCADE"), nullable=False)
    meter_box_id = Column(String(36), ForeignKey("meter_boxes.id", ondelete="SET NULL"), nullable=True)
    verified_by_user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status = Column(String(20), default="PRESENT")  # PRESENT, MISSING, DAMAGED, TAMPERED
    notes = Column(Text, nullable=True)
    verified_at = Column(DateTime(timezone=True), server_default=func.now())

    container_scan = relationship("ContainerScan", back_populates="meter_verifications")
    meter = relationship("Meter")
    meter_box = relationship("MeterBox")
    verified_by = relationship("User")

    __table_args__ = (
        Index("ix_meter_verification_scan_meter", "container_scan_id", "meter_id"),
    )



class MeterEvent(Base):
    """Tracking events for meters across the supply chain."""
    __tablename__ = "meter_events"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    meter_id = Column(String(36), ForeignKey("meters.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String(50), nullable=False)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    user_role = Column(String(50), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    photo_url = Column(String(500), nullable=True)
    photo_type = Column(String(50), nullable=True)
    notes = Column(Text, nullable=True)
    location_id = Column(String(36), ForeignKey("locations.id", ondelete="SET NULL"), nullable=True)
    trip_id = Column(String(36), ForeignKey("trips.id", ondelete="SET NULL"), nullable=True)
    meter_box_id = Column(String(36), ForeignKey("meter_boxes.id", ondelete="SET NULL"), nullable=True)
    container_id_snapshot = Column(String(36), nullable=True)
    truck_id_snapshot = Column(String(36), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    meter = relationship("Meter", back_populates="events")
    user = relationship("User", back_populates="events")
    location = relationship("Location")
    trip = relationship("Trip", back_populates="events")


class Alert(Base):
    
    __tablename__ = "alerts"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    alert_type = Column(String(50), nullable=False)
    severity = Column(String(20), default="warning")
    meter_id = Column(String(36), ForeignKey("meters.id", ondelete="CASCADE"), nullable=True)
    container_id = Column(String(36), ForeignKey("containers.id", ondelete="CASCADE"), nullable=True)
    trip_id = Column(String(36), ForeignKey("trips.id", ondelete="CASCADE"), nullable=True)
    meter_box_id = Column(String(36), ForeignKey("meter_boxes.id", ondelete="SET NULL"), nullable=True)
    message = Column(Text, nullable=False)
    resolved = Column(String(10), default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    resolved_at = Column(DateTime(timezone=True), nullable=True)
