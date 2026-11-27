# ByteInfra Labs — Encrypted API Client

**Client:** Timble  
**Server:** `https://byteinfralabs.com`  
**Tunnel:** `http://127.0.0.1:5000`

This package opens an encrypted tunnel on your machine. You send **plain JSON** to `127.0.0.1`. The tunnel encrypts every request (XOR + HMAC-SHA256) before it leaves your computer. The hosting provider never sees phone numbers, names, or bank details.

Use **`127.0.0.1`**, not `localhost`. On Windows, `localhost` often resolves to IPv6 (`::1`) and the connection is refused.

---

## 1. Requirements

| Software | Notes |
|---|---|
| Python 3.8+ | `python3 --version` or `py --version` |
| pip | comes with Python |
| curl | optional, for testing |

```bash
pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
py -m pip install -r requirements.txt
```

---

## 2. Start the tunnel

From this folder:

```bash
python3 tunnel.py
```

Windows:

```powershell
py tunnel.py
```

Leave this window open. You should see:

```
Pinned Cloudflare IPv4: 104.21.19.221
Checking server connectivity... OK (ok)
Local:   http://127.0.0.1:5000
Remote:  https://byteinfralabs.com
```

Stop it with `Ctrl+C`.

Credentials are already filled in `tunnel.py`. Do not share this zip.

---

## 3. Make requests

Open a **second** terminal. All calls go to `http://127.0.0.1:5000`.  
No `api-key` header. No encryption on your side. **POST + raw JSON only.**

### Phone → name only (fast)

```bash
curl -s -X POST http://127.0.0.1:5000/php_gateway/api/mob_to_name/ \
  -H "Content-Type: application/json" \
  --data-raw '{"mobile_number":"7042229574"}'
```

```json
{"status":"success","mobile_number":"7042229574","name":"SAHIL KHAN","took_ms":482}
```

### Phone → UPI IDs

```bash
curl -s -X POST http://127.0.0.1:5000/php_gateway/api/mob_to_upi/ \
  -H "Content-Type: application/json" \
  --data-raw '{"mobile_number":"7042229574"}'
```

### Phone → full profile (name, bank, all VPAs)

```bash
curl -s -X POST http://127.0.0.1:5000/php_gateway/api/mob_to_full/ \
  -H "Content-Type: application/json" \
  --data-raw '{"mobile_number":"7042229574"}'
```

### VPA → bank details

```bash
curl -s -X POST http://127.0.0.1:5000/php_gateway/api/upi_to_bank/ \
  -H "Content-Type: application/json" \
  --data-raw '{"vpa":"7042229574@ybl"}'
```

### Postman

| Field | Value |
|---|---|
| Method | `POST` |
| URL | `http://127.0.0.1:5000/php_gateway/api/mob_to_name/` |
| Headers | `Content-Type: application/json` |
| Body | **raw** → **JSON** → `{"mobile_number":"7042229574"}` |

Do not use form-data or x-www-form-urlencoded. The tunnel must be running first.

Windows PowerShell (if `curl` is aliased, use `curl.exe`):

```powershell
curl.exe -s -X POST http://127.0.0.1:5000/php_gateway/api/mob_to_name/ `
  -H "Content-Type: application/json" `
  --data-raw "{\"mobile_number\":\"7042229574\"}"
```

---

## 4. Endpoints

| Endpoint | Body | Returns |
|---|---|---|
| `/php_gateway/api/mob_to_name/` | `{"mobile_number":"10 digits"}` | `name` only |
| `/php_gateway/api/mob_to_upi/` | `{"mobile_number":"10 digits"}` | list of UPI IDs |
| `/php_gateway/api/mob_to_full/` | `{"mobile_number":"10 digits"}` | full profile |
| `/php_gateway/api/upi_to_bank/` | `{"vpa":"user@handle"}` | bank / IFSC |

Phone numbers may be `9876543210` or `919876543210`. The last 10 digits are used.

HTTP `200` is used for both `success` and `not_found`. Check the `status` field.

Typical times: name ~0.5–1s, UPI ~1–3s, full ~2–7s, VPA bank ~0.3s.

---

## 5. Bulk lookup

`examples/numbers.txt` — one 10-digit number per line.

```bash
while read phone; do
  curl -s -X POST http://127.0.0.1:5000/php_gateway/api/mob_to_name/ \
    -H "Content-Type: application/json" \
    --data-raw "{\"mobile_number\":\"$phone\"}"
  echo
done < examples/numbers.txt
```

Or run `examples/single.sh` / `examples/bulk.sh`.

---

## 6. Troubleshooting

| Problem | Fix |
|---|---|
| `Connection refused` on `localhost` or `::1` | Use `http://127.0.0.1:5000`. The tunnel binds IPv4 only. |
| `JSON decode error` / `json_invalid` / `Expecting value` | Body was not JSON. Use `--data-raw '{"mobile_number":"..."}'` and header `Content-Type: application/json`. In Postman: Body → raw → JSON. |
| `Use POST with a JSON body, not GET` | Add `-X POST` (curl without `--data-raw` is a GET). |
| `mobile_number is required (10 digits)` | JSON body missing or number shorter than 10 digits. |
| `Address already in use` | Stop the other process on 5000, or `python3 tunnel.py -p 5001`. |
| `Checking server connectivity... Warning` | Confirm `https://byteinfralabs.com/health` opens in a browser. |
| Slow (~25s) responses | Old DNS issue. This zip pins a working Cloudflare IPv4. Restart this `tunnel.py`. |

---

## 7. Security notes

- Keep this zip private. It contains your API credentials.
- Traffic between **your curl and 127.0.0.1** is plaintext (stays on your machine).
- Traffic between **the tunnel and byteinfralabs.com** is encrypted. Phone numbers and names are not visible to the host.
- Do not commit `tunnel.py` to a public repository.

---

ByteInfra Labs · Timble client package
