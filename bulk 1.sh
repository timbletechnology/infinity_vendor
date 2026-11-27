#!/bin/bash
# Bulk name lookup. Usage:  ./bulk.sh numbers.txt
# numbers.txt = one 10-digit mobile per line.

BASE="http://127.0.0.1:5000"
FILE="${1:-numbers.txt}"

if [ ! -f "$FILE" ]; then
  echo "Usage: $0 numbers.txt"
  echo "Create a file with one phone number per line."
  exit 1
fi

while read -r phone; do
  [ -z "$phone" ] && continue
  curl -s -X POST "$BASE/php_gateway/api/mob_to_name/" \
    -H "Content-Type: application/json" \
    --data-raw "{\"mobile_number\":\"$phone\"}"
  echo
done < "$FILE"
