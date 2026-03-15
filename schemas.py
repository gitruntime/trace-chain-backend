from pydantic import BaseModel
from datetime import datetime
from typing import Optional, List, Any, Dict



class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: "UserResponse"


class UserCreate(BaseModel):
    username: str
    password: str
    email: Optional[str] = None
    full_name: Optional[str] = None
    role: str = "factory_operator"
    location_ids: Optional[List[str]] = None  # Assign to locations on create
    permissions: Optional[Dict[str, bool]] = None


class UserUpdate(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    email: Optional[str] = None
    full_name: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    location_ids: Optional[List[str]] = None
    permissions: Optional[Dict[str, bool]] = None


class UserLocationResponse(BaseModel):
    id: str
    location_id: str
    location_name: Optional[str] = None
    location_type: Optional[str] = None
    assigned_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class UserResponse(BaseModel):
    id: str
    username: str
    email: Optional[str] = None
    full_name: Optional[str] = None
    role: str
    is_active: bool = True
    permissions: Optional[Dict[str, bool]] = None
    assigned_locations: Optional[List[UserLocationResponse]] = None
    created_at: datetime

    class Config:
        from_attributes = True



class LocationCreate(BaseModel):
    name: str
    location_type: str
    address: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    active: bool = True


class LocationUpdate(BaseModel):
    name: Optional[str] = None
    location_type: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    active: Optional[bool] = None


class LocationResponse(BaseModel):
    id: str
    name: str
    location_type: str
    address: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    active: bool
    created_at: datetime

    class Config:
        from_attributes = True



class MeterCreate(BaseModel):
    meter_id: str
    batch_id: Optional[str] = None
    model_number: Optional[str] = None
    manufacturer: Optional[str] = None
    status: Optional[str] = "manufactured"
    origin_location_id: Optional[str] = None


class MeterUpdate(BaseModel):
    meter_id: Optional[str] = None
    status: Optional[str] = None
    batch_id: Optional[str] = None
    model_number: Optional[str] = None
    manufacturer: Optional[str] = None
    origin_location_id: Optional[str] = None


class MeterResponse(BaseModel):
    id: str
    meter_id: str
    qr_payload: Optional[str] = None
    qr_signature: Optional[str] = None
    status: str
    batch_id: Optional[str] = None
    model_number: Optional[str] = None
    manufacturer: Optional[str] = None
    origin_location_id: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class MeterDetailResponse(MeterResponse):
    current_container: Optional["ContainerResponse"] = None
    current_truck: Optional["TruckResponse"] = None
    current_box: Optional["MeterBoxResponse"] = None
    origin_location: Optional[LocationResponse] = None
    derived_status: Optional[str] = None
    events_count: int = 0


class MeterBulkImportRequest(BaseModel):
    meters: List[dict]


class MeterBulkImportResponse(BaseModel):
    imported: int
    failed: int
    errors: List[str]



class MeterBoxCreate(BaseModel):
    box_code: str
    meter_id: str  # meter UUID to pack into box
    batch_id: Optional[str] = None
    location_id: Optional[str] = None


class MeterBoxUpdate(BaseModel):
    status: Optional[str] = None
    batch_id: Optional[str] = None
    location_id: Optional[str] = None


class MeterBoxResponse(BaseModel):
    id: str
    box_code: str
    qr_payload: Optional[str] = None
    qr_signature: Optional[str] = None
    meter_id: str
    packed_by_user_id: Optional[str] = None
    packed_at: Optional[datetime] = None
    status: str
    batch_id: Optional[str] = None
    location_id: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class MeterBoxDetailResponse(MeterBoxResponse):
    meter: Optional[MeterResponse] = None
    packed_by: Optional[UserResponse] = None
    location: Optional[LocationResponse] = None
    current_container: Optional["ContainerResponse"] = None


class MeterBoxBulkPackRequest(BaseModel):
    """Bulk pack meters into boxes."""
    meter_ids: List[str]
    batch_id: Optional[str] = None
    location_id: Optional[str] = None


class MeterBoxBulkPackResponse(BaseModel):
    packed: int
    failed: int
    boxes: List[MeterBoxResponse] = []
    errors: List[str] = []



class ContainerCreate(BaseModel):
    container_code: str
    capacity: Optional[str] = None
    status: Optional[str] = "empty"
    location_id: Optional[str] = None


class ContainerUpdate(BaseModel):
    container_code: Optional[str] = None
    capacity: Optional[str] = None
    status: Optional[str] = None
    location_id: Optional[str] = None


class ContainerResponse(BaseModel):
    id: str
    container_code: str
    qr_code: Optional[str] = None
    capacity: Optional[str] = None
    status: str
    location_id: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ContainerDetailResponse(ContainerResponse):
    meters: List[MeterResponse] = []
    boxes: List[MeterBoxResponse] = []
    current_truck: Optional["TruckResponse"] = None
    active_trip: Optional["TripResponse"] = None
    trip_history: List["TripResponse"] = []
    active_seal: Optional["ContainerSealResponse"] = None



class ContainerSealCreate(BaseModel):
    container_id: str


class ContainerSealResponse(BaseModel):
    id: str
    container_id: str
    seal_number: str
    seal_hash: str
    sealed_by_user_id: Optional[str] = None
    sealed_at: Optional[datetime] = None
    status: str  # SEALED, VERIFIED, BROKEN, TAMPERED
    broken_by_user_id: Optional[str] = None
    broken_at: Optional[datetime] = None
    break_reason: Optional[str] = None
    verified_count: int = 0
    created_at: datetime

    class Config:
        from_attributes = True


class ContainerSealVerifyRequest(BaseModel):
    seal_number: str
    container_id: str


class ContainerSealVerifyResponse(BaseModel):
    valid: bool
    seal: Optional[ContainerSealResponse] = None
    message: str


class ContainerSealBreakRequest(BaseModel):
    seal_id: str
    reason: str



class TruckCreate(BaseModel):
    truck_code: str
    driver_name: Optional[str] = None
    driver_phone: Optional[str] = None
    status: Optional[str] = "available"


class TruckUpdate(BaseModel):
    truck_code: Optional[str] = None
    driver_name: Optional[str] = None
    driver_phone: Optional[str] = None
    status: Optional[str] = None


class TruckResponse(BaseModel):
    id: str
    truck_code: str
    qr_code: Optional[str] = None
    driver_name: Optional[str] = None
    driver_phone: Optional[str] = None
    status: str
    created_at: datetime

    class Config:
        from_attributes = True


class TruckDetailResponse(TruckResponse):
    containers: List[ContainerResponse] = []
    active_trip: Optional["TripResponse"] = None
    trip_history: List["TripResponse"] = []



class TripCreate(BaseModel):
    trip_code: str
    truck_id: Optional[str] = None
    start_location_id: str
    end_location_id: str
    waypoint_location_ids: Optional[List[str]] = None


class TripUpdate(BaseModel):
    trip_code: Optional[str] = None
    truck_id: Optional[str] = None
    start_location_id: Optional[str] = None
    end_location_id: Optional[str] = None
    waypoint_location_ids: Optional[List[str]] = None
    status: Optional[str] = None


class TripResponse(BaseModel):
    id: str
    trip_code: str
    truck_id: Optional[str] = None
    start_location_id: Optional[str] = None
    end_location_id: Optional[str] = None
    planned_route: Optional[Any] = None
    status: str
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


class TripDetailResponse(TripResponse):
    truck: Optional[TruckResponse] = None
    start_location: Optional[LocationResponse] = None
    end_location: Optional[LocationResponse] = None
    waypoint_locations: List[LocationResponse] = []
    containers: List[ContainerResponse] = []


class TripContainerAssignRequest(BaseModel):
    container_ids: List[str]



class CheckpointResponse(BaseModel):
    id: str
    trip_id: str
    location_id: Optional[str] = None
    sequence: float
    checkpoint_type: str
    status: str
    reached_at: Optional[datetime] = None
    reached_by_user_id: Optional[str] = None
    event_id: Optional[str] = None
    created_at: datetime
    location: Optional[LocationResponse] = None

    class Config:
        from_attributes = True


class CheckpointCheckinRequest(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    notes: Optional[str] = None


class TripLiveResponse(TripDetailResponse):
    checkpoints: List[CheckpointResponse] = []
    progress_percent: float = 0.0
    current_checkpoint: Optional[CheckpointResponse] = None
    next_checkpoint: Optional[CheckpointResponse] = None


class AutomationResult(BaseModel):
    trip_id: Optional[str] = None
    trip_code: Optional[str] = None
    checkpoint_reached: Optional[str] = None
    checkpoint_type: Optional[str] = None
    trip_status_changed: Optional[str] = None
    alerts_generated: List[str] = []
    message: str



class ContainerScanRequest(BaseModel):
    container_id: str
    location_id: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    notes: Optional[str] = None


class MeterVerifyRequest(BaseModel):
    meter_id: str


class MeterVerificationResponse(BaseModel):
    id: str
    container_scan_id: str
    meter_id: str
    meter_box_id: Optional[str] = None
    verified_by_user_id: Optional[str] = None
    status: str
    notes: Optional[str] = None
    verified_at: datetime
    meter: Optional[MeterResponse] = None

    class Config:
        from_attributes = True


class ContainerScanResponse(BaseModel):
    id: str
    trip_id: str
    checkpoint_id: Optional[str] = None
    container_id: str
    location_id: Optional[str] = None
    scanned_by_user_id: Optional[str] = None
    status: str
    total_meters: int = 0
    verified_meters: int = 0
    seal_verified: bool = False
    scanned_at: datetime
    container: Optional[ContainerResponse] = None
    location: Optional[LocationResponse] = None
    meter_verifications: List[MeterVerificationResponse] = []

    class Config:
        from_attributes = True


class ContainerScanSummary(BaseModel):
    checkpoint_id: str
    checkpoint_name: str
    checkpoint_type: str
    containers_scanned: int
    containers_total: int
    meters_verified: int
    meters_total: int
    scans: List[ContainerScanResponse] = []



class AssignMetersRequest(BaseModel):
    container_id: str
    meter_ids: List[str]


class AssignBoxesRequest(BaseModel):
    """Assign meter boxes to a container (new flow)."""
    container_id: str
    meter_box_ids: List[str]


class AssignContainersRequest(BaseModel):
    truck_id: str
    container_ids: List[str]


class UnassignMetersRequest(BaseModel):
    container_id: str
    meter_ids: List[str]


class UnassignBoxesRequest(BaseModel):
    container_id: str
    meter_box_ids: List[str]


class UnassignContainersRequest(BaseModel):
    truck_id: str
    container_ids: List[str]



class EventCreate(BaseModel):
    meter_id: str
    event_type: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    photo_url: Optional[str] = None
    photo_type: Optional[str] = None
    notes: Optional[str] = None
    location_id: Optional[str] = None
    trip_id: Optional[str] = None
    meter_box_id: Optional[str] = None


class EventResponse(BaseModel):
    id: str
    meter_id: str
    event_type: str
    user_id: Optional[str] = None
    user_role: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    photo_url: Optional[str] = None
    photo_type: Optional[str] = None
    notes: Optional[str] = None
    location_id: Optional[str] = None
    trip_id: Optional[str] = None
    meter_box_id: Optional[str] = None
    container_id_snapshot: Optional[str] = None
    truck_id_snapshot: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class TimelineEventResponse(EventResponse):
    container_code: Optional[str] = None
    truck_code: Optional[str] = None
    username: Optional[str] = None
    location_name: Optional[str] = None
    trip_code: Optional[str] = None



class AlertResponse(BaseModel):
    id: str
    alert_type: str
    severity: str
    meter_id: Optional[str] = None
    container_id: Optional[str] = None
    trip_id: Optional[str] = None
    meter_box_id: Optional[str] = None
    message: str
    resolved: str
    created_at: datetime
    resolved_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class AlertResolveRequest(BaseModel):
    resolved: bool = True



class UploadResponse(BaseModel):
    filename: str
    url: str



class DashboardStats(BaseModel):
    total_meters: int
    total_containers: int
    total_trucks: int
    total_locations: int
    total_trips: int
    total_events: int
    total_meter_boxes: int = 0
    total_seals: int = 0
    open_alerts: int
    active_trips: int = 0
    meters_by_status: dict
    containers_by_status: dict
    trucks_by_status: dict
    trips_by_status: dict
    boxes_by_status: dict = {}



class ExportResponse(BaseModel):
    filename: str
    content_type: str
    download_url: str


class QRExportRequest(BaseModel):
    meter_ids: List[str]
    format: str = "zip"


MeterDetailResponse.model_rebuild()
MeterBoxDetailResponse.model_rebuild()
ContainerDetailResponse.model_rebuild()
TruckDetailResponse.model_rebuild()
TripDetailResponse.model_rebuild()
TripLiveResponse.model_rebuild()
TokenResponse.model_rebuild()
ContainerScanResponse.model_rebuild()
MeterVerificationResponse.model_rebuild()
