# Node.js HTTP Server

Fast standalone Node.js server for serving copied web files. Much faster than Python's HTTP server.

## Quick Start

```bash
# Install dependencies
npm install

# Start server (serves from current directory on port 8000)
node server.js

# Start server with custom port and directory
node server.js --port 8001 --dir ./test_output/web

# Start with live reload (dev mode)
node server.js --port 8001 --dir ./test_output/web --dev

# Disable gzip compression for faster serving
node server.js --port 8001 --dir ./test_output/web --no-gzip
```

## Features

- ⚡ **Fast**: Much faster than Python's HTTP server
- 🔄 **Live Reload**: Auto-reload HTML files on change (with `--dev`, monitors HTML files only)
- 📦 **Gzip Compression**: Enabled by default for HTML/CSS/JS (disable with `--no-gzip`)
- 🔒 **HTTPS Support**: Serve over HTTPS (requires certificates)
- 🚀 **Concurrent**: Handles multiple requests efficiently

## Command Line Options

- `--port PORT` - Port to listen on (default: 8000)
- `--dir DIR` - Directory to serve files from (default: current directory)
- `--dev` - Enable live reload for HTML files (monitors HTML files only)
- `--no-gzip` - Disable gzip compression
- `--https` - Enable HTTPS (requires `server.crt` and `server.key` in serve directory)

## Examples

### Basic Usage

```bash
# Serve files from test_output/web on port 8000
node server.js --port 8000 --dir ./test_output/web
```

### Development Mode (Live Reload)

```bash
# Start server with live reload
node server.js --port 8000 --dir ./test_output/web --dev

# Edit any HTML file - browser will auto-reload
```

### Fast Serving (No Compression)

```bash
# Disable gzip for faster local development
node server.js --port 8000 --dir ./test_output/web --no-gzip
```

### HTTPS

```bash
# Generate self-signed certificate first
openssl req -x509 -newkey rsa:4096 -keyout server.key -out server.crt -days 365 -nodes

# Start HTTPS server
node server.js --port 8443 --dir ./test_output/web --https
```

## Live Reload

When `--dev` flag is used:
- Watches HTML files for changes (monitors HTML files only, not CSS/JS)
- Injects live reload script into HTML pages
- Uses Server-Sent Events (SSE) for real-time communication
- Browser automatically reloads when HTML files change

## Performance

Node.js server is significantly faster than Python's HTTP server:
- Better concurrent request handling
- Lower memory overhead
- Faster file serving
- More efficient compression (when enabled)

## Dependencies

- `chokidar` - File watching for live reload

Install with:
```bash
npm install
```

## Integration with copy-tool.py

After copying websites with Python tool:

```bash
# Copy websites
python3 copy_tool.py --url https://example.com --out ./test_output

# Serve with Node.js server
node server.js --port 8000 --dir ./test_output/web
```


