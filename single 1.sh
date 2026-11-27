#!/bin/bash
# Single lookups against the local encrypted tunnel.
# Start the tunnel first:  python3 tunnel.py

BASE="http://127.0.0.1:5000"
PHONE="${1:-7042229574}"

echo "=== name ==="
curl -s -X POST "$BASE/php_gateway/api/mob_to_name/" \
  -H "Content-Type: application/json" \
  --data-raw "{\"mobile_number\":\"$PHONE\"}"
echo

echo "=== upi ids ==="
curl -s -X POST "$BASE/php_gateway/api/mob_to_upi/" \
  -H "Content-Type: application/json" \
  --data-raw "{\"mobile_number\":\"$PHONE\"}"
echo

echo "=== full ==="
curl -s -X POST "$BASE/php_gateway/api/mob_to_full/" \
  -H "Content-Type: application/json" \
  --data-raw "{\"mobile_number\":\"$PHONE\"}"
echo
