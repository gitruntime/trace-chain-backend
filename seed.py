# seed.py
"""
TraceChain Enterprise Seed Script v3.
Populates full hierarchy: Meter -> MeterBox -> Container -> Truck -> Trip
with location-based RBAC, container seals, and comprehensive test scenarios.

Test Credentials:
  super_admin   → admin / admin123
  factory_op    → factory_user / factory123
  warehouse_op  → warehouse_user / warehouse123
  checkpoint_op → checkpoint_user / checkpoint123
  field_store   → store_user / store123
  field_tech    → technician / tech123
  auditor       → auditor / audit123
"""

import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from db import SessionLocal, engine
from models import (
    Base, User, Meter, Container, Truck,
    ContainerMeterMap, TruckContainerMap, MeterEvent,
    Location, Trip, TripContainerMap, TripCheckpoint,
    ContainerScan, MeterVerification, Alert,
    MeterBox, ContainerBoxMap, ContainerSeal, UserLocationMap,
)
from auth import hash_password
from crypto_qr import generate_meter_qr, generate_box_qr, generate_seal_number, generate_container_seal_hash
from datetime import datetime, timedelta
import uuid, random


def uid():
    return str(uuid.uuid4())


def seed_database():
    db = SessionLocal()
    try:
        _seed(db)
    finally:
        db.close()


