import csv
import io
import json
import zipfile
import base64
import hashlib
from datetime import datetime
from typing import List, Tuple, Optional
from math import radians, sin, cos, sqrt, atan2

# QR code generation - requires qrcode library
try:
    import qrcode
    from qrcode.constants import ERROR_CORRECT_H
    HAS_QRCODE = True
except ImportError:
    HAS_QRCODE = False


def generate_simple_qr(data: str, entity_type: str, entity_id: str) -> str:
    """
    Generate a simple (non-cryptographic) QR code value.
    Format: tracechain-{type}-{id}-{hash}
    """
    content = f"{entity_type}:{entity_id}:{data}"
    hash_value = hashlib.sha256(content.encode()).hexdigest()[:16]
    return f"tracechain-{entity_type}-{entity_id}-{hash_value}"


def generate_container_qr(container_code: str, container_id: str) -> str:
    """Generate QR code value for a container."""
    return generate_simple_qr(container_code, "container", container_id[:8])


def generate_truck_qr(truck_code: str, truck_id: str) -> str:
    """Generate QR code value for a truck."""
    return generate_simple_qr(truck_code, "truck", truck_id[:8])


def generate_qr_image_base64(data: str, size: int = 200) -> Optional[str]:
    """Generate a QR code image as base64."""
    if not HAS_QRCODE:
        return None
    
    qr = qrcode.QRCode(
        version=1,
        error_correction=ERROR_CORRECT_H,
        box_size=10,
        border=4,
    )
    qr.add_data(data)
    qr.make(fit=True)
    
    img = qr.make_image(fill_color="black", back_color="white")
    
    # Convert to base64
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    return base64.b64encode(buffer.read()).decode()


def generate_qr_images_zip(meters_data: List[dict]) -> bytes:
    """
    Generate a ZIP file containing QR code images for multiple meters.
    Each meter dict should have: meter_id, qr_data_url
    """
    if not HAS_QRCODE:
        raise ValueError("QR code library not installed")
    
    zip_buffer = io.BytesIO()
    
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
        for meter in meters_data:
            meter_id = meter.get('meter_id', 'unknown')
            qr_data = meter.get('qr_data_url', '')
            
            if not qr_data:
                continue
            
            # Generate QR image
            qr = qrcode.QRCode(
                version=1,
                error_correction=ERROR_CORRECT_H,
                box_size=10,
                border=4,
            )
            qr.add_data(qr_data)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            
            # Save to buffer
            img_buffer = io.BytesIO()
            img.save(img_buffer, format="PNG")
            img_buffer.seek(0)
            
            # Add to ZIP
            filename = f"{meter_id}.png"
            zip_file.writestr(filename, img_buffer.read())
    
    zip_buffer.seek(0)
    return zip_buffer.read()



def parse_csv_meters(csv_content: str) -> Tuple[List[dict], List[str]]:
    """
    Parse CSV content for meter bulk import.
    Expected columns: meter_id, batch_id, origin_location, status
    Returns: (list of valid meters, list of errors)
    """
    meters = []
    errors = []
    
    try:
        reader = csv.DictReader(io.StringIO(csv_content))
        
        for i, row in enumerate(reader, start=2):  # Start at 2 to account for header
            meter_id = row.get('meter_id', '').strip()
            
            if not meter_id:
                errors.append(f"Row {i}: meter_id is required")
                continue
            
            meter = {
                'meter_id': meter_id,
                'batch_id': row.get('batch_id', '').strip() or None,
                'origin_location': row.get('origin_location', '').strip() or None,
                'status': row.get('status', 'created').strip() or 'created'
            }
            meters.append(meter)
            
    except Exception as e:
        errors.append(f"CSV parsing error: {str(e)}")
    
    return meters, errors


def export_meters_csv(meters: List[dict]) -> str:
    """Export meters to CSV format."""
    output = io.StringIO()
    fieldnames = ['meter_id', 'batch_id', 'status', 'origin_location', 'created_at']
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    
    for meter in meters:
        writer.writerow({
            'meter_id': meter.get('meter_id', ''),
            'batch_id': meter.get('batch_id', ''),
            'status': meter.get('status', ''),
            'origin_location': meter.get('origin_location_name', ''),
            'created_at': meter.get('created_at', '')
        })
    
    return output.getvalue()


