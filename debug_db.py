from db import SessionLocal
from models import *
db = SessionLocal()

print('=== TRIPS ===')
for t in db.query(Trip).all():
    print(f'{t.trip_code} | status={t.status}')
    cps = db.query(TripCheckpoint).filter(TripCheckpoint.trip_id==t.id).order_by(TripCheckpoint.sequence).all()
    for cp in cps:
        loc = db.query(Location).filter(Location.id==cp.location_id).first()
        loc_name = loc.name if loc else '?'
        print(f'  CP#{cp.sequence} {cp.checkpoint_type} | {loc_name} | status={cp.status} | reached={cp.reached_at}')

print('\n=== CONTAINER SCANS ===')
for s in db.query(ContainerScan).all():
    c = db.query(Container).filter(Container.id==s.container_id).first()
    loc = db.query(Location).filter(Location.id==s.location_id).first() if s.location_id else None
    loc_name = loc.name if loc else 'None'
    print(f'scan={s.id[:8]} | {c.container_code} | trip={s.trip_id[:8]} | loc={loc_name} | status={s.status} | meters={s.verified_meters}/{s.total_meters}')

print('\n=== METER VERIFICATIONS ===')
for v in db.query(MeterVerification).all():
    m = db.query(Meter).filter(Meter.id==v.meter_id).first()
    print(f'meter={m.meter_id} | scan={v.container_scan_id[:8]} | status={v.status}')

print('\n=== METER EVENTS ===')
for e in db.query(MeterEvent).order_by(MeterEvent.created_at.desc()).limit(10).all():
    m = db.query(Meter).filter(Meter.id==e.meter_id).first()
    loc = db.query(Location).filter(Location.id==e.location_id).first() if e.location_id else None
    loc_name = loc.name if loc else 'None'
    print(f'{m.meter_id} | {e.event_type} | loc={loc_name} | lat={e.latitude} | lon={e.longitude} | trip={e.trip_id}')
