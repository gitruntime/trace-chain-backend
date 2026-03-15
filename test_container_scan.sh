#!/bin/bash
# =============================================================
# TraceChain Container Scan + Meter Verification Test
# Flow: scan containers at checkpoints → verify meters inside
# =============================================================

BASE="http://localhost:8000"
H="Content-Type: application/json"

echo "============================================"
echo "  Container Scan + Meter Verification Test"
echo "============================================"
echo ""

# Step 0: Login
echo ">>> Step 0: Login as operator1"
TOKEN=$(curl -s $BASE/api/auth/login -H "$H" \
  -d '{"username":"operator1","password":"operator123"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
A="Authorization: Bearer $TOKEN"
echo "    Token: ${TOKEN:0:20}..."
echo ""

# Step 1: Get trip and start it
echo ">>> Step 1: Get trip & start it"
TRIP_ID=$(curl -s "$BASE/api/trips/" -H "$A" | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['id'])")
TRIP_CODE=$(curl -s "$BASE/api/trips/" -H "$A" | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['trip_code'])")
echo "    Trip: $TRIP_CODE ($TRIP_ID)"

curl -s -X POST "$BASE/api/trips/$TRIP_ID/start" -H "$A" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Started: {d[\"trip_code\"]} → {d[\"status\"]}')
"
echo ""

# Step 2: Get checkpoints and containers
echo ">>> Step 2: Get checkpoints & containers"
CHECKPOINTS=$(curl -s "$BASE/api/trips/$TRIP_ID/checkpoints" -H "$A")
echo "$CHECKPOINTS" | python3 -c "
import sys,json
for cp in json.load(sys.stdin):
    loc = cp['location']['name'] if cp.get('location') else '?'
    print(f'    [{cp[\"checkpoint_type\"]:8}] {loc:25} → {cp[\"status\"]}')
"
echo ""

CONTAINERS=$(curl -s "$BASE/api/trips/$TRIP_ID/containers" -H "$A")
echo "$CONTAINERS" | python3 -c "
import sys,json
for c in json.load(sys.stdin):
    print(f'    Container: {c[\"container_code\"]} ({c[\"id\"][:8]}...)')
"
echo ""

# Get IDs we need
DELHI_LOC=$(echo "$CHECKPOINTS" | python3 -c "import sys,json; print([c for c in json.load(sys.stdin) if c['checkpoint_type']=='START'][0]['location_id'])")
JAIPUR_LOC=$(echo "$CHECKPOINTS" | python3 -c "import sys,json; cps=[c for c in json.load(sys.stdin) if c['checkpoint_type']=='WAYPOINT']; print(cps[0]['location_id'])")
AHMEDABAD_LOC=$(echo "$CHECKPOINTS" | python3 -c "import sys,json; print([c for c in json.load(sys.stdin) if c['checkpoint_type']=='END'][0]['location_id'])")
CNT1=$(echo "$CONTAINERS" | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['id'])")
CNT1_CODE=$(echo "$CONTAINERS" | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['container_code'])")
CNT2=$(echo "$CONTAINERS" | python3 -c "import sys,json; print(json.load(sys.stdin)[1]['id'])")
CNT2_CODE=$(echo "$CONTAINERS" | python3 -c "import sys,json; print(json.load(sys.stdin)[1]['container_code'])")

# Step 3: SCAN container 1 at Delhi (START)
echo ">>> Step 3: SCAN container $CNT1_CODE at Delhi Factory (START)"
SCAN1=$(curl -s -X POST "$BASE/api/events/container-scan" -H "$A" -H "$H" \
  -d "{\"container_id\":\"$CNT1\",\"location_id\":\"$DELHI_LOC\",\"latitude\":28.6139,\"longitude\":77.2090}")
echo "$SCAN1" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Trip: {d.get(\"trip_code\",\"?\")} | Checkpoint: {d.get(\"checkpoint_reached\",\"none\")}')
print(f'    Status change: {d.get(\"trip_status_changed\",\"none\")}')
print(f'    Container scan ID: {d.get(\"container_scan_id\",\"?\")[:8]}...')
print(f'    Meters to verify: {d.get(\"total_meters\",0)}')
meters = d.get('meters_to_verify',[])
for m in meters:
    print(f'      - {m[\"meter_id\"]} ({m[\"status\"]})')
"
SCAN1_ID=$(echo "$SCAN1" | python3 -c "import sys,json; print(json.load(sys.stdin)['container_scan_id'])")
echo ""

# Step 4: Verify meters in container 1 at Delhi
echo ">>> Step 4: Verify meters inside $CNT1_CODE"
METERS_TO_VERIFY=$(echo "$SCAN1" | python3 -c "import sys,json; d=json.load(sys.stdin); [print(m['meter_id']) for m in d.get('meters_to_verify',[])]")

for METER_ID in $METERS_TO_VERIFY; do
  echo "    Scanning meter $METER_ID..."
  curl -s -X POST "$BASE/api/events/meter-verify/$SCAN1_ID" -H "$A" -H "$H" \
    -d "{\"meter_id\":\"$METER_ID\"}" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'      → {d.get(\"status\",\"?\")} | {d.get(\"message\",\"\")}')
"
done
echo ""

# Step 5: Check container scan status
echo ">>> Step 5: Container scan status after meter verification"
curl -s "$BASE/api/events/container-scan/$SCAN1_ID" -H "$A" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Container: {d[\"container_code\"]} | Status: {d[\"status\"]}')
print(f'    Meters: {d[\"verified_meters\"]}/{d[\"total_meters\"]}')
for m in d.get('meters',[]):
    print(f'      {m[\"meter_id\"]:20} → {m[\"status\"]}')
"
echo ""

# Step 6: SCAN container 2 at Delhi too
echo ">>> Step 6: SCAN container $CNT2_CODE at Delhi (same checkpoint)"
SCAN2=$(curl -s -X POST "$BASE/api/events/container-scan" -H "$A" -H "$H" \
  -d "{\"container_id\":\"$CNT2\",\"location_id\":\"$DELHI_LOC\"}")
echo "$SCAN2" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Message: {d.get(\"message\",\"\")}')
print(f'    Meters to verify: {d.get(\"total_meters\",0)}')
"
echo ""

# Step 7: Check trip verification summary
echo ">>> Step 7: Trip verification summary"
curl -s "$BASE/api/trips/$TRIP_ID/verification" -H "$A" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Trip: {d[\"trip_code\"]} | Status: {d[\"status\"]}')
print(f'    Containers: {d[\"total_containers\"]} | Meters: {d[\"total_meters\"]}')
print()
for cp in d['checkpoints']:
    name = cp['location_name'] or cp['checkpoint_type']
    print(f'    [{cp[\"checkpoint_type\"]:8}] {name:25} | {cp[\"checkpoint_status\"]:7} | Scanned: {cp[\"containers_scanned\"]}/{cp[\"containers_total\"]} containers, {cp[\"meters_verified\"]}/{cp[\"meters_total\"]} meters')
"
echo ""

# Step 8: SCAN container at Jaipur (WAYPOINT)
echo ">>> Step 8: SCAN container $CNT1_CODE at Jaipur (WAYPOINT)"
curl -s -X POST "$BASE/api/events/container-scan" -H "$A" -H "$H" \
  -d "{\"container_id\":\"$CNT1\",\"location_id\":\"$JAIPUR_LOC\"}" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Checkpoint: {d.get(\"checkpoint_reached\",\"none\")}')
print(f'    Message: {d.get(\"message\",\"\")}')
"
echo ""

# Step 9: SCAN container at Ahmedabad (END, skip Udaipur)
echo ">>> Step 9: SCAN container $CNT1_CODE at Ahmedabad (END — skipping Udaipur!)"
curl -s -X POST "$BASE/api/events/container-scan" -H "$A" -H "$H" \
  -d "{\"container_id\":\"$CNT1\",\"location_id\":\"$AHMEDABAD_LOC\"}" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Checkpoint: {d.get(\"checkpoint_reached\",\"none\")}')
print(f'    Trip status: {d.get(\"trip_status_changed\",\"none\")}')
print(f'    Alerts: {d.get(\"alerts_generated\",[])}')
print(f'    Message: {d.get(\"message\",\"\")}')
"
echo ""

# Step 10: Final verification summary
echo ">>> Step 10: Final trip verification summary"
curl -s "$BASE/api/trips/$TRIP_ID/verification" -H "$A" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Trip: {d[\"trip_code\"]} | Status: {d[\"status\"]}')
print()
for cp in d['checkpoints']:
    name = cp['location_name'] or cp['checkpoint_type']
    print(f'    [{cp[\"checkpoint_type\"]:8}] {name:25} | {cp[\"checkpoint_status\"]:7} | {cp[\"containers_scanned\"]}/{cp[\"containers_total\"]} containers, {cp[\"meters_verified\"]}/{cp[\"meters_total\"]} meters')
"
echo ""

# Step 11: Live trip view
echo ">>> Step 11: Final checkpoint status"
curl -s "$BASE/api/trips/$TRIP_ID/checkpoints" -H "$A" | python3 -c "
import sys,json
for cp in json.load(sys.stdin):
    loc = cp['location']['name'] if cp.get('location') else '?'
    r = f' ({cp[\"reached_at\"][:19]})' if cp.get('reached_at') else ''
    print(f'    [{cp[\"checkpoint_type\"]:8}] {loc:25} → {cp[\"status\"]}{r}')
"
echo ""
echo "============================================"
echo "  Test Complete!"
echo "============================================"