def export_containers_csv(containers: List[dict]) -> str:
    """Export containers to CSV format."""
    output = io.StringIO()
    fieldnames = ['container_code', 'capacity', 'status', 'meter_count', 'created_at']
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    
    for container in containers:
        writer.writerow({
            'container_code': container.get('container_code', ''),
            'capacity': container.get('capacity', ''),
            'status': container.get('status', ''),
            'meter_count': container.get('meter_count', 0),
            'created_at': container.get('created_at', '')
        })
    
    return output.getvalue()


def export_trucks_csv(trucks: List[dict]) -> str:
    """Export trucks to CSV format."""
    output = io.StringIO()
    fieldnames = ['truck_code', 'driver_name', 'driver_phone', 'status', 'created_at']
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    
    for truck in trucks:
        writer.writerow({
            'truck_code': truck.get('truck_code', ''),
            'driver_name': truck.get('driver_name', ''),
            'driver_phone': truck.get('driver_phone', ''),
            'status': truck.get('status', ''),
            'created_at': truck.get('created_at', '')
        })
    
    return output.getvalue()



def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculate the great-circle distance between two points on Earth.
    Returns distance in kilometers.
    """
    R = 6371  # Earth's radius in kilometers
    
    lat1_rad = radians(lat1)
    lat2_rad = radians(lat2)
    delta_lat = radians(lat2 - lat1)
    delta_lon = radians(lon2 - lon1)
    
    a = sin(delta_lat / 2) ** 2 + cos(lat1_rad) * cos(lat2_rad) * sin(delta_lon / 2) ** 2
    c = 2 * atan2(sqrt(a), sqrt(1 - a))
    
    return R * c


def is_duplicate_location(
    lat1: float, lon1: float, time1: datetime,
    lat2: float, lon2: float, time2: datetime,
    distance_threshold_km: float = 50,
    time_window_hours: float = 1
) -> bool:
    """
    Check if two scans indicate a duplicate location alert.
    Returns True if distance > threshold AND time difference < window.
    """
    # Calculate distance
    distance = haversine_distance(lat1, lon1, lat2, lon2)
    
    # Calculate time difference in hours
    time_diff = abs((time2 - time1).total_seconds() / 3600)
    
    # Duplicate location alert: large distance but small time window
    return distance > distance_threshold_km and time_diff < time_window_hours



PHOTO_TYPE_REQUIREMENTS = {
    'WAREHOUSE_OUT': 'nameplate',
    'SITE_SCAN': 'site',
    'COMMISSIONED': 'installed',
}


def validate_photo_type(event_type: str, photo_type: Optional[str]) -> Tuple[bool, str]:
    """
    Validate that photo type matches event type requirements.
    Returns: (is_valid, error_message)
    """
    required_type = PHOTO_TYPE_REQUIREMENTS.get(event_type)
    
    if not required_type:
        # No specific photo type required for this event
        return True, ""
    
    if not photo_type:
        return False, f"Event type {event_type} requires a {required_type} photo"
    
    if photo_type != required_type:
        return False, f"Event type {event_type} requires {required_type} photo, got {photo_type}"
    
    return True, ""



EVENT_TO_STATUS_MAP = {
    'WAREHOUSE_IN': 'IN_WAREHOUSE',
    'WAREHOUSE_OUT': 'IN_TRANSIT',
    'LOADED': 'IN_TRANSIT',
    'UNLOADED': 'AT_SITE',
    'SITE_SCAN': 'AT_SITE',
    'COMMISSIONED': 'INSTALLED',
    'INSTALLED': 'INSTALLED',
}


def derive_meter_status(latest_event_type: Optional[str]) -> str:
    """
    Derive meter status from the latest event type.
    """
    if not latest_event_type:
        return 'created'
    
    return EVENT_TO_STATUS_MAP.get(latest_event_type, 'created')
