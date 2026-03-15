# seed.py
"""
Seed script to populate TraceChain with rich sample data
including multiple batches, trips at different stages,
container scans, meter verifications, alerts, and a
complete end-to-end test scenario.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from db import SessionLocal, engine
from models import (
    Base, User, Meter, Container, Truck,
    ContainerMeterMap, TruckContainerMap, MeterEvent,
    Location, Trip, TripContainerMap, TripCheckpoint,
    ContainerScan, MeterVerification, Alert,
)
from auth import hash_password
from crypto_qr import generate_meter_qr
from datetime import datetime, timedelta
import uuid
import random


def generate_uuid():
    return str(uuid.uuid4())


def seed_database():
    """Create comprehensive sample data."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    try:
        # Check if already seeded
        if db.query(Meter).count() > 0:
            print("Database already has data. Skipping seed.")
            return

        now = datetime.utcnow()
        print("Seeding database with comprehensive demo data...\n")

        # ─── USERS ──────────────────────────────────────────────
        user_data = [
            ("admin",     "admin123",    "admin",    "Rajesh Kumar",      "rajesh@tracechain.in"),
            ("operator1", "operator123", "operator", "Priya Sharma",      "priya@tracechain.in"),
            ("operator2", "operator123", "operator", "Amit Patel",        "amit@tracechain.in"),
            ("operator3", "operator123", "operator", "Sneha Gupta",       "sneha@tracechain.in"),
            ("auditor",   "auditor123",  "auditor",  "Vikram Singh",      "vikram@tracechain.in"),
            ("auditor2",  "auditor123",  "auditor",  "Meera Joshi",       "meera@tracechain.in"),
        ]
        users = []
        for uname, pwd, role, full_name, email in user_data:
            existing = db.query(User).filter(User.username == uname).first()
            if existing:
                users.append(existing)
            else:
                u = User(
                    id=generate_uuid(), username=uname,
                    password_hash=hash_password(pwd), role=role,
                    full_name=full_name, email=email,
                )
                db.add(u)
                users.append(u)
        db.commit()
        admin, op1, op2, op3, aud1, aud2 = users
        print(f"  ✓ {len(users)} users")

        # ─── LOCATIONS ──────────────────────────────────────────
        location_data = [
            {"name": "Delhi Factory (Noida)",       "type": "FACTORY",      "address": "Sector 62, Noida, UP 201309",           "lat": 28.6270, "lon": 77.3723},
            {"name": "Jaipur Warehouse",            "type": "WAREHOUSE",    "address": "Sitapura Industrial Area, Jaipur 302022","lat": 26.8503, "lon": 75.8125},
            {"name": "Udaipur Field Store",         "type": "FIELD_STORE",  "address": "Hiran Magri, Udaipur 313002",           "lat": 24.5854, "lon": 73.7125},
            {"name": "Ahmedabad Depot",             "type": "DEPOT",        "address": "Naroda GIDC, Ahmedabad 382330",         "lat": 23.0690, "lon": 72.6536},
            {"name": "Mumbai Distribution Center",  "type": "WAREHOUSE",    "address": "Bhiwandi, Thane 421302",                "lat": 19.2813, "lon": 73.0483},
            {"name": "Pune Depot",                  "type": "DEPOT",        "address": "Pimpri-Chinchwad, Pune 411018",         "lat": 18.6279, "lon": 73.8009},
            {"name": "Lucknow Warehouse",           "type": "WAREHOUSE",    "address": "Amausi Industrial Area, Lucknow 226008","lat": 26.8500, "lon": 80.9500},
            {"name": "Chandigarh Field Store",      "type": "FIELD_STORE",  "address": "Industrial Area Phase I, Chandigarh",   "lat": 30.7040, "lon": 76.8012},
            {"name": "Bhopal Depot",                "type": "DEPOT",        "address": "Govindpura Industrial Area, Bhopal",    "lat": 23.2855, "lon": 77.4520},
            {"name": "Indore Warehouse",            "type": "WAREHOUSE",    "address": "Pithampur Industrial Area, Indore",     "lat": 22.6000, "lon": 75.5650},
        ]
        locations = []
        for loc in location_data:
            l = Location(
                id=generate_uuid(), name=loc["name"],
                location_type=loc["type"], address=loc["address"],
                lat=loc["lat"], lon=loc["lon"], active=True,
            )
            db.add(l)
            locations.append(l)
        db.commit()
        # Easy aliases
        delhi, jaipur, udaipur, ahmedabad, mumbai, pune, lucknow, chandigarh, bhopal, indore = locations
        print(f"  ✓ {len(locations)} locations across India")

        # ─── METERS (3 batches, 50 total) ───────────────────────
        batches = [
            ("BATCH-2026-A", 20),   # Batch A — 20 meters
            ("BATCH-2026-B", 20),   # Batch B — 20 meters
            ("BATCH-2026-C", 10),   # Batch C — 10 meters
        ]
        meters = []
        meter_idx = 0
        for batch_id, count in batches:
            for i in range(1, count + 1):
                meter_idx += 1
                mid = f"MTR-2026-{meter_idx:04d}"
                qr_payload, qr_signature = generate_meter_qr(mid, batch_id)
                m = Meter(
                    id=generate_uuid(), meter_id=mid, batch_id=batch_id,
                    qr_payload=qr_payload, qr_signature=qr_signature,
                    status="created", origin_location_id=delhi.id,
                )
                db.add(m)
                meters.append(m)
        db.commit()
        print(f"  ✓ {len(meters)} meters across {len(batches)} batches")

        # ─── CONTAINERS (10) ────────────────────────────────────
        containers = []
        for i in range(1, 11):
            cid = generate_uuid()
            c = Container(
                id=cid, container_code=f"CNT-{i:03d}",
                qr_code=f"tracechain-cnt-{cid[:8]}",
                capacity="25 meters", status="empty",
            )
            db.add(c)
            containers.append(c)
        db.commit()
        print(f"  ✓ {len(containers)} containers")

        # ─── TRUCKS (5) ─────────────────────────────────────────
        truck_info = [
            ("TRK-01", "Ravi Yadav",    "9876543210"),
            ("TRK-02", "Suresh Verma",  "9876543211"),
            ("TRK-03", "Manoj Tiwari",  "9876543212"),
            ("TRK-04", "Deepak Jha",    "9876543213"),
            ("TRK-05", "Karan Mehra",   "9876543214"),
        ]
        trucks = []
        for code, driver, phone in truck_info:
            t = Truck(
                id=generate_uuid(), truck_code=code,
                driver_name=driver, driver_phone=phone,
                status="available",
            )
            db.add(t)
            trucks.append(t)
        db.commit()
        print(f"  ✓ {len(trucks)} trucks with drivers")

        # ─── ASSIGN METERS → CONTAINERS ─────────────────────────
        # Batch A meters (0-19) → Containers 0-3  (5 meters each)
        for i in range(20):
            cidx = i // 5
            db.add(ContainerMeterMap(
                id=generate_uuid(),
                container_id=containers[cidx].id,
                meter_id=meters[i].id,
            ))
            meters[i].status = "assigned"
            containers[cidx].status = "loaded"
        # Batch B meters (20-39) → Containers 4-7  (5 meters each)
        for i in range(20, 40):
            cidx = 4 + (i - 20) // 5
            db.add(ContainerMeterMap(
                id=generate_uuid(),
                container_id=containers[cidx].id,
                meter_id=meters[i].id,
            ))
            meters[i].status = "assigned"
            containers[cidx].status = "loaded"
        # Batch C meters (40-49) → Containers 8-9  (5 meters each)
        for i in range(40, 50):
            cidx = 8 + (i - 40) // 5
            db.add(ContainerMeterMap(
                id=generate_uuid(),
                container_id=containers[cidx].id,
                meter_id=meters[i].id,
            ))
            meters[i].status = "assigned"
            containers[cidx].status = "loaded"
        db.commit()
        print("  ✓ 50 meters assigned to 10 containers (5 per container)")

        # ─── ASSIGN CONTAINERS → TRUCKS ──────────────────────────
        # TRK-01 → CNT-001..004 (Trip 1)
        for i in range(4):
            db.add(TruckContainerMap(id=generate_uuid(), truck_id=trucks[0].id, container_id=containers[i].id))
            containers[i].status = "in_transit"
        trucks[0].status = "in_transit"
        # TRK-02 → CNT-005..007 (Trip 2)
        for i in range(4, 7):
            db.add(TruckContainerMap(id=generate_uuid(), truck_id=trucks[1].id, container_id=containers[i].id))
            containers[i].status = "in_transit"
        trucks[1].status = "in_transit"
        # TRK-03 → CNT-008..009 (Trip 3)
        for i in range(7, 9):
            db.add(TruckContainerMap(id=generate_uuid(), truck_id=trucks[2].id, container_id=containers[i].id))
            containers[i].status = "in_transit"
        trucks[2].status = "loading"
        # TRK-04 → CNT-010 (planned trip)
        db.add(TruckContainerMap(id=generate_uuid(), truck_id=trucks[3].id, container_id=containers[9].id))
        containers[9].status = "loaded"
        trucks[3].status = "loading"
        # TRK-05 stays available
        db.commit()
        print("  ✓ Containers assigned to trucks")

        # ═══════════════════════════════════════════════════════════
        # TRIP 1 — COMPLETED: Delhi → Jaipur → Udaipur → Ahmedabad
        # (Full lifecycle — the "gold standard" scenario)
        # ═══════════════════════════════════════════════════════════
        t1_start = now - timedelta(days=10)
        trip1 = Trip(
            id=generate_uuid(), trip_code="TRIP-2026-001",
            truck_id=trucks[0].id,
            start_location_id=delhi.id, end_location_id=ahmedabad.id,
            planned_route=[jaipur.id, udaipur.id],
            status="COMPLETED",
            started_at=t1_start, ended_at=t1_start + timedelta(days=4),
        )
        db.add(trip1)
        db.flush()
        # Trip 1 containers
        for i in range(4):
            db.add(TripContainerMap(id=generate_uuid(), trip_id=trip1.id, container_id=containers[i].id))
        # Trip 1 checkpoints — all REACHED
        t1_cps = []
        cp_locs = [delhi, jaipur, udaipur, ahmedabad]
        cp_types = ["START", "WAYPOINT", "WAYPOINT", "END"]
        for seq, (loc, ctype) in enumerate(zip(cp_locs, cp_types)):
            cp = TripCheckpoint(
                id=generate_uuid(), trip_id=trip1.id,
                location_id=loc.id, checkpoint_type=ctype,
                sequence=seq, status="REACHED",
                reached_at=t1_start + timedelta(days=seq),
                reached_by_user_id=op1.id,
            )
            db.add(cp)
            t1_cps.append(cp)
        db.flush()

        # Trip 1 — Container scans at each checkpoint
        for cp_idx, cp in enumerate(t1_cps):
            for c_idx in range(4):
                scan = ContainerScan(
                    id=generate_uuid(), trip_id=trip1.id,
                    checkpoint_id=cp.id, container_id=containers[c_idx].id,
                    location_id=cp_locs[cp_idx].id,
                    scanned_by_user_id=op1.id,
                    status="VERIFIED", total_meters=5, verified_meters=5,
                    scanned_at=cp.reached_at + timedelta(minutes=15 + c_idx * 5),
                )
                db.add(scan)
                db.flush()
                # Verify each meter in this container
                start_m = c_idx * 5
                for m_idx in range(start_m, start_m + 5):
                    db.add(MeterVerification(
                        id=generate_uuid(), container_scan_id=scan.id,
                        meter_id=meters[m_idx].id, verified_by_user_id=op1.id,
                        status="PRESENT",
                        verified_at=scan.scanned_at + timedelta(minutes=m_idx - start_m),
                    ))

        # Trip 1 — Meter events (full lifecycle for all 20 meters)
        event_chain = ["WAREHOUSE_OUT", "CHECKPOINT_SCAN", "CHECKPOINT_SCAN", "FIELDSTORE_IN", "SITE_SCAN", "COMMISSIONED"]
        event_times = [t1_start, t1_start + timedelta(days=1), t1_start + timedelta(days=2),
                       t1_start + timedelta(days=3), t1_start + timedelta(days=5), t1_start + timedelta(days=7)]
        event_locs = [delhi, jaipur, udaipur, ahmedabad, ahmedabad, ahmedabad]
        for m_idx in range(20):
            for ev_idx, (etype, etime, eloc) in enumerate(zip(event_chain, event_times, event_locs)):
                db.add(MeterEvent(
                    id=generate_uuid(), meter_id=meters[m_idx].id,
                    event_type=etype, user_id=op1.id, user_role="operator",
                    latitude=eloc.lat + random.uniform(-0.005, 0.005),
                    longitude=eloc.lon + random.uniform(-0.005, 0.005),
                    location_id=eloc.id, trip_id=trip1.id,
                    notes=f"{etype} at {eloc.name}",
                    created_at=etime + timedelta(hours=m_idx * 0.1),
                ))
            meters[m_idx].status = "commissioned"
        db.commit()
        print("  ✓ TRIP-2026-001: Delhi → Jaipur → Udaipur → Ahmedabad  [COMPLETED]  (4 containers, 20 meters, full scans)")

        # ═══════════════════════════════════════════════════════════
        # TRIP 2 — IN_TRANSIT: Delhi → Lucknow → Bhopal → Mumbai
        # (Currently at Lucknow — 1 of 3 checkpoints done)
        # ═══════════════════════════════════════════════════════════
        t2_start = now - timedelta(days=3)
        trip2 = Trip(
            id=generate_uuid(), trip_code="TRIP-2026-002",
            truck_id=trucks[1].id,
            start_location_id=delhi.id, end_location_id=mumbai.id,
            planned_route=[lucknow.id, bhopal.id],
            status="IN_TRANSIT", current_location_id=lucknow.id,
            started_at=t2_start,
        )
        db.add(trip2)
        db.flush()
        for i in range(4, 7):
            db.add(TripContainerMap(id=generate_uuid(), trip_id=trip2.id, container_id=containers[i].id))
        # Checkpoints
        t2_cp_data = [
            (delhi,    "START",    0, "REACHED", t2_start),
            (lucknow,  "WAYPOINT", 1, "REACHED", t2_start + timedelta(days=1, hours=8)),
            (bhopal,   "WAYPOINT", 2, "PENDING", None),
            (mumbai,   "END",      3, "PENDING", None),
        ]
        t2_cps = []
        for loc, ctype, seq, status, reached in t2_cp_data:
            cp = TripCheckpoint(
                id=generate_uuid(), trip_id=trip2.id,
                location_id=loc.id, checkpoint_type=ctype,
                sequence=seq, status=status, reached_at=reached,
                reached_by_user_id=op2.id if reached else None,
            )
            db.add(cp)
            t2_cps.append(cp)
        db.flush()

        # Scans at Delhi (all 3 containers verified)
        for c_idx in range(4, 7):
            scan = ContainerScan(
                id=generate_uuid(), trip_id=trip2.id,
                checkpoint_id=t2_cps[0].id, container_id=containers[c_idx].id,
                location_id=delhi.id, scanned_by_user_id=op2.id,
                status="VERIFIED", total_meters=5, verified_meters=5,
                scanned_at=t2_start + timedelta(minutes=10 + (c_idx - 4) * 5),
            )
            db.add(scan)
            db.flush()
            start_m = c_idx * 5
            for m_idx in range(start_m, start_m + 5):
                db.add(MeterVerification(
                    id=generate_uuid(), container_scan_id=scan.id,
                    meter_id=meters[m_idx].id, verified_by_user_id=op2.id,
                    status="PRESENT",
                ))

        # Scans at Lucknow (2 containers verified, 1 PARTIAL — 1 meter DAMAGED)
        for c_idx in range(4, 7):
            start_m = c_idx * 5
            if c_idx == 6:  # Last container has a damaged meter
                scan = ContainerScan(
                    id=generate_uuid(), trip_id=trip2.id,
                    checkpoint_id=t2_cps[1].id, container_id=containers[c_idx].id,
                    location_id=lucknow.id, scanned_by_user_id=op2.id,
                    status="PARTIAL", total_meters=5, verified_meters=4,
                    scanned_at=t2_cps[1].reached_at + timedelta(minutes=30),
                )
                db.add(scan)
                db.flush()
                for m_idx in range(start_m, start_m + 4):
                    db.add(MeterVerification(
                        id=generate_uuid(), container_scan_id=scan.id,
                        meter_id=meters[m_idx].id, verified_by_user_id=op2.id,
                        status="PRESENT",
                    ))
                # Damaged meter
                db.add(MeterVerification(
                    id=generate_uuid(), container_scan_id=scan.id,
                    meter_id=meters[start_m + 4].id, verified_by_user_id=op2.id,
                    status="DAMAGED", notes="LCD screen cracked, possible transit damage",
                ))
            else:
                scan = ContainerScan(
                    id=generate_uuid(), trip_id=trip2.id,
                    checkpoint_id=t2_cps[1].id, container_id=containers[c_idx].id,
                    location_id=lucknow.id, scanned_by_user_id=op2.id,
                    status="VERIFIED", total_meters=5, verified_meters=5,
                    scanned_at=t2_cps[1].reached_at + timedelta(minutes=10 + (c_idx - 4) * 5),
                )
                db.add(scan)
                db.flush()
                for m_idx in range(start_m, start_m + 5):
                    db.add(MeterVerification(
                        id=generate_uuid(), container_scan_id=scan.id,
                        meter_id=meters[m_idx].id, verified_by_user_id=op2.id,
                        status="PRESENT",
                    ))

        # Events for trip 2 meters
        for m_idx in range(20, 35):
            db.add(MeterEvent(
                id=generate_uuid(), meter_id=meters[m_idx].id,
                event_type="WAREHOUSE_OUT", user_id=op2.id, user_role="operator",
                latitude=delhi.lat, longitude=delhi.lon,
                location_id=delhi.id, trip_id=trip2.id,
                notes="Dispatched from Delhi factory",
                created_at=t2_start + timedelta(hours=m_idx * 0.05),
            ))
            db.add(MeterEvent(
                id=generate_uuid(), meter_id=meters[m_idx].id,
                event_type="CHECKPOINT_SCAN", user_id=op2.id, user_role="operator",
                latitude=lucknow.lat, longitude=lucknow.lon,
                location_id=lucknow.id, trip_id=trip2.id,
                notes="Scanned at Lucknow waypoint",
                created_at=t2_cps[1].reached_at + timedelta(hours=m_idx * 0.05),
            ))
            meters[m_idx].status = "in_transit"
        db.commit()
        print("  ✓ TRIP-2026-002: Delhi → Lucknow → Bhopal → Mumbai    [IN_TRANSIT] (at Lucknow, 1 damaged meter)")

        # ═══════════════════════════════════════════════════════════
        # TRIP 3 — PLANNED: Delhi → Chandigarh → Indore → Pune
        # (Not yet started)
        # ═══════════════════════════════════════════════════════════
        trip3 = Trip(
            id=generate_uuid(), trip_code="TRIP-2026-003",
            truck_id=trucks[2].id,
            start_location_id=delhi.id, end_location_id=pune.id,
            planned_route=[chandigarh.id, indore.id],
            status="PLANNED",
        )
        db.add(trip3)
        db.flush()
        for i in range(7, 9):
            db.add(TripContainerMap(id=generate_uuid(), trip_id=trip3.id, container_id=containers[i].id))
        for seq, (loc, ctype) in enumerate([(delhi, "START"), (chandigarh, "WAYPOINT"), (indore, "WAYPOINT"), (pune, "END")]):
            db.add(TripCheckpoint(
                id=generate_uuid(), trip_id=trip3.id,
                location_id=loc.id, checkpoint_type=ctype,
                sequence=seq, status="PENDING",
            ))
        db.commit()
        print("  ✓ TRIP-2026-003: Delhi → Chandigarh → Indore → Pune   [PLANNED]    (2 containers, awaiting dispatch)")

        # ═══════════════════════════════════════════════════════════
        # TRIP 4 — CANCELLED trip (for dashboard stats)
        # ═══════════════════════════════════════════════════════════
        trip4 = Trip(
            id=generate_uuid(), trip_code="TRIP-2026-004",
            truck_id=trucks[4].id,
            start_location_id=mumbai.id, end_location_id=pune.id,
            planned_route=[],
            status="CANCELLED",
            started_at=now - timedelta(days=15),
            ended_at=now - timedelta(days=14),
        )
        db.add(trip4)
        db.commit()
        print("  ✓ TRIP-2026-004: Mumbai → Pune                        [CANCELLED]")

        # ─── EXTRA EVENTS for unassigned / edge-case meters ─────
        # Meters 40-44 in containers but no trip — warehouse events only
        for m_idx in range(40, 45):
            db.add(MeterEvent(
                id=generate_uuid(), meter_id=meters[m_idx].id,
                event_type="WAREHOUSE_OUT", user_id=op3.id, user_role="operator",
                latitude=delhi.lat, longitude=delhi.lon,
                location_id=delhi.id,
                notes="Moved to loading bay, pending trip assignment",
                created_at=now - timedelta(days=1, hours=m_idx - 40),
            ))
        # Meters 45-49 still in factory — created only
        db.commit()
        print("  ✓ Extra events for edge-case meters")

        # ─── ALERTS ─────────────────────────────────────────────
        alerts_data = [
            {
                "alert_type": "damaged_meter",
                "severity": "critical",
                "meter_id": meters[34].id,  # The damaged meter from trip 2
                "trip_id": trip2.id,
                "message": f"Meter {meters[34].meter_id} reported DAMAGED at Lucknow checkpoint — LCD screen cracked",
                "resolved": "false",
                "created_at": t2_cps[1].reached_at + timedelta(minutes=35),
            },
            {
                "alert_type": "missing_commission",
                "severity": "warning",
                "meter_id": meters[0].id,
                "trip_id": trip1.id,
                "message": f"Meter {meters[0].meter_id} had SITE_SCAN 7+ days ago but commissioning was late",
                "resolved": "true",
                "created_at": now - timedelta(days=5),
                "resolved_at": now - timedelta(days=3),
            },
            {
                "alert_type": "checkpoint_delay",
                "severity": "warning",
                "trip_id": trip2.id,
                "message": f"Trip TRIP-2026-002 overdue at Bhopal checkpoint — expected arrival was {(now - timedelta(days=1)).strftime('%d %b %Y')}",
                "resolved": "false",
                "created_at": now - timedelta(hours=6),
            },
            {
                "alert_type": "unassigned_transit",
                "severity": "warning",
                "container_id": containers[9].id,
                "message": f"Container CNT-010 loaded on TRK-04 but not assigned to any trip",
                "resolved": "false",
                "created_at": now - timedelta(hours=12),
            },
            {
                "alert_type": "route_deviation",
                "severity": "critical",
                "trip_id": trip2.id,
                "message": "Trip TRIP-2026-002 GPS shows truck 45km off planned route near Kanpur",
                "resolved": "true",
                "created_at": now - timedelta(days=2, hours=5),
                "resolved_at": now - timedelta(days=2, hours=3),
            },
            {
                "alert_type": "empty_container_on_truck",
                "severity": "info",
                "container_id": containers[9].id,
                "truck_id": None,
                "message": "Container CNT-010 shows loaded status but truck TRK-04 hasn't departed yet",
                "resolved": "false",
                "created_at": now - timedelta(hours=8),
            },
        ]
        for a in alerts_data:
            db.add(Alert(
                id=generate_uuid(),
                alert_type=a["alert_type"],
                severity=a["severity"],
                meter_id=a.get("meter_id"),
                container_id=a.get("container_id"),
                trip_id=a.get("trip_id"),
                message=a["message"],
                resolved=a.get("resolved", "false"),
                created_at=a.get("created_at", now),
                resolved_at=a.get("resolved_at"),
            ))
        db.commit()
        print(f"  ✓ {len(alerts_data)} alerts (2 resolved, 4 active)")

        # ═══════════════════════════════════════════════════════════
        # TEST SCENARIO — "Full Lifecycle Demo"
        # Walk-through: newly manufactured meter from factory to
        # commissioned at a customer site, with every event tracked.
        # ═══════════════════════════════════════════════════════════
        print("\n  ═══ TEST SCENARIO: Full Meter Lifecycle ═══")
        test_meter = meters[0]  # MTR-2026-0001 from completed trip
        print(f"  Meter:     {test_meter.meter_id}")
        print(f"  Batch:     {test_meter.batch_id}")
        print(f"  Status:    {test_meter.status}")
        print(f"  Trip:      TRIP-2026-001 (COMPLETED)")
        print(f"  Route:     Delhi Factory → Jaipur → Udaipur → Ahmedabad Depot")
        print(f"  Events:    WAREHOUSE_OUT → CHECKPOINT_SCAN (Jaipur) → CHECKPOINT_SCAN (Udaipur)")
        print(f"             → FIELDSTORE_IN (Ahmedabad) → SITE_SCAN → COMMISSIONED")
        print(f"  Container: CNT-001 (verified at all 4 checkpoints)")
        print(f"  Truck:     TRK-01 (driver: Ravi Yadav)")
        print(f"  Scans:     4 checkpoint scans, all 5 meters verified PRESENT each time")
        print(f"  Alerts:    1 resolved (late commissioning warning)")
        print(f"")
        print(f"  To test this scenario via API:")
        print(f"    1. Login:  POST /api/auth/login  {{username: admin, password: admin123}}")
        print(f"    2. Meters: GET  /api/meters       — see MTR-2026-0001 status=commissioned")
        print(f"    3. Trip:   GET  /api/trips         — see TRIP-2026-001 status=COMPLETED")
        print(f"    4. Events: GET  /api/events        — see full chain for MTR-2026-0001")
        print(f"    5. Alerts: GET  /api/alerts        — see resolved + active alerts")
        print(f"    6. Dash:   GET  /api/dashboard/stats — aggregate counts")

        print("\n═══════════════════════════════════════════════════════════")
        print("✅  Database seeded successfully!")
        print("═══════════════════════════════════════════════════════════")
        print("\nCredentials:")
        print("  Admin:      admin     / admin123")
        print("  Operators:  operator1 / operator123  (Priya Sharma)")
        print("              operator2 / operator123  (Amit Patel)")
        print("              operator3 / operator123  (Sneha Gupta)")
        print("  Auditors:   auditor   / auditor123   (Vikram Singh)")
        print("              auditor2  / auditor123   (Meera Joshi)")
        print("\nData summary:")
        print(f"  {len(meters)} meters  |  {len(containers)} containers  |  {len(trucks)} trucks")
        print(f"  {len(locations)} locations  |  4 trips  |  {len(alerts_data)} alerts")
        print(f"  Trip statuses: 1 COMPLETED, 1 IN_TRANSIT, 1 PLANNED, 1 CANCELLED")

    finally:
        db.close()


if __name__ == "__main__":
    seed_database()
