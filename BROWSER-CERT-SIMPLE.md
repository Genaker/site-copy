# Simple Browser Certificate Fix

## Quick Solutions (No "Advanced" Button Needed)

### Option 1: Use HTTP Instead (Easiest)

Just use HTTP - no certificate issues:

```bash
# Start HTTP server (no certificate needed)
./server-go --port 8000 --dir ./test_output/web

# Access at:
http://localhost:8000/
```

**Note:** HTTP is fine for local development. You'll still get great performance with the Go server.

### Option 2: Use IP Address Directly

Try accessing via IP instead of localhost:

```
https://127.0.0.1:8443/
```

Some browsers handle IP addresses differently than hostnames.

### Option 3: Add Certificate Exception Manually

**Chrome/Edge:**
1. Click anywhere on the warning page
2. Type `thisisunsafe` (no spaces, no quotes)
3. The page will load immediately

**Firefox:**
1. Click "Advanced" (if visible) or look for "Exception" link
2. Or go to: `about:preferences#privacy` → Certificates → View Certificates → Servers → Add Exception
3. Enter: `localhost:8443` or `127.0.0.1:8443`

**Safari:**
1. Double-click the certificate in Keychain Access
2. Expand "Trust"
3. Set "When using this certificate" to "Always Trust"

### Option 4: Disable Certificate Validation (Development Only)

**Chrome/Edge (Windows/Linux):**
```bash
# Start Chrome with flag (close all Chrome windows first)
chrome.exe --ignore-certificate-errors --ignore-ssl-errors --user-data-dir="C:\temp\chrome_dev"
```

**Chrome/Edge (Mac):**
```bash
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome --ignore-certificate-errors --ignore-ssl-errors --user-data-dir="/tmp/chrome_dev"
```

**Firefox:**
1. Go to `about:config`
2. Search for `security.tls.insecure_fallback_hosts`
3. Add `localhost` and `127.0.0.1`

## Recommended: Just Use HTTP

For local development, HTTP is perfectly fine:

```bash
# Fast HTTP server (no certificate issues)
./server-go --port 8000 --dir ./test_output/web --dev

# Access at:
http://localhost:8000/
```

The Go server is still very fast with HTTP, and you avoid all certificate issues.

## Why HTTPS for Local Development?

HTTPS is mainly useful for:
- Testing HTTP/2 (requires HTTPS)
- Testing production-like environment
- Testing secure features

For simple static file serving, HTTP works great!


