#!/usr/bin/env python3
"""Test: container scan → MeterEvent creation → dashboard + timeline"""
import requests

BASE = "http://localhost:8000/api"

# Login
r = requests.post(f"{BASE}/auth/login", json={"username": "operator1", "password": "operator123"})
assert r.status_code == 200, f"Login failed: {r.text}"
token = r.json()["access_token"]
h = {"Authorization": f"Bearer {token}"}
print("✅ Login OK")

# Scan CNT-001 at Jaipur
scan = {
    "container_id": "CNT-001",
    "latitude": 26.9124,
    "longitude": 75.7873,
    "notes": "Arrived at Jaipur warehouse"
}
r2 = requests.post(f"{BASE}/events/container-scan", json=scan, headers=h)
print(f"📦 Container Scan: {r2.status_code} → {r2.json()}")

# Scan CNT-002 at Jaipur
scan2 = {
    "container_id": "CNT-002",
    "latitude": 26.9124,
    "longitude": 75.7873,
    "notes": "Second container at Jaipur"
}
r3 = requests.post(f"{BASE}/events/container-scan", json=scan2, headers=h)
print(f"📦 Container Scan 2: {r3.status_code} → {r3.json()}")

# Check timeline for meter MTR-2026-0001 (should be in CNT-001)
r4 = requests.get(f"{BASE}/events/timeline/MTR-2026-0001", headers=h)
events = r4.json()
print(f"\n📍 Timeline for MTR-2026-0001: {len(events)} events")
if isinstance(events, list) and len(events) > 0:
    for e in events:
        if isinstance(e, dict):
            print(f"   {e.get('event_type','?'):20s} | loc={str(e.get('location_name','')):20s} | trip={str(e.get('trip_code','')):15s} | 📦 {str(e.get('container_code','')):8s} | 🚚 {str(e.get('truck_code','')):8s} | {e.get('notes','')}")
        else:
            print(f"   Raw: {e}")
else:
    print(f"   Response: {events}")

# Check dashboard active trips
r5 = requests.get(f"{BASE}/dashboard/active-trips", headers=h)
trips = r5.json()
print(f"\n📊 Active Trips: {len(trips)}")
for t in trips:
    print(f"   {t['trip_code']} | containers: {t.get('containers_scanned',0)}/{t.get('total_containers',0)} | meters: {t.get('verified_meters',0)}/{t.get('total_meters',0)} | last_scan: {t.get('last_scan_location','')}")

# Check dashboard recent events
r6 = requests.get(f"{BASE}/dashboard/recent-events", headers=h)
events2 = r6.json()
print(f"\n📋 Recent Events: {len(events2)}")
for e in events2[:8]:
    print(f"   {e.get('event_type','?'):20s} | meter={str(e.get('meter_code','')):15s} | loc={str(e.get('location_name','')):20s} | trip={str(e.get('trip_code',''))}")

print("\n✅ All tests complete!")
