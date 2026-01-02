# Web Copy Tool

A minimal Python tool that copies public web pages, applies HTML modifier processors, and optionally deploys them to Cloudflare Pages.

## Features

- Copy one or multiple web pages via HTTP
- Organize copied files by domain in `/web/{domain}/` structure
- Run HTML modifier processors in configurable order
- Optional deployment to Cloudflare Pages
- Docker support with Python slim container
- **HTML Performance Optimizations**: Automatic optimizations for faster page loads
- **Fast HTTP Servers**: Go and Node.js servers for optimal performance
- **Live Reload**: Development mode with automatic browser refresh
- **HTTPS Support**: Self-signed certificate generation for secure local development

## Requirements

- Python 3.11+
- Node.js and npm (for Wrangler CLI and optional fast HTTP server)
- Cloudflare API token (only needed for deployment)

## Installation

### Local Installation

```bash
pip install -r requirements.txt
```

### Docker Installation

```bash
docker-compose build
```

## Usage

### Basic Usage (Download Only)

```bash
python copy_tool.py --url https://example.com --url https://example.org
```

### With Processors

```bash
python copy_tool.py --url https://example.com --processors ./processors
```

### With Custom Thread Count

```bash
# Use 20 threads for faster parallel downloads
python copy_tool.py --url https://example.com --threads 20

# Disable threading (sequential downloads)
python copy_tool.py --url https://example.com --threads 0
```

### Deploy to Cloudflare Pages

```bash
export CLOUDFLARE_API_TOKEN=your_token_here
python copy_tool.py \
  --url https://example.com \
  --deploy my-project \
  --account-id your_account_id
```

### Using Docker

```bash
# Download only
docker-compose run --rm copy-tool --url https://example.com

# With deployment
CLOUDFLARE_API_TOKEN=your_token docker-compose run --rm copy-tool \
  --url https://example.com \
  --deploy my-project \
  --account-id your_account_id
```

### Fast HTTP Servers (Recommended)

For better performance, use standalone servers instead of Python's HTTP server:

#### Go Server (Fastest - Recommended)

```bash
# Install Go (if not installed)
# Visit: https://golang.org/dl/

# Install dependencies
go mod download

# Build server
go build -o server-go server.go

# Start server (default port 8000)
./server-go --port 8000 --dir ./test_output/web

# Start with live reload (dev mode)
./server-go --port 8000 --dir ./test_output/web --dev

# Disable gzip compression
./server-go --port 8000 --dir ./test_output/web --no-gzip

# Start with HTTPS (auto-generates certificates if missing)
./server-go --port 8443 --dir ./test_output/web --https
```

**Go Server Features:**
- ⚡⚡ Fastest performance (compiled binary)
- 🔄 Live reload for HTML files (with `--dev` flag)
- 📦 Gzip compression enabled by default (disable with `--no-gzip`)
- 🔒 HTTPS support with auto-generated self-signed certificates (with `--https` flag)
- 🚀 HTTP/2 automatically enabled when using HTTPS
- 🚀 Excellent concurrent request handling
- 💾 Low memory footprint
- 🔐 Auto-generates SSL certificates if missing (includes IPv4/IPv6 loopback)

#### Node.js Server

```bash
# Install Node.js dependencies
npm install

# Start server (default port 8000)
node server.js --port 8000 --dir ./test_output/web

# Start with live reload (dev mode)
node server.js --port 8000 --dir ./test_output/web --dev

# Disable gzip compression for faster serving
node server.js --port 8000 --dir ./test_output/web --no-gzip

# Start with HTTPS (requires certificates)
node server.js --port 8443 --dir ./test_output/web --https
```

**Node.js Server Features:**
- ⚡ Much faster than Python's HTTP server
- 🔄 Live reload for HTML files (with `--dev` flag)
- 📦 Gzip compression enabled by default (disable with `--no-gzip`)
- 🔒 HTTPS support (with `--https` flag, requires certificates)
- 🚀 Handles concurrent requests efficiently

## Command-Line Arguments

### Python Tool (`copy_tool.py`)

- `--url` (required, repeatable) - URLs to copy
- `--out` (default: `./out`) - Base output directory (web files go to `{out}/web/`)
- `--processors` (default: `processors`) - Path to processors directory
- `--threads` (default: `10`) - Number of threads for parallel asset downloads. Set to `0` to disable threading
- `--serve PORT` - Start Python HTTP server on specified port
- `--serve-dev PORT` - Start Python HTTP server with live reload (monitors HTML files only)
- `--serve-only` - Start server only without downloading (requires `--serve` or `--serve-dev`)
- `--no-gzip` - Disable gzip compression for faster serving
- `--deploy` (optional) - Cloudflare Pages project name to deploy to
- `--account-id` - Cloudflare account ID (required when `--deploy` is provided)
- `--branch` (default: `main`) - Deployment branch

