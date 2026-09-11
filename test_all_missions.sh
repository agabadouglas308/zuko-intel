#!/bin/bash
# Test all four mission types end-to-end.

API="http://localhost:8001"

echo "=== Logging in ==="
TOKEN=$(curl -s -X POST $API/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=admin&password=admin123" | python3 -c "import sys, json; print(json.load(sys.stdin)['access_token'])")
if [ -z "$TOKEN" ]; then
    echo "[ERROR] Login failed"
    exit 1
fi
echo "Token OK"

echo ""
echo "=== Creating fresh vehicle ==="
VID=$(curl -s -X POST $API/sim/vehicles \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name": "test_veh_'$RANDOM'"}' | python3 -c "import sys, json; print(json.load(sys.stdin)['vehicle_id'])")
echo "Vehicle: $VID"

run_mission() {
    local TYPE=$1
    local OBJECTIVE=$2
    local PARAMS=$3

    echo ""
    echo "======================================================"
    echo "  Testing mission_type: $TYPE"
    echo "======================================================"

    if [ -n "$PARAMS" ]; then
        PAYLOAD="{\"name\": \"$TYPE test\", \"objective\": \"$OBJECTIVE\", \"vehicle_id\": \"$VID\", \"mission_type\": \"$TYPE\", \"parameters\": $PARAMS, \"use_llm\": false}"
    else
        PAYLOAD="{\"name\": \"$TYPE test\", \"objective\": \"$OBJECTIVE\", \"vehicle_id\": \"$VID\", \"use_llm\": true}"
    fi

    MID=$(curl -s -X POST $API/missions \
        -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
        -d "$PAYLOAD" | python3 -c "import sys, json; print(json.load(sys.stdin).get('id', ''))")
    if [ -z "$MID" ]; then
        echo "[ERROR] Mission creation failed"
        return
    fi
    echo "Mission ID: $MID"

    curl -s -X POST $API/missions/$MID/approve \
        -H "Authorization: Bearer $TOKEN" > /dev/null
    echo "Approved"

    curl -s -X POST $API/missions/$MID/execute-with-token \
        -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
        -d "{\"token\": \"$TOKEN\"}" > /dev/null
    echo "Executing..."

    for i in $(seq 1 60); do
        sleep 2
        STATE=$(curl -s -X GET $API/missions/$MID \
            -H "Authorization: Bearer $TOKEN" | python3 -c "import sys, json; print(json.load(sys.stdin)['state'])")
        if [ "$STATE" = "completed" ]; then
            echo "COMPLETED in $((i*2))s"
            break
        elif [ "$STATE" = "failed" ]; then
            echo "FAILED after $((i*2))s"
            break
        fi
    done

    curl -s -X GET $API/missions/$MID \
        -H "Authorization: Bearer $TOKEN" | python3 -c "
import sys, json
m = json.load(sys.stdin)
print(f\"  final state: {m['state']}\")
print(f\"  tasks in plan: {len(m['plan'])}\")
print(f\"  error: {m.get('error_message') or 'none'}\")
"
}

run_mission "inspect" "Inspect a point 30 meters north" ""

run_mission "patrol" "Patrol a square perimeter" \
    '{"waypoints": [{"x": 30, "y": 0, "z": 20}, {"x": 30, "y": 30, "z": 20}, {"x": 0, "y": 30, "z": 20}], "cruise_alt": 20}'

run_mission "search" "Search a 60x40 meter zone" \
    '{"center": {"x": 0, "y": 0}, "width": 60, "height": 40, "spacing": 20, "cruise_alt": 25}'

run_mission "deliver" "Deliver a package" \
    '{"pickup": {"x": 20, "y": 0, "z": 10}, "dropoff": {"x": 20, "y": 40, "z": 10}, "cruise_alt": 20, "hover_seconds": 3}'

echo ""
echo "======================================================"
echo "  All mission types tested."
echo "======================================================"
