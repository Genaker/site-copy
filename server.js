#!/usr/bin/env node

/**
 * Standalone Node.js HTTP server for serving copied web files
 * Faster alternative to Python's HTTP server
 */

const http = require('http');
const https = require('https');
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');
const { EventEmitter } = require('events');
const chokidar = require('chokidar');

// Parse command line arguments
const args = process.argv.slice(2);
const portIndex = args.indexOf('--port');
const port = portIndex !== -1 && args[portIndex + 1] ? parseInt(args[portIndex + 1]) : 8000;
const serveDirIndex = args.indexOf('--dir');
const serveDir = serveDirIndex !== -1 && args[serveDirIndex + 1] 
    ? path.resolve(args[serveDirIndex + 1]) 
    : path.resolve(process.cwd());
const devMode = args.includes('--dev');
const noGzip = args.includes('--no-gzip');
const httpsMode = args.includes('--https');

// MIME types
const mimeTypes = {
    '.html': 'text/html',
    '.htm': 'text/html',
    '.css': 'text/css',
    '.js': 'application/javascript',
    '.json': 'application/json',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.gif': 'image/gif',
    '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
    '.webp': 'image/webp',
    '.woff': 'font/woff',
    '.woff2': 'font/woff2',
    '.ttf': 'font/ttf',
    '.otf': 'font/otf',
    '.eot': 'application/vnd.ms-fontobject',
};

// File change event emitter for live reload
const reloadEmitter = new EventEmitter();

// Start file watcher in dev mode
let watcher = null;
if (devMode) {
    try {
        watcher = chokidar.watch(serveDir, {
            ignored: /(^|[\/\\])\../, // ignore dotfiles
            persistent: true,
            ignoreInitial: true,
        });

        watcher.on('change', (filePath) => {
            // Only watch HTML files
            if (filePath.endsWith('.html') || filePath.endsWith('.htm')) {
                // Ignore temporary files
                if (!filePath.match(/\.(tmp|swp|swpx|~)$/)) {
                    console.log(`[reload] File changed: ${path.relative(serveDir, filePath)}`);
                    reloadEmitter.emit('reload');
                }
            }
        });

        console.log(`[serve-dev] File watcher started, monitoring: ${serveDir}`);
    } catch (error) {
        console.error(`[warn] Failed to start file watcher: ${error.message}`);
        console.error(`[warn] Install chokidar with: npm install chokidar`);
        console.error(`[warn] Live reload disabled`);
    }
}

// Get MIME type for file
function getMimeType(filePath) {
    const ext = path.extname(filePath).toLowerCase();
    return mimeTypes[ext] || 'application/octet-stream';
}

// Check if file should be compressed
// Gzip is enabled by default for HTML, CSS, and JS (use --no-gzip to disable)
function shouldCompress(filePath) {
    if (noGzip) return false;
    // Compress HTML, CSS, and JS files
    return filePath.endsWith('.html') || filePath.endsWith('.htm') || 
           filePath.endsWith('.css') || filePath.endsWith('.js');
}

// Inject live reload script into HTML
function injectLiveReload(content) {
    if (!devMode) return content;
    
    const reloadScript = `
<script>
(function() {
    if (typeof EventSource !== 'undefined') {
        const eventSource = new EventSource('/__reload');
        eventSource.onmessage = function(event) {
            if (event.data === 'reload') {
                console.log('[Live Reload] File changed, reloading page...');
                window.location.reload();
            }
        };
        eventSource.onerror = function(event) {
            console.error('[Live Reload] Connection error');
            eventSource.close();
        };
    }
})();
</script>
`;
    
    const htmlContent = content.toString('utf-8');
    if (htmlContent.toLowerCase().includes('</body>')) {
        return Buffer.from(htmlContent.replace('</body>', reloadScript + '</body>'), 'utf-8');
    }
    return Buffer.from(htmlContent + reloadScript, 'utf-8');
}