### Node.js Server (`server.js`)

- `--port PORT` - Port to listen on (default: 8000)
- `--dir DIR` - Directory to serve files from (default: current directory)
- `--dev` - Enable live reload for HTML files (monitors HTML files only)
- `--no-gzip` - Disable gzip compression
- `--https` - Enable HTTPS (Go server auto-generates certificates if missing; Node.js requires `server.crt` and `server.key`)

## Output Structure

Copied files are organized by domain:

```
out/
└── web/
    ├── index.html          # Navigation index
    ├── example.com/        # Files from example.com
    │   ├── index.html
    │   └── ...
    └── example.org/        # Files from example.org
        ├── index.html
        └── ...
```

## Processors

Processors are Python classes that modify HTML files. They are loaded from the `processors/` directory and executed in order based on their `order` class field.

### Processor Structure

Create a Python file in the `processors/` directory:

```python
# processors/my_processor.py
from pathlib import Path

class MyProcessor:
    order = 10  # Lower numbers run first
    
    def process(self, file_path: Path):
        """Modify HTML file in-place."""
        html = file_path.read_text('utf-8')
        # Your modifications here
        html = html.replace('old', 'new')
        file_path.write_text(html, 'utf-8')
```

### Processor Requirements

- Must be a class (not a function)
- Must have an `order` class attribute (integer)
- Must have a `process(file_path: Path)` method
- The `process` method receives a `Path` object pointing to an HTML file
- Processors modify files in-place

### Execution Order

Processors are sorted by their `order` field (ascending). Lower numbers run first.

Example:
- `order = 5` runs before `order = 10`
- `order = 10` runs before `order = 20`

## Testing

Run integration tests with pytest:

```bash
# Install test dependencies
pip install -r requirements.txt

# Run all tests
pytest

# Run specific test
pytest tests/test_copy_tool.py::test_copy_sportoptics_urls -v

# Run with output
pytest -v -s
```

### Test Coverage

The test suite includes:
- Integration test for copying multiple URLs from sportoptics.com
- Verification that HTML files are created correctly
- Verification of directory structure

## Environment Variables

- `CLOUDFLARE_API_TOKEN` - Required for Cloudflare Pages deployment

## Docker

The tool includes Docker support with a Python slim base image.

### Build

```bash
docker-compose build
```

### Run

```bash
docker-compose run --rm copy-tool [arguments]
```

The `out/` directory is mounted as a volume, so generated files are accessible on the host.

## HTML Performance Optimizations

The tool applies various performance optimizations to copied HTML files:

### Image Loading
- **Hero Image**: Uses `<picture>` element with responsive `srcset` for mobile/desktop
- **Hero Image Priority**: `loading="eager"` and `fetchpriority="high"` for above-the-fold content
- **Layout Shift Prevention**: `width`/`height` attributes and CSS `aspect-ratio` for hero image
- **Lazy Loading**: All other images use `loading="lazy"` to defer off-screen images
- **Image Preload**: Mobile hero image preloaded with `<link rel="preload">` for faster rendering

### CSS Loading
- **Mobile-First**: Mobile CSS (`styles-m.min.css`) loads immediately
- **Conditional Desktop CSS**: Desktop CSS (`styles-l.min.css`) loads:
  - Immediately on desktop (≥768px) for fast rendering
  - With 1500ms delay on mobile (<768px) to prioritize mobile CSS first
  - Still loads on mobile for device rotation/resize scenarios
- **Font Awesome Delay**: Font Awesome CSS loads asynchronously with 1500ms delay

### JavaScript Loading
- **Klevu Search**: Loads with 3000ms delay and `fetchpriority="low"`
- **Mailchimp**: Loads with 3000ms delay
- **Async Requests**: Klevu customer data requests changed to asynchronous (`async: true`)

### Performance Benefits
- Faster initial page load on mobile
- Reduced Cumulative Layout Shift (CLS)
- Lower bandwidth usage on mobile devices
- Better Core Web Vitals scores
- Improved Time to Interactive (TTI)

## Limitations

- No SSH access required
- No backend server needed
- No path preservation
- No URL rewriting in final version
- Minimal changes to downloaded content

## License

See LICENSE file (if applicable)

