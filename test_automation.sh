#!/bin/bash
# =============================================================
# TraceChain Automation Test Script
# Tests: trip start → scan-driven checkpoint updates → dashboard
# =============================================================

BASE="http://localhost:8000"
HEADER="Content-Type: application/json"

echo "============================================"
echo "  TraceChain Scan-Driven Automation Test"
echo "============================================"
echo ""

# Step 0: Login
echo ">>> Step 0: Login as operator1"
TOKEN=$(curl -s $BASE/api/auth/login -H "$HEADER" \
  -d '{"username":"operator1","password":"operator123"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
AUTH="Authorization: Bearer $TOKEN"
echo "    Token obtained ✓"
echo ""

# Step 1: Get trip and IDs
echo ">>> Step 1: Get seeded trip data"
TRIP_JSON=$(curl -s "$BASE/api/trips/" -H "$AUTH")
TRIP_ID=$(echo "$TRIP_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['id'])")
TRIP_CODE=$(echo "$TRIP_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['trip_code'])")
START_LOC=$(echo "$TRIP_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['start_location_id'])")
END_LOC=$(echo "$TRIP_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['end_location_id'])")
echo "$TRIP_JSON" | python3 -c "
import sys,json
t=json.load(sys.stdin)[0]
print(f'    Trip: {t[\"trip_code\"]} | Status: {t[\"status\"]}')
print(f'    Route: start → {len(t.get(\"planned_route\") or [])} waypoints → end')
"
echo ""

# Step 2: Get meter IDs (meters assigned to containers on this truck)
echo ">>> Step 2: Get meter for scanning"
METER_ID=$(curl -s "$BASE/api/meters/?limit=1" -H "$AUTH" \
  | python3 -c "import sys,json; m=json.load(sys.stdin)[0]; print(m['meter_id'])")
echo "    Using meter: $METER_ID"
echo ""

# Step 3: Check dashboard before
echo ">>> Step 3: Dashboard BEFORE (trip not started)"
curl -s "$BASE/api/dashboard/stats" -H "$AUTH" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Active trips: {d[\"active_trips\"]}')
print(f'    Trips by status: {d[\"trips_by_status\"]}')
"
echo ""

# Step 4: Start the trip
echo ">>> Step 4: Start trip (creates checkpoints)"
curl -s -X POST "$BASE/api/trips/$TRIP_ID/start" -H "$AUTH" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Trip {d.get(\"trip_code\",\"?\")} → {d.get(\"status\",d.get(\"detail\",\"?\"))}')
"
echo ""

# Step 5: Show checkpoints
echo ">>> Step 5: Checkpoints created"
CHECKPOINTS=$(curl -s "$BASE/api/trips/$TRIP_ID/checkpoints" -H "$AUTH")
echo "$CHECKPOINTS" | python3 -c "
import sys,json
cps=json.load(sys.stdin)
for cp in cps:
    loc=cp['location']['name'] if cp.get('location') else '?'
    print(f'    [{cp[\"checkpoint_type\"]:8}] {loc:25} → {cp[\"status\"]}')
"
echo ""

# Step 6: Dashboard after start (should show 1 active trip)
echo ">>> Step 6: Dashboard AFTER start"
curl -s "$BASE/api/dashboard/stats" -H "$AUTH" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Active trips: {d[\"active_trips\"]}')
print(f'    Trips by status: {d[\"trips_by_status\"]}')
"
echo ""
echo ">>> Step 6b: Active trips widget"
curl -s "$BASE/api/dashboard/active-trips" -H "$AUTH" | python3 -c "
import sys,json; trips=json.load(sys.stdin)
for t in trips:
    print(f'    {t[\"trip_code\"]} | {t[\"status\"]} | Progress: {t[\"progress_percent\"]}% ({t[\"reached_checkpoints\"]}/{t[\"total_checkpoints\"]})')
"
echo ""

# Step 7: Get location IDs for scans
DELHI_LOC=$(echo "$CHECKPOINTS" | python3 -c "import sys,json; print([c for c in json.load(sys.stdin) if c['checkpoint_type']=='START'][0]['location_id'])")
JAIPUR_LOC=$(echo "$CHECKPOINTS" | python3 -c "import sys,json; cps=[c for c in json.load(sys.stdin) if c['checkpoint_type']=='WAYPOINT']; print(cps[0]['location_id'])")
AHMEDABAD_LOC=$(echo "$CHECKPOINTS" | python3 -c "import sys,json; print([c for c in json.load(sys.stdin) if c['checkpoint_type']=='END'][0]['location_id'])")

# Step 7: SCAN at Delhi Factory (START checkpoint)
echo ">>> Step 7: SCAN meter at Delhi Factory (START)"
curl -s -X POST "$BASE/api/events/scan" -H "$AUTH" -H "$HEADER" \
  -d "{\"meter_id\":\"$METER_ID\",\"event_type\":\"CHECKPOINT_SCAN\",\"location_id\":\"$DELHI_LOC\",\"latitude\":28.6139,\"longitude\":77.2090,\"notes\":\"Scanned at Delhi gate\"}" \
  | python3 -c "
import sys,json; d=json.load(sys.stdin)
a=d.get('automation',{})
print(f'    Event created: {d[\"event\"][\"id\"][:8]}...')
print(f'    Trip matched:  {a.get(\"trip_code\",\"none\")}')
print(f'    Checkpoint:    {a.get(\"checkpoint_reached\",\"none\")}')
print(f'    Status change: {a.get(\"trip_status_changed\",\"none\")}')
print(f'    Message:       {a.get(\"message\",\"\")}')
"
echo ""

# Step 8: Check live progress
echo ">>> Step 8: Live progress after Delhi scan"
curl -s "$BASE/api/trips/$TRIP_ID/live" -H "$AUTH" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Status: {d[\"status\"]} | Progress: {d[\"progress_percent\"]}%')
print(f'    Current: {d[\"current_checkpoint\"][\"location\"][\"name\"] if d.get(\"current_checkpoint\") and d[\"current_checkpoint\"].get(\"location\") else \"none\"}')
print(f'    Next:    {d[\"next_checkpoint\"][\"location\"][\"name\"] if d.get(\"next_checkpoint\") and d[\"next_checkpoint\"].get(\"location\") else \"none\"}')
for cp in d.get('checkpoints',[]):
    loc=cp['location']['name'] if cp.get('location') else '?'
    print(f'    [{cp[\"checkpoint_type\"]:8}] {loc:25} → {cp[\"status\"]}')
"
echo ""

# Step 9: SCAN at Jaipur Warehouse (WAYPOINT 1)
echo ">>> Step 9: SCAN meter at Jaipur Warehouse (WAYPOINT)"
curl -s -X POST "$BASE/api/events/scan" -H "$AUTH" -H "$HEADER" \
  -d "{\"meter_id\":\"$METER_ID\",\"event_type\":\"CHECKPOINT_SCAN\",\"location_id\":\"$JAIPUR_LOC\",\"latitude\":26.9124,\"longitude\":75.7873,\"notes\":\"Arrived at Jaipur\"}" \
  | python3 -c "
import sys,json; d=json.load(sys.stdin)
a=d.get('automation',{})
print(f'    Checkpoint:    {a.get(\"checkpoint_reached\",\"none\")}')
print(f'    Status change: {a.get(\"trip_status_changed\",\"none\")}')
print(f'    Message:       {a.get(\"message\",\"\")}')
"
echo ""

# Step 10: Dashboard mid-trip 
echo ">>> Step 10: Dashboard mid-trip"
curl -s "$BASE/api/dashboard/active-trips" -H "$AUTH" | python3 -c "
import sys,json; trips=json.load(sys.stdin)
for t in trips:
    print(f'    {t[\"trip_code\"]} | {t[\"status\"]} | Progress: {t[\"progress_percent\"]}% | At: {t.get(\"current_location\",\"?\")}')
"
echo ""

# Step 11: SCAN at Ahmedabad (END) - skipping Udaipur!
echo ">>> Step 11: SCAN meter at Ahmedabad Depot (END) — skipping Udaipur!"
curl -s -X POST "$BASE/api/events/scan" -H "$AUTH" -H "$HEADER" \
  -d "{\"meter_id\":\"$METER_ID\",\"event_type\":\"CHECKPOINT_SCAN\",\"location_id\":\"$AHMEDABAD_LOC\",\"latitude\":23.0225,\"longitude\":72.5714,\"notes\":\"Final delivery at Ahmedabad\"}" \
  | python3 -c "
import sys,json; d=json.load(sys.stdin)
a=d.get('automation',{})
print(f'    Checkpoint:    {a.get(\"checkpoint_reached\",\"none\")}')
print(f'    Status change: {a.get(\"trip_status_changed\",\"none\")}')
print(f'    Alerts:        {a.get(\"alerts_generated\",[])}')
print(f'    Message:       {a.get(\"message\",\"\")}')
"
echo ""

# Step 12: Final checkpoint view
echo ">>> Step 12: Final checkpoint status"
curl -s "$BASE/api/trips/$TRIP_ID/checkpoints" -H "$AUTH" | python3 -c "
import sys,json
cps=json.load(sys.stdin)
for cp in cps:
    loc=cp['location']['name'] if cp.get('location') else '?'
    reached = cp.get('reached_at','')
    if reached:
        reached = f' (at {reached[:19]})'
    print(f'    [{cp[\"checkpoint_type\"]:8}] {loc:25} → {cp[\"status\"]}{reached}')
"
echo ""

# Step 13: Dashboard after completion
echo ">>> Step 13: Dashboard AFTER completion"
curl -s "$BASE/api/dashboard/stats" -H "$AUTH" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'    Active trips: {d[\"active_trips\"]}')
print(f'    Trips by status: {d[\"trips_by_status\"]}')
"
echo ""
echo "============================================"
echo "  Test Complete!"
echo "============================================"
