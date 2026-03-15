#!/usr/bin/env python3
"""Quick end-to-end test: scan containers at checkpoints and verify dashboard."""
import requests
import json

BASE = "http://localhost:8000/api"

# Login
r = requests.post(f"{BASE}/auth/login", json={"username": "operator1", "password": "operator123"})
token = r.json()["access_token"]
headers = {"Authorization": f"Bearer {token}"}

def scan(container, lat, lon):
    r = requests.post(f"{BASE}/events/container-scan", headers=headers, json={
        "container_id": container, "latitude": lat, "longitude": lon
    })
    d = r.json()
    print(f"  {container}: checkpoint={d.get('checkpoint_reached')}, trip_changed={d.get('trip_status_changed')}, already={d.get('already_scanned')}")
    return d

# Jaipur coordinates
print("=== Scan 3 containers at Jaipur ===")
scan("CNT-001", 26.9124, 75.7873)
scan("CNT-002", 26.9124, 75.7873)
scan("CNT-003", 26.9124, 75.7873)

# Ahmedabad coordinates  
print("\n=== Scan 3 containers at Ahmedabad ===")
r1 = scan("CNT-001", 23.0225, 72.5714)
r2 = scan("CNT-002", 23.0225, 72.5714)
r3 = scan("CNT-003", 23.0225, 72.5714)

# Check dashboard
print("\n=== Dashboard API ===")
admin_r = requests.post(f"{BASE}/auth/login", json={"username": "admin", "password": "admin123"})
admin_token = admin_r.json()["access_token"]
admin_headers = {"Authorization": f"Bearer {admin_token}"}

trips = requests.get(f"{BASE}/dashboard/active-trips", headers=admin_headers).json()
if trips:
    t = trips[0]
    print(f"Trip: {t['trip_code']} status={t['status']} progress={t['progress_percent']}%")
    print(f"  Checkpoints: {t['reached_checkpoints']}/{t['total_checkpoints']}")
    print(f"  Containers: {t.get('containers_scanned',0)}/{t['total_containers']}")
    print(f"  Meters: {t.get('verified_meters',0)}/{t.get('total_meters',0)}")
    for cp in t.get("checkpoints", []):
        print(f"  CP: {cp['name']} [{cp['type']}] = {cp['status']}")
    for cs in t.get("container_scans", []):
        print(f"  Scan: {cs['container_code']} @ {cs.get('location','?')} = {cs['status']}")
else:
    # Maybe trip completed - check stats
    stats = requests.get(f"{BASE}/dashboard/stats", headers=admin_headers).json()
    print(f"No active trips (trips_by_status: {stats.get('trips_by_status')})")

# Duplicate test
print("\n=== Duplicate scan test ===")
dup = scan("CNT-001", 26.9124, 75.7873)
print(f"  Duplicate? {dup.get('already_scanned')}")
