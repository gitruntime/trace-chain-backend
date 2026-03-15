"""Check all seeded scenarios in the database."""
from db import SessionLocal
from models import *
from sqlalchemy import func

db = SessionLocal()

print("=" * 60)
print("TRACECHAIN v3.0.0 — SEEDED SCENARIO DATA")
print("=" * 60)

print("\n=== USERS (Login Credentials) ===")
for u in db.query(User).all():
    locs = db.query(UserLocationMap).filter_by(user_id=u.id).count()
    print(f"  {u.username:20s} | role={u.role:22s} | locations={locs}")

print("\n=== LOCATIONS ===")
for l in db.query(Location).all():
    print(f"  {l.name:30s} ({l.location_type})")

print(f"\n=== METERS: {db.query(Meter).count()} total ===")
for s, c in db.query(Meter.status, func.count(Meter.id)).group_by(Meter.status).all():
    print(f"  {s}: {c}")

print(f"\n=== METER BOXES: {db.query(MeterBox).count()} total ===")
for s, c in db.query(MeterBox.status, func.count(MeterBox.id)).group_by(MeterBox.status).all():
    print(f"  {s}: {c}")

print("\n=== CONTAINERS ===")
for cont in db.query(Container).all():
    box_count = db.query(ContainerBoxMap).filter_by(container_id=cont.id).count()
    seal_count = db.query(ContainerSeal).filter_by(container_id=cont.id).count()
    print(f"  {cont.container_code:10s} | status={cont.status:10s} | boxes={box_count} | seals={seal_count}")

print("\n=== CONTAINER SEALS ===")
for s in db.query(ContainerSeal).all():
    cont = db.query(Container).get(s.container_id)
    print(f"  {s.seal_number:20s} | {cont.container_code:10s} | status={s.status:10s} | verified={s.verified_count}x")

print("\n=== TRUCKS ===")
for t in db.query(Truck).all():
    print(f"  {t.truck_code:10s} | {t.driver_name or '-':20s} | {t.driver_phone or '-'}")

print("\n=== TRIPS ===")
for t in db.query(Trip).all():
    cp_count = db.query(TripCheckpoint).filter_by(trip_id=t.id).count()
    cont_count = db.query(TripContainerMap).filter_by(trip_id=t.id).count()
    print(f"  {t.trip_code:12s} | status={t.status:12s} | checkpoints={cp_count} | containers={cont_count}")

print(f"\n=== EVENTS: {db.query(MeterEvent).count()} total ===")
for et, c in db.query(MeterEvent.event_type, func.count(MeterEvent.id)).group_by(MeterEvent.event_type).all():
    print(f"  {et:20s}: {c}")

print("\n=== ALERTS ===")
for a in db.query(Alert).all():
    print(f"  [{a.severity:8s}] {a.alert_type:20s}: {a.message[:60]} (resolved={a.resolved})")

print(f"\n=== CONTAINER SCANS ===")
for cs in db.query(ContainerScan).all():
    cont = db.query(Container).get(cs.container_id)
    print(f"  {cont.container_code:10s} | seal_verified={cs.seal_verified} | status={cs.status}")

db.close()
print("\nDone.")
