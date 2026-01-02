# Go HTTP Server

Ultra-fast compiled Go HTTP server for serving copied web files. The fastest option available.

## Quick Start

```bash
# Install Go (if not installed)
# Visit: https://golang.org/dl/

# Install dependencies
go mod download

# Build server
go build -o server-go server.go

# Start server (serves from current directory on port 8000)
./server-go

# Start server with custom port and directory
./server-go --port 8001 --dir ./test_output/web

# Start with live reload (dev mode)
./server-go --port 8001 --dir ./test_output/web --dev

# Disable gzip compression
./server-go --port 8001 --dir ./test_output/web --no-gzip
```

## Features

- ⚡⚡ **Fastest**: Compiled binary, fastest performance
- 🔄 **Live Reload**: Auto-reload HTML files on change (with `--dev`, monitors HTML files only)
- 📦 **Gzip Compression**: Enabled by default (disable with `--no-gzip`)
- 🔒 **HTTPS Support**: Serve over HTTPS with auto-generated self-signed certificates
- 🚀 **HTTP/2**: Automatically enabled when using HTTPS for better performance
- 🚀 **Concurrent**: Excellent concurrent request handling with goroutines
- 💾 **Low Memory**: Minimal memory footprint
- 🔐 **Auto SSL**: Generates SSL certificates automatically if missing (includes IPv4/IPv6 loopback)

## Command Line Options

- `--port PORT` - Port to listen on (default: 8000)
- `--dir DIR` - Directory to serve files from (default: current directory)
- `--dev` - Enable live reload for HTML files (monitors HTML files only)
- `--no-gzip` - Disable gzip compression
- `--https` - Enable HTTPS (auto-generates `server.crt` and `server.key` if missing)

## Examples

### Basic Usage

```bash
# Serve files from test_output/web on port 8000
./server-go --port 8000 --dir ./test_output/web
```

### Development Mode (Live Reload)

```bash
# Start server with live reload
./server-go --port 8000 --dir ./test_output/web --dev

# Edit any HTML file - browser will auto-reload
```

### Fast Serving (No Compression)

```bash
# Disable gzip for faster local development
./server-go --port 8000 --dir ./test_output/web --no-gzip
```

### HTTPS

```bash
# Start HTTPS server (certificates auto-generated if missing)
./server-go --port 8443 --dir ./test_output/web --https

# Certificates are automatically created in the serve directory:
# - server.crt (includes IPv4/IPv6 loopback addresses)
# - server.key
```

**Note**: Self-signed certificates will show browser warnings. See `BROWSER-CERT-SIMPLE.md` for workarounds.

## Performance

Go server is the fastest option:
- **Compiled binary**: No interpreter overhead
- **Goroutines**: Excellent concurrent request handling
- **Low latency**: Minimal overhead per request
- **Memory efficient**: Low memory footprint
- **Fast I/O**: Efficient file serving with streaming

## Dependencies

- `github.com/fsnotify/fsnotify` - File watching for live reload

Install with:
```bash
go mod download
```

## Building

```bash
# Build for current platform
go build -o server-go server.go

# Build for Linux (from any platform)
GOOS=linux GOARCH=amd64 go build -o server-go-linux server.go

# Build for Windows (from any platform)
GOOS=windows GOARCH=amd64 go build -o server-go.exe server.go

# Build for macOS (from any platform)
GOOS=darwin GOARCH=amd64 go build -o server-go-macos server.go
```

## Integration with copy-tool.py

After copying websites with Python tool:

```bash
# Copy websites
python3 copy_tool.py --url https://example.com --out ./test_output

# Serve with Go server (fastest)
./server-go --port 8000 --dir ./test_output/web --dev
```

## Comparison

| Server | Speed | Memory | Concurrency |
|--------|-------|--------|-------------|
| Go     | ⚡⚡⚡ | Low    | Excellent   |
| Node.js| ⚡⚡   | Medium | Good        |
| Python | ⚡     | High   | Limited     |

Go server is recommended for production use and when maximum performance is needed.


