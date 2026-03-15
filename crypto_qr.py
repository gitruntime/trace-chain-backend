import os
import hmac
import hashlib
import json
import base64
import uuid
from datetime import datetime
from typing import Tuple, Optional, List

QR_SECRET = os.getenv("QR_SECRET_KEY", "d3v-qr-s1gn1ng-k3y")
SEAL_SECRET = os.getenv("SEAL_SECRET_KEY", "d3v-s3al-s1gn1ng-k3y")


def generate_meter_qr(meter_id: str, batch_id: Optional[str] = None) -> Tuple[str, str]:
    """
    Generate a cryptographic QR payload and signature for a meter.
    Returns: (payload_json, signature_hex)
    """
    payload = {
        "meter_id": meter_id,
        "batch_id": batch_id or "default",
        "issued_at": datetime.utcnow().isoformat()
    }
    payload_json = json.dumps(payload, sort_keys=True)
    signature = hmac.new(
        QR_SECRET.encode('utf-8'),
        payload_json.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return payload_json, signature


def verify_meter_qr(payload_json: str, signature: str) -> Tuple[bool, Optional[dict], Optional[str]]:
    """Verify a cryptographic QR code."""
    try:
        expected_signature = hmac.new(
            QR_SECRET.encode('utf-8'),
            payload_json.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected_signature):
            return False, None, "Invalid signature"
        payload = json.loads(payload_json)
        if "meter_id" not in payload:
            return False, None, "Missing meter_id in payload"
        return True, payload, None
    except json.JSONDecodeError:
        return False, None, "Invalid JSON payload"
    except Exception as e:
        return False, None, str(e)



def generate_box_qr(box_code: str, meter_id: str, batch_id: Optional[str] = None) -> Tuple[str, str]:
    """
    Generate a cryptographic QR payload and signature for a meter box.
    Returns: (payload_json, signature_hex)
    """
    payload = {
        "type": "box",
        "box_code": box_code,
        "meter_id": meter_id,
        "batch_id": batch_id or "default",
        "packed_at": datetime.utcnow().isoformat()
    }
    payload_json = json.dumps(payload, sort_keys=True)
    signature = hmac.new(
        QR_SECRET.encode('utf-8'),
        payload_json.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return payload_json, signature


def verify_box_qr(payload_json: str, signature: str) -> Tuple[bool, Optional[dict], Optional[str]]:
    """Verify a box QR code."""
    try:
        expected = hmac.new(
            QR_SECRET.encode('utf-8'),
            payload_json.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return False, None, "Invalid box QR signature"
        payload = json.loads(payload_json)
        if "box_code" not in payload:
            return False, None, "Missing box_code in payload"
        return True, payload, None
    except Exception as e:
        return False, None, str(e)



def generate_seal_number() -> str:
    """Generate a unique seal number."""
    return f"SEAL-{uuid.uuid4().hex[:12].upper()}"


def generate_container_seal_hash(container_id: str, box_signatures: List[str]) -> str:
    """
    Generate a tamper-evident HMAC hash for a container seal.
    The hash consists of: container_id + sorted box QR signatures.
    Any change in box contents will invalidate the seal.
    """
    data = container_id + "|" + "|".join(sorted(box_signatures))
    return hmac.new(
        SEAL_SECRET.encode('utf-8'),
        data.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()


def verify_container_seal(container_id: str, box_signatures: List[str], expected_hash: str) -> Tuple[bool, str]:
    """
    Verify a container seal hash against current box contents.
    Returns: (is_valid, message)
    """
    actual = generate_container_seal_hash(container_id, box_signatures)
    if hmac.compare_digest(actual, expected_hash):
        return True, "Seal integrity verified - contents match"
    return False, "SEAL TAMPERED - container contents have changed!"



def create_qr_data_url(meter_id: str, payload: str, signature: str) -> str:
    """Create a data string for QR encoding."""
    data = {
        "m": meter_id,
        "p": payload,
        "s": signature
    }
    encoded = base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
    return f"tracechain://{encoded}"


def create_box_qr_data_url(box_code: str, payload: str, signature: str) -> str:
    """Create a data string for box QR encoding."""
    data = {
        "b": box_code,
        "p": payload,
        "s": signature
    }
    encoded = base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
    return f"tracechain-box://{encoded}"


def parse_qr_data_url(qr_string: str) -> Tuple[bool, Optional[dict], Optional[str]]:
    """Parse a TraceChain QR code data URL (meter or box)."""
    try:
        if qr_string.startswith("tracechain-box://"):
            encoded = qr_string[len("tracechain-box://"):]
        elif qr_string.startswith("tracechain://"):
            encoded = qr_string[13:]
        else:
            return False, None, "Invalid QR format"
        decoded = base64.urlsafe_b64decode(encoded.encode()).decode()
        data = json.loads(decoded)
        return True, data, None
    except Exception as e:
        return False, None, str(e)