def _seed(db):
    # ── LOCATIONS ────────────────────────────────────────────
    locations_data = [
        ("Genus Factory - Jaipur", "FACTORY", "Sitapura Industrial Area, Jaipur, Rajasthan", 26.8, 75.8),
        ("Genus Factory - Haridwar", "FACTORY", "SIDCUL, Haridwar, Uttarakhand", 29.9, 78.1),
        ("Central Warehouse - Delhi", "WAREHOUSE", "Okhla Phase 3, New Delhi", 28.5, 77.3),
        ("Regional Warehouse - Lucknow", "WAREHOUSE", "Amausi Industrial Area, Lucknow, UP", 26.8, 80.9),
        ("Checkpoint - Agra Toll", "CHECKPOINT", "NH-44, Agra, UP", 27.2, 78.0),
        ("Checkpoint - Kanpur Bypass", "CHECKPOINT", "NH-2, Kanpur, UP", 26.4, 80.3),
        ("Field Store - Varanasi", "FIELD_STORE", "BHU Road, Varanasi, UP", 25.3, 83.0),
        ("Field Store - Allahabad", "FIELD_STORE", "Civil Lines, Prayagraj, UP", 25.4, 81.8),
        ("Field Store - Gorakhpur", "FIELD_STORE", "Railway Station Road, Gorakhpur, UP", 26.8, 83.4),
        ("Depot - Noida", "DEPOT", "Sector 63, Noida, UP", 28.6, 77.4),
    ]

    locations = {}
    for name, ltype, addr, lat, lon in locations_data:
        existing = db.query(Location).filter(Location.name == name).first()
        if existing:
            locations[name] = existing
            continue
        loc = Location(id=uid(), name=name, location_type=ltype, address=addr, lat=lat, lon=lon)
        db.add(loc)
        locations[name] = loc
    db.flush()

    # ── USERS with location assignments ─────────────────────
    users_spec = [
        ("admin", "admin123", "super_admin", "System Administrator", "admin@tracechain.in", []),
        ("factory_user", "factory123", "factory_operator", "Rajesh Kumar", "rajesh@genus.co.in",
         ["Genus Factory - Jaipur", "Genus Factory - Haridwar"]),
        ("warehouse_user", "warehouse123", "warehouse_operator", "Priya Sharma", "priya@genus.co.in",
         ["Central Warehouse - Delhi", "Regional Warehouse - Lucknow"]),
        ("checkpoint_user", "checkpoint123", "checkpoint_operator", "Amit Singh", "amit@genus.co.in",
         ["Checkpoint - Agra Toll", "Checkpoint - Kanpur Bypass"]),
        ("store_user", "store123", "field_store_manager", "Deepak Verma", "deepak@genus.co.in",
         ["Field Store - Varanasi", "Field Store - Allahabad", "Field Store - Gorakhpur"]),
        ("technician", "tech123", "field_technician", "Sunil Yadav", "sunil@genus.co.in",
         ["Field Store - Varanasi", "Field Store - Allahabad"]),
        ("auditor", "audit123", "auditor", "Meera Gupta", "meera@genus.co.in", []),
    ]

    users = {}
    for uname, pwd, role, fullname, email, loc_names in users_spec:
        existing = db.query(User).filter(User.username == uname).first()
        if existing:
            users[uname] = existing
            continue
        u = User(
            id=uid(), username=uname,
            password_hash=hash_password(pwd),
            role=role, full_name=fullname, email=email,
        )
        db.add(u)
        db.flush()
        users[uname] = u
        for ln in loc_names:
            if ln in locations:
                db.add(UserLocationMap(id=uid(), user_id=u.id, location_id=locations[ln].id))
    db.flush()

    # ── METERS (50 meters, 2 batches) ───────────────────────
    meters = []
    factory_jaipur = locations["Genus Factory - Jaipur"]
    factory_haridwar = locations["Genus Factory - Haridwar"]

    for i in range(1, 51):
        mid = f"GNS-2025-{i:04d}"
        existing = db.query(Meter).filter(Meter.meter_id == mid).first()
        if existing:
            meters.append(existing)
            continue
        batch = "BATCH-JAN25-A" if i <= 25 else "BATCH-JAN25-B"
        origin = factory_jaipur if i <= 25 else factory_haridwar
        payload, sig = generate_meter_qr(mid, batch)
        m = Meter(
            id=uid(), meter_id=mid, batch_id=batch,
            model_number="GNS-SM-301" if i <= 25 else "GNS-SM-302",
            manufacturer="Genus Power Infrastructures Ltd",
            qr_payload=payload, qr_signature=sig,
            status="manufactured",
            origin_location_id=origin.id,
        )
        db.add(m)
        meters.append(m)
    db.flush()

    # ── METER BOXES (pack 40 meters) ────────────────────────
    boxes = []
    for i, meter in enumerate(meters[:40]):
        bcode = f"BOX-{meter.meter_id}"
        existing = db.query(MeterBox).filter(MeterBox.box_code == bcode).first()
        if existing:
            boxes.append(existing)
            continue
        payload, sig = generate_box_qr(bcode, meter.meter_id, meter.batch_id)
        box = MeterBox(
            id=uid(), box_code=bcode,
            qr_payload=payload, qr_signature=sig,
            meter_id=meter.id,
            packed_by_user_id=users["factory_user"].id,
            status="packed",
            batch_id=meter.batch_id,
            location_id=meter.origin_location_id,
        )
        db.add(box)
        boxes.append(box)
        meter.status = "packed"
    db.flush()

    # ── CONTAINERS (10) ─────────────────────────────────────
    containers = []
    warehouse_delhi = locations["Central Warehouse - Delhi"]
    for i in range(1, 11):
        ccode = f"CONT-{i:03d}"
        existing = db.query(Container).filter(Container.container_code == ccode).first()
        if existing:
            containers.append(existing)
            continue
        c = Container(
            id=uid(), container_code=ccode,
            qr_code=f"TC-CONT-{i:03d}",
            capacity="10 boxes",
            status="empty",
            location_id=warehouse_delhi.id,
        )
        db.add(c)
        containers.append(c)
    db.flush()

    # ── LOAD BOXES INTO CONTAINERS ──────────────────────────
    # Container 1-4: 8 boxes each (32 boxes), Container 5: 4 boxes, others empty
    box_idx = 0
    container_box_map = {}  # container -> [box signatures]
    for ci in range(5):
        count = 8 if ci < 4 else 4
        container_box_map[containers[ci].id] = []
        for _ in range(count):
            if box_idx >= len(boxes):
                break
            box = boxes[box_idx]
            existing = db.query(ContainerBoxMap).filter(
                ContainerBoxMap.container_id == containers[ci].id,
                ContainerBoxMap.meter_box_id == box.id,
                ContainerBoxMap.unloaded_at.is_(None),
            ).first()
            if not existing:
                db.add(ContainerBoxMap(
                    id=uid(), container_id=containers[ci].id,
                    meter_box_id=box.id,
                    loaded_by_user_id=users["warehouse_user"].id,
                ))
            box.status = "containerized"
            # Also create legacy meter-to-container assignment
            m = db.query(Meter).filter(Meter.id == box.meter_id).first()
            if m:
                m.status = "containerized"
                existing_cm = db.query(ContainerMeterMap).filter(
                    ContainerMeterMap.container_id == containers[ci].id,
                    ContainerMeterMap.meter_id == m.id,
                    ContainerMeterMap.unassigned_at.is_(None),
                ).first()
                if not existing_cm:
                    db.add(ContainerMeterMap(
                        id=uid(), container_id=containers[ci].id, meter_id=m.id,
                    ))
            if box.qr_signature:
                container_box_map[containers[ci].id].append(box.qr_signature)
            box_idx += 1
        containers[ci].status = "loaded"
    db.flush()

    # ── SEAL CONTAINERS 1-4 ─────────────────────────────────
    seals = {}
    for ci in range(4):
        cid = containers[ci].id
        sigs = container_box_map.get(cid, [])
        if not sigs:
            continue
        existing = db.query(ContainerSeal).filter(
            ContainerSeal.container_id == cid, ContainerSeal.status == "SEALED"
        ).first()
        if existing:
            seals[cid] = existing
            continue
        seal_hash = generate_container_seal_hash(cid, sigs)
        seal = ContainerSeal(
            id=uid(), container_id=cid,
            seal_number=generate_seal_number(),
            seal_hash=seal_hash,
            sealed_by_user_id=users["warehouse_user"].id,
            status="SEALED",
        )
        db.add(seal)
        seals[cid] = seal
        containers[ci].status = "sealed"
    db.flush()

    # ── TRUCKS (5) ──────────────────────────────────────────
    trucks_data = [
        ("TRK-001", "Ravi Patel", "9876543210"),
        ("TRK-002", "Mohan Das", "9876543211"),
        ("TRK-003", "Kishore Kumar", "9876543212"),
        ("TRK-004", "Vijay Reddy", "9876543213"),
        ("TRK-005", "Sanjay Mishra", "9876543214"),
    ]
    trucks = []
    for tcode, driver, phone in trucks_data:
        existing = db.query(Truck).filter(Truck.truck_code == tcode).first()
        if existing:
            trucks.append(existing)
            continue
        t = Truck(
            id=uid(), truck_code=tcode,
            qr_code=f"TC-{tcode}",
            driver_name=driver, driver_phone=phone,
            status="available",
        )
        db.add(t)
        trucks.append(t)
    db.flush()

    # ── ASSIGN CONTAINERS TO TRUCKS ─────────────────────────
    # Truck 1: CONT-001, CONT-002  |  Truck 2: CONT-003, CONT-004
    for ci in [0, 1]:
        existing = db.query(TruckContainerMap).filter(
            TruckContainerMap.truck_id == trucks[0].id,
            TruckContainerMap.container_id == containers[ci].id,
            TruckContainerMap.unassigned_at.is_(None),
        ).first()
        if not existing:
            db.add(TruckContainerMap(id=uid(), truck_id=trucks[0].id, container_id=containers[ci].id))
    trucks[0].status = "loading"

    for ci in [2, 3]:
        existing = db.query(TruckContainerMap).filter(
            TruckContainerMap.truck_id == trucks[1].id,
            TruckContainerMap.container_id == containers[ci].id,
            TruckContainerMap.unassigned_at.is_(None),
        ).first()
        if not existing:
            db.add(TruckContainerMap(id=uid(), truck_id=trucks[1].id, container_id=containers[ci].id))
    trucks[1].status = "loading"
    db.flush()

    # ── TRIPS ───────────────────────────────────────────────
    now = datetime.utcnow()

    # Trip 1: COMPLETED (Jaipur factory → Delhi warehouse → Agra → Varanasi)
    trip1 = _get_or_create_trip(db, "TRIP-001", trucks[0].id,
        locations["Genus Factory - Jaipur"].id,
        locations["Field Store - Varanasi"].id,
        "COMPLETED",
        started_at=now - timedelta(days=5),
        ended_at=now - timedelta(days=3),
    )
    _assign_containers_to_trip(db, trip1.id, [containers[0].id, containers[1].id])
    _create_checkpoints(db, trip1, [
        (locations["Genus Factory - Jaipur"], "START", "REACHED", now - timedelta(days=5)),
        (locations["Central Warehouse - Delhi"], "WAYPOINT", "REACHED", now - timedelta(days=4, hours=12)),
        (locations["Checkpoint - Agra Toll"], "WAYPOINT", "REACHED", now - timedelta(days=4)),
        (locations["Field Store - Varanasi"], "END", "REACHED", now - timedelta(days=3)),
    ], users["checkpoint_user"].id)

    # Trip 2: IN_TRANSIT (Haridwar → Delhi → Kanpur → Allahabad)
    trip2 = _get_or_create_trip(db, "TRIP-002", trucks[1].id,
        locations["Genus Factory - Haridwar"].id,
        locations["Field Store - Allahabad"].id,
        "IN_TRANSIT",
        started_at=now - timedelta(days=1),
    )
    trip2.current_location_id = locations["Checkpoint - Kanpur Bypass"].id
    _assign_containers_to_trip(db, trip2.id, [containers[2].id, containers[3].id])
    _create_checkpoints(db, trip2, [
        (locations["Genus Factory - Haridwar"], "START", "REACHED", now - timedelta(days=1)),
        (locations["Central Warehouse - Delhi"], "WAYPOINT", "REACHED", now - timedelta(hours=14)),
        (locations["Checkpoint - Kanpur Bypass"], "WAYPOINT", "REACHED", now - timedelta(hours=4)),
        (locations["Field Store - Allahabad"], "END", "PENDING", None),
    ], users["checkpoint_user"].id)

    # Trip 3: PLANNED (Delhi → Lucknow → Gorakhpur)
    trip3 = _get_or_create_trip(db, "TRIP-003", trucks[2].id,
        locations["Central Warehouse - Delhi"].id,
        locations["Field Store - Gorakhpur"].id,
        "PLANNED",
    )
    _create_checkpoints(db, trip3, [
        (locations["Central Warehouse - Delhi"], "START", "PENDING", None),
        (locations["Regional Warehouse - Lucknow"], "WAYPOINT", "PENDING", None),
        (locations["Field Store - Gorakhpur"], "END", "PENDING", None),
    ], None)

    # Trip 4: CANCELLED
    trip4 = _get_or_create_trip(db, "TRIP-004", trucks[3].id,
        locations["Depot - Noida"].id,
        locations["Field Store - Varanasi"].id,
        "CANCELLED",
    )

    db.flush()

    # ── CONTAINER SCANS at checkpoints (Trip 2) ─────────────
    scan_loc = locations["Checkpoint - Kanpur Bypass"]
    for ci in [2, 3]:
        existing = db.query(ContainerScan).filter(
            ContainerScan.trip_id == trip2.id,
            ContainerScan.container_id == containers[ci].id,
        ).first()
        if existing:
            continue
        # Count meters in container
        meter_count = db.query(ContainerMeterMap).filter(
            ContainerMeterMap.container_id == containers[ci].id,
            ContainerMeterMap.unassigned_at.is_(None),
        ).count()
        scan = ContainerScan(
            id=uid(), trip_id=trip2.id,
            container_id=containers[ci].id,
            location_id=scan_loc.id,
            scanned_by_user_id=users["checkpoint_user"].id,
            status="VERIFIED",
            total_meters=meter_count,
            verified_meters=meter_count,
            seal_verified=True,
        )
        db.add(scan)
    db.flush()

    # ── METER EVENTS (tracking history) ─────────────────────
    event_data = [
        # Factory manufacture events
        *[(meters[i], "MANUFACTURED", users["factory_user"], locations["Genus Factory - Jaipur"], None, now - timedelta(days=10)) for i in range(25)],
        *[(meters[i], "MANUFACTURED", users["factory_user"], locations["Genus Factory - Haridwar"], None, now - timedelta(days=9)) for i in range(25, 50)],
        # Packing events
        *[(meters[i], "PACKED_IN_BOX", users["factory_user"], locations["Genus Factory - Jaipur"], None, now - timedelta(days=8)) for i in range(25)],
        *[(meters[i], "PACKED_IN_BOX", users["factory_user"], locations["Genus Factory - Haridwar"], None, now - timedelta(days=7)) for i in range(25, 40)],
        # Containerized events
        *[(meters[i], "CONTAINERIZED", users["warehouse_user"], locations["Central Warehouse - Delhi"], None, now - timedelta(days=6)) for i in range(36)],
        # Dispatch events for Trip 1 meters
        *[(meters[i], "DISPATCHED", users["warehouse_user"], locations["Central Warehouse - Delhi"], trip1, now - timedelta(days=5)) for i in range(16)],
        # Delivery events for Trip 1 meters
        *[(meters[i], "DELIVERED", users["store_user"], locations["Field Store - Varanasi"], trip1, now - timedelta(days=3)) for i in range(16)],
    ]

    for meter, etype, user, loc, trip, ts in event_data:
        existing = db.query(MeterEvent).filter(
            MeterEvent.meter_id == meter.id,
            MeterEvent.event_type == etype,
        ).first()
        if existing:
            continue
        ev = MeterEvent(
            id=uid(), meter_id=meter.id,
            event_type=etype,
            user_id=user.id, user_role=user.role,
            location_id=loc.id if loc else None,
            trip_id=trip.id if trip else None,
            latitude=loc.lat + random.uniform(-0.01, 0.01) if loc and loc.lat else None,
            longitude=loc.lon + random.uniform(-0.01, 0.01) if loc and loc.lon else None,
            created_at=ts,
        )
        db.add(ev)
    db.flush()

    # ── ALERTS ──────────────────────────────────────────────
    alerts_data = [
        ("ROUTE_DEVIATION", "warning", None, None, trip2.id, None,
         "Truck TRK-002 deviated 2.3km from planned route near Kanpur"),
        ("DELAYED_ARRIVAL", "warning", None, None, trip2.id, None,
         "Trip TRIP-002 behind schedule by 4 hours at Kanpur checkpoint"),
        ("QR_MISMATCH", "critical", meters[5].id if len(meters) > 5 else None, containers[0].id, None, None,
         "QR signature mismatch detected for meter GNS-2025-0006 during verification"),
        ("TEMPERATURE_ALERT", "warning", None, containers[2].id, trip2.id, None,
         "Container CONT-003 temperature exceeded threshold: 45°C"),
        ("SEAL_VERIFIED", "info", None, containers[0].id, trip1.id, None,
         "Container CONT-001 seal verified successfully at Agra checkpoint"),
        ("UNAUTHORIZED_ACCESS", "critical", None, None, None, None,
         "Failed login attempt from 203.94.xx.xx for user 'admin' - 3 consecutive failures"),
        ("METER_DAMAGE", "warning", meters[12].id if len(meters) > 12 else None, None, trip1.id, None,
         "Meter GNS-2025-0013 reported physical damage during unloading at Varanasi"),
        ("SEAL_TAMPER", "critical", None, containers[3].id, trip2.id, None,
         "TAMPER ALERT: Container CONT-004 seal hash mismatch - possible unauthorized access"),
    ]

    for atype, severity, mid, cid, tid, mbid, msg in alerts_data:
        existing = db.query(Alert).filter(Alert.message == msg).first()
        if existing:
            continue
        db.add(Alert(
            id=uid(), alert_type=atype, severity=severity,
            meter_id=mid, container_id=cid, trip_id=tid,
            meter_box_id=mbid, message=msg,
            resolved="false",
            created_at=now - timedelta(hours=random.randint(1, 72)),
        ))
    db.flush()

    db.commit()
    print("\n=== TraceChain Enterprise Seed Complete ===")
    print(f"  Locations: {len(locations_data)}")
    print(f"  Users: {len(users_spec)}")
    print(f"  Meters: 50 (40 packed, 10 unpackaged)")
    print(f"  Meter Boxes: 40 (36 containerized, 4 packed only)")
    print(f"  Containers: 10 (4 sealed, 1 loaded, 5 empty)")
    print(f"  Trucks: 5")
    print(f"  Trips: 4 (1 COMPLETED, 1 IN_TRANSIT, 1 PLANNED, 1 CANCELLED)")
    print(f"  Container Seals: 4")
    print(f"  Alerts: {len(alerts_data)}")
    print("\n  Test Credentials:")
    for uname, pwd, role, fullname, *_ in users_spec:
        print(f"    {role:25s} → {uname} / {pwd}")
    print()