// Handle Server-Sent Events for live reload
function handleSSE(req, res) {
    res.writeHead(200, {
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache',
        'Connection': 'keep-alive',
    });

    res.write('data: connected\n\n');

    const onReload = () => {
        res.write('data: reload\n\n');
    };

    reloadEmitter.on('reload', onReload);

    req.on('close', () => {
        reloadEmitter.removeListener('reload', onReload);
    });
}

// Serve file with optional compression (optimized for performance)
function serveFile(filePath, req, res) {
    const mimeType = getMimeType(filePath);
    const acceptEncoding = req.headers['accept-encoding'] || '';
    const compress = shouldCompress(filePath) && acceptEncoding.includes('gzip');
    const isHTML = filePath.endsWith('.html') || filePath.endsWith('.htm');
    const isCSS = filePath.endsWith('.css');
    
    // For CSS/JS files without compression, skip stat and stream directly for maximum speed
    if ((isCSS || filePath.endsWith('.js')) && !compress) {
        const headers = {
            'Content-Type': mimeType,
            'Connection': 'keep-alive',
        };
        
        if (devMode) {
            headers['Cache-Control'] = 'public, max-age=0, must-revalidate';
        } else {
            headers['Cache-Control'] = 'public, max-age=31536000';
        }
        
        res.writeHead(200, headers);
        const readStream = fs.createReadStream(filePath);
        readStream.pipe(res);
        
        readStream.on('error', (err) => {
            if (!res.headersSent) {
                res.writeHead(404, { 'Content-Type': 'text/plain' });
                res.end('404 Not Found');
            } else {
                res.destroy();
            }
        });
        return;
    }
    
    // For other files (or compressed CSS/JS), check if file exists first
    fs.stat(filePath, (err, stats) => {
        if (err || !stats.isFile()) {
            res.writeHead(404, { 'Content-Type': 'text/plain' });
            res.end('404 Not Found');
            return;
        }
        
        // For HTML files, we need to inject script, so read fully
        // For CSS/JS, use streaming for better performance
        if (isHTML) {
            fs.readFile(filePath, (err, data) => {
                if (err) {
                    res.writeHead(500, { 'Content-Type': 'text/plain' });
                    res.end('500 Internal Server Error');
                    return;
                }

                // Inject live reload script
                data = injectLiveReload(data);

                if (compress) {
                    zlib.gzip(data, (err, compressed) => {
                        if (err || compressed.length >= data.length) {
                            res.writeHead(200, {
                                'Content-Type': mimeType,
                                'Cache-Control': 'no-cache, no-store, must-revalidate',
                                'Pragma': 'no-cache',
                                'Expires': '0',
                                'Connection': 'close',
                            });
                            res.end(data);
                        } else {
                            res.writeHead(200, {
                                'Content-Type': mimeType,
                                'Content-Encoding': 'gzip',
                                'Cache-Control': 'no-cache, no-store, must-revalidate',
                                'Pragma': 'no-cache',
                                'Expires': '0',
                                'Connection': 'close',
                            });
                            res.end(compressed);
                        }
                    });
                } else {
                    res.writeHead(200, {
                        'Content-Type': mimeType,
                        'Cache-Control': 'no-cache, no-store, must-revalidate',
                        'Pragma': 'no-cache',
                        'Expires': '0',
                        'Connection': 'close',
                    });
                    res.end(data);
                }
            });
        } else {
            // Use streaming for CSS/JS files for better performance
            const headers = {
                'Content-Type': mimeType,
            };
            
            // Better caching for CSS/JS files in dev mode
            if (devMode) {
                // In dev mode, allow browser to cache but check for updates
                headers['Cache-Control'] = 'public, max-age=0, must-revalidate';
            } else {
                // In production mode, cache aggressively
                headers['Cache-Control'] = 'public, max-age=31536000';
            }
            
            // Use keep-alive for CSS/JS files for better performance
            if (isCSS || filePath.endsWith('.js')) {
                headers['Connection'] = 'keep-alive';
                // Add Content-Length for better performance (browser can pre-allocate)
                if (stats && stats.size) {
                    headers['Content-Length'] = stats.size.toString();
                }
            } else {
                headers['Connection'] = 'close';
            }

            if (compress) {
                // Stream with compression
                const readStream = fs.createReadStream(filePath);
                const gzipStream = zlib.createGzip();
                
                headers['Content-Encoding'] = 'gzip';
                res.writeHead(200, headers);
                
                readStream.pipe(gzipStream).pipe(res);
                
                readStream.on('error', (err) => {
                    if (!res.headersSent) {
                        res.writeHead(500, { 'Content-Type': 'text/plain' });
                        res.end('500 Internal Server Error');
                    }
                });
            } else {
                // Stream without compression (fastest for CSS)
                const readStream = fs.createReadStream(filePath);
                res.writeHead(200, headers);
                readStream.pipe(res);
                
                readStream.on('error', (err) => {
                    if (!res.headersSent) {
                        res.writeHead(500, { 'Content-Type': 'text/plain' });
                        res.end('500 Internal Server Error');
                    }
                });
            }
        }
    });
}

// Handle directory requests
function handleDirectory(dirPath, req, res) {
    const indexPath = path.join(dirPath, 'index.html');
    fs.access(indexPath, fs.constants.F_OK, (err) => {
        if (!err) {
            serveFile(indexPath, req, res);
        } else {
            // List directory or redirect
            if (!req.url.endsWith('/')) {
                res.writeHead(301, { 'Location': req.url + '/' });
                res.end();
            } else {
                res.writeHead(404, { 'Content-Type': 'text/plain' });
                res.end('404 Not Found');
            }
        }
    });
}

// Request handler
function handleRequest(req, res) {
    // Handle live reload endpoint
    if (devMode && req.url === '/__reload') {
        handleSSE(req, res);
        return;
    }

    // Resolve file path
    let filePath = path.join(serveDir, req.url.split('?')[0]);
    
    // Security: prevent directory traversal
    if (!filePath.startsWith(serveDir)) {
        res.writeHead(403, { 'Content-Type': 'text/plain' });
        res.end('403 Forbidden');
        return;
    }

    fs.stat(filePath, (err, stats) => {
        if (err) {
            res.writeHead(404, { 'Content-Type': 'text/plain' });
            res.end('404 Not Found');
            return;
        }

        if (stats.isDirectory()) {
            handleDirectory(filePath, req, res);
        } else if (stats.isFile()) {
            serveFile(filePath, req, res);
        } else {
            res.writeHead(404, { 'Content-Type': 'text/plain' });
            res.end('404 Not Found');
        }
    });
}

// Create server
let server;
if (httpsMode) {
    // Generate self-signed certificate if needed
    const certPath = path.join(serveDir, 'server.crt');
    const keyPath = path.join(serveDir, 'server.key');
    
    let options = {};
    try {
        options = {
            key: fs.readFileSync(keyPath),
            cert: fs.readFileSync(certPath),
        };
    } catch (err) {
        console.error(`[error] HTTPS certificates not found at ${certPath} and ${keyPath}`);
        console.error(`[error] Generate them with: openssl req -x509 -newkey rsa:4096 -keyout server.key -out server.crt -days 365 -nodes`);
        process.exit(1);
    }
    
    server = https.createServer(options, handleRequest);
} else {
    server = http.createServer(handleRequest);
}

// Start server
server.listen(port, () => {
    const protocol = httpsMode ? 'https' : 'http';
    console.log(`\n[serve] Starting Node.js HTTP server on port ${port}...`);
    console.log(`[serve] Serving files from: ${serveDir}`);
    console.log(`[serve] Open in browser: ${protocol}://localhost:${port}/`);
    if (devMode) {
        console.log(`[serve-dev] Live reload enabled - HTML files will auto-reload on change`);
    }
    if (noGzip) {
        console.log(`[serve] Gzip compression disabled for faster serving`);
    }
    console.log(`[serve] Press Ctrl+C to stop the server\n`);
});

// Handle shutdown
process.on('SIGINT', () => {
    console.log('\n[serve] Server stopped.');
    if (watcher) {
        watcher.close();
    }
    server.close(() => {
        process.exit(0);
    });
});