# ── Helper Functions ────────────────────────────────────────

def _get_or_create_trip(db, trip_code, truck_id, start_id, end_id, status, started_at=None, ended_at=None):
    existing = db.query(Trip).filter(Trip.trip_code == trip_code).first()
    if existing:
        return existing
    trip = Trip(
        id=uid(), trip_code=trip_code,
        truck_id=truck_id,
        start_location_id=start_id,
        end_location_id=end_id,
        status=status,
        started_at=started_at,
        ended_at=ended_at,
    )
    db.add(trip)
    db.flush()
    return trip


def _assign_containers_to_trip(db, trip_id, container_ids):
    for cid in container_ids:
        existing = db.query(TripContainerMap).filter(
            TripContainerMap.trip_id == trip_id,
            TripContainerMap.container_id == cid,
        ).first()
        if not existing:
            db.add(TripContainerMap(id=uid(), trip_id=trip_id, container_id=cid))


def _create_checkpoints(db, trip, checkpoints_data, reached_by_user_id):
    for seq, (loc, cp_type, cp_status, reached_at) in enumerate(checkpoints_data):
        existing = db.query(TripCheckpoint).filter(
            TripCheckpoint.trip_id == trip.id,
            TripCheckpoint.sequence == float(seq),
        ).first()
        if existing:
            continue
        cp = TripCheckpoint(
            id=uid(), trip_id=trip.id,
            location_id=loc.id,
            sequence=float(seq),
            checkpoint_type=cp_type,
            status=cp_status,
            reached_at=reached_at,
            reached_by_user_id=reached_by_user_id if cp_status == "REACHED" else None,
        )
        db.add(cp)


if __name__ == "__main__":
    seed_database()
