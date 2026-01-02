package main

import (
	"bytes"
	"compress/gzip"
	"crypto/rand"
	"crypto/rsa"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"flag"
	"fmt"
	"io"
	"log"
	"math/big"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"github.com/fsnotify/fsnotify"
)

var (
	port     = flag.Int("port", 8000, "Port to listen on")
	dir      = flag.String("dir", ".", "Directory to serve files from")
	devMode  = flag.Bool("dev", false, "Enable live reload for HTML files")
	noGzip   = flag.Bool("no-gzip", false, "Disable gzip compression")
	httpsMode = flag.Bool("https", false, "Enable HTTPS (requires server.crt and server.key)")
)

// MIME types
var mimeTypes = map[string]string{
	".html": "text/html",
	".htm":  "text/html",
	".css":  "text/css",
	".js":   "application/javascript",
	".json": "application/json",
	".png":  "image/png",
	".jpg":  "image/jpeg",
	".jpeg": "image/jpeg",
	".gif":  "image/gif",
	".svg":  "image/svg+xml",
	".ico":  "image/x-icon",
	".webp": "image/webp",
	".woff": "font/woff",
	".woff2": "font/woff2",
	".ttf":  "font/ttf",
	".otf":  "font/otf",
	".eot":  "application/vnd.ms-fontobject",
}

// File change event channel for live reload
var reloadChan = make(chan bool, 10)

func getMimeType(filePath string) string {
	ext := strings.ToLower(filepath.Ext(filePath))
	if mime, ok := mimeTypes[ext]; ok {
		return mime
	}
	return "application/octet-stream"
}

func shouldCompress(filePath string) bool {
	if *noGzip {
		return false
	}
	ext := strings.ToLower(filepath.Ext(filePath))
	return ext == ".html" || ext == ".htm" || ext == ".css" || ext == ".js"
}

func injectLiveReload(content []byte) []byte {
	if !*devMode {
		return content
	}

	reloadScript := `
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
`

	// Use bytes operations for better performance (faster than string conversion)
	bodyTagLower := []byte("</body>")
	
	// Find last occurrence of </body> (case-insensitive search)
	contentLower := bytes.ToLower(content)
	lastIdx := bytes.LastIndex(contentLower, bodyTagLower)
	
	if lastIdx != -1 {
		// Insert before </body>
		result := make([]byte, 0, len(content)+len(reloadScript))
		result = append(result, content[:lastIdx]...)
		result = append(result, []byte(reloadScript)...)
		result = append(result, content[lastIdx:]...)
		return result
	}
	
	// No </body> found, append at end
	return append(content, []byte(reloadScript)...)
}

func handleSSE(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("Connection", "keep-alive")

	flusher, ok := w.(http.Flusher)
	if !ok {
		http.Error(w, "Streaming not supported", http.StatusInternalServerError)
		return
	}

	fmt.Fprintf(w, "data: connected\n\n")
	flusher.Flush()

	for {
		select {
		case <-reloadChan:
			fmt.Fprintf(w, "data: reload\n\n")
			flusher.Flush()
		case <-r.Context().Done():
			return
		}
	}
}

func serveFile(w http.ResponseWriter, r *http.Request, filePath string) {
	file, err := os.Open(filePath)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer file.Close()

	stat, err := file.Stat()
	if err != nil {
		http.Error(w, "Internal Server Error", http.StatusInternalServerError)
		return
	}

	if stat.IsDir() {
		http.NotFound(w, r)
		return
	}

	mimeType := getMimeType(filePath)
	isHTML := strings.HasSuffix(strings.ToLower(filePath), ".html") || strings.HasSuffix(strings.ToLower(filePath), ".htm")
	isCSS := strings.HasSuffix(strings.ToLower(filePath), ".css")
	isJS := strings.HasSuffix(strings.ToLower(filePath), ".js")

	// Set headers
	w.Header().Set("Content-Type", mimeType)
	
	if *devMode {
		w.Header().Set("Cache-Control", "public, max-age=0, must-revalidate")
	} else {
		w.Header().Set("Cache-Control", "public, max-age=31536000")
	}

	// Use keep-alive for CSS/JS files
	if isCSS || isJS {
		w.Header().Set("Connection", "keep-alive")
		w.Header().Set("Content-Length", fmt.Sprintf("%d", stat.Size()))
	}

	acceptEncoding := r.Header.Get("Accept-Encoding")
	compress := shouldCompress(filePath) && strings.Contains(acceptEncoding, "gzip")

	// For HTML files, read fully to inject live reload script
	// Optimize: Pre-allocate buffer based on file size for faster reading
	if isHTML {
		// Use stat size to pre-allocate buffer (faster than ReadAll)
		fileSize := int(stat.Size())
		content := make([]byte, fileSize)
		n, err := io.ReadFull(file, content)
		if err != nil && err != io.ErrUnexpectedEOF {
			http.Error(w, "Internal Server Error", http.StatusInternalServerError)
			return
		}
		content = content[:n]

		// Only inject script if dev mode (skip string operations if not needed)
		if *devMode {
			content = injectLiveReload(content)
		}

		if compress {
			w.Header().Set("Content-Encoding", "gzip")
			w.Header().Del("Content-Length") // Let gzip determine size
			gz := gzip.NewWriter(w)
			defer gz.Close()
			gz.Write(content)
		} else {
			w.Header().Set("Content-Length", fmt.Sprintf("%d", len(content)))
			w.Write(content)
		}
		return
	}

	// For CSS/JS files, use streaming with optimized methods
	if compress {
		w.Header().Set("Content-Encoding", "gzip")
		w.Header().Del("Content-Length")
		gz := gzip.NewWriter(w)
		defer gz.Close()
		// Use buffered copy for better performance
		buf := make([]byte, 32*1024) // 32KB buffer
		io.CopyBuffer(gz, file, buf)
	} else {
		// Use http.ServeContent which handles range requests and caching efficiently
		// This is optimized for static content serving
		http.ServeContent(w, r, stat.Name(), stat.ModTime(), file)
	}
}

func handleRequest(w http.ResponseWriter, r *http.Request) {
	// Handle live reload endpoint
	if *devMode && r.URL.Path == "/__reload" {
		handleSSE(w, r)
		return
	}

	// Resolve file path
	requestPath := r.URL.Path
	if requestPath == "/" {
		requestPath = "/index.html"
	}

	filePath := filepath.Join(*dir, filepath.Clean(requestPath))

	// Security: ensure path is within serve directory
	absDir, _ := filepath.Abs(*dir)
	absPath, _ := filepath.Abs(filePath)
	if !strings.HasPrefix(absPath, absDir) {
		http.Error(w, "Forbidden", http.StatusForbidden)
		return
	}

	// Check if file exists
	stat, err := os.Stat(filePath)
	if err != nil {
		// Try as directory
		if stat, err := os.Stat(filePath); err == nil && stat.IsDir() {
			indexPath := filepath.Join(filePath, "index.html")
			if _, err := os.Stat(indexPath); err == nil {
				serveFile(w, r, indexPath)
				return
			}
		}
		http.NotFound(w, r)
		return
	}

	if stat.IsDir() {
		indexPath := filepath.Join(filePath, "index.html")
		if _, err := os.Stat(indexPath); err == nil {
			serveFile(w, r, indexPath)
			return
		}
		http.NotFound(w, r)
		return
	}

	serveFile(w, r, filePath)
}

func generateSelfSignedCert(certPath, keyPath string) error {
	// Generate private key
	privateKey, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		return fmt.Errorf("failed to generate private key: %v", err)
	}

	// Create certificate template
	template := x509.Certificate{
		SerialNumber: big.NewInt(1),
		Subject: pkix.Name{
			Organization:  []string{"Copy Tool"},
			Country:       []string{"US"},
			Province:      []string{""},
			Locality:      []string{""},
			StreetAddress: []string{""},
			PostalCode:    []string{""},
		},
		NotBefore:    time.Now(),
		NotAfter:     time.Now().Add(365 * 24 * time.Hour), // Valid for 1 year
		KeyUsage:     x509.KeyUsageKeyEncipherment | x509.KeyUsageDigitalSignature,
		ExtKeyUsage:  []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		BasicConstraintsValid: true,
		IPAddresses: []net.IP{
			net.IPv4(127, 0, 0, 1),
			net.IPv6loopback,
			net.ParseIP("::1"), // Explicit IPv6 loopback
		},
		DNSNames: []string{"localhost", "127.0.0.1", "[::1]"},
	}

	// Create certificate
	certDER, err := x509.CreateCertificate(rand.Reader, &template, &template, &privateKey.PublicKey, privateKey)
	if err != nil {
		return fmt.Errorf("failed to create certificate: %v", err)
	}

	// Write certificate
	certOut, err := os.Create(certPath)
	if err != nil {
		return fmt.Errorf("failed to open cert.pem for writing: %v", err)
	}
	defer certOut.Close()
	if err := pem.Encode(certOut, &pem.Block{Type: "CERTIFICATE", Bytes: certDER}); err != nil {
		return fmt.Errorf("failed to write certificate: %v", err)
	}

	// Write private key
	keyOut, err := os.OpenFile(keyPath, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0600)
	if err != nil {
		return fmt.Errorf("failed to open key.pem for writing: %v", err)
	}
	defer keyOut.Close()
	privDER := x509.MarshalPKCS1PrivateKey(privateKey)
	if err := pem.Encode(keyOut, &pem.Block{Type: "RSA PRIVATE KEY", Bytes: privDER}); err != nil {
		return fmt.Errorf("failed to write private key: %v", err)
	}

	return nil
}

func startFileWatcher() {
	if !*devMode {
		return
	}

	watcher, err := fsnotify.NewWatcher()
	if err != nil {
		log.Printf("[warn] Failed to start file watcher: %v", err)
		log.Printf("[warn] Install fsnotify with: go get github.com/fsnotify/fsnotify")
		log.Printf("[warn] Live reload disabled")
		return
	}
	defer watcher.Close()

	// Watch directory recursively
	err = filepath.Walk(*dir, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		if info.IsDir() {
			return watcher.Add(path)
		}
		return nil
	})

	if err != nil {
		log.Printf("[warn] Failed to watch directory: %v", err)
		return
	}

	log.Printf("[serve-dev] File watcher started, monitoring: %s", *dir)

	go func() {
		for {
			select {
			case event, ok := <-watcher.Events:
				if !ok {
					return
				}
				// Only watch HTML files
				if strings.HasSuffix(strings.ToLower(event.Name), ".html") ||
					strings.HasSuffix(strings.ToLower(event.Name), ".htm") {
					// Ignore temporary files
					if !strings.HasSuffix(event.Name, ".tmp") &&
						!strings.HasSuffix(event.Name, ".swp") &&
						!strings.HasSuffix(event.Name, ".swpx") &&
						!strings.HasSuffix(event.Name, "~") {
						log.Printf("[reload] File changed: %s", event.Name)
						select {
						case reloadChan <- true:
						default:
						}
					}
				}
			case err, ok := <-watcher.Errors:
				if !ok {
					return
				}
				log.Printf("[warn] Watcher error: %v", err)
			}
		}
	}()
}

func main() {
	flag.Parse()

	absDir, err := filepath.Abs(*dir)
	if err != nil {
		log.Fatalf("[error] Invalid directory: %v", err)
	}

	*dir = absDir

	// Check if directory exists
	if _, err := os.Stat(*dir); os.IsNotExist(err) {
		log.Fatalf("[error] Directory does not exist: %s", *dir)
	}

	// Start file watcher
	startFileWatcher()

	// Setup HTTP handler
	mux := http.NewServeMux()
	mux.HandleFunc("/", handleRequest)

	protocol := "http"
	addr := fmt.Sprintf(":%d", *port)

	// Create optimized HTTP server with high concurrency settings
	server := &http.Server{
		Addr:         addr,
		Handler:      mux,
		ReadTimeout:  15 * time.Second,
		WriteTimeout: 15 * time.Second,
		IdleTimeout:  60 * time.Second,
		// Increase max header size for large requests
		MaxHeaderBytes: 1 << 20, // 1MB
	}

	// Optimize runtime for high concurrency
	// Set GOMAXPROCS to use all available CPU cores
	numCPU := runtime.NumCPU()
	runtime.GOMAXPROCS(numCPU)
	
	// Go's default GC is already excellent for high concurrency
	// The runtime automatically handles goroutines efficiently
	// Each request gets its own goroutine - unlimited concurrency

	log.Printf("\n[serve] Starting optimized Go HTTP server on port %d...", *port)
	log.Printf("[serve] Runtime: %d CPU cores, GOMAXPROCS=%d", numCPU, runtime.GOMAXPROCS(0))
	log.Printf("[serve] Concurrency: Unlimited goroutines (one per request)")
	log.Printf("[serve] Serving files from: %s", *dir)
	log.Printf("[serve] Open in browser: %s://localhost:%d/", protocol, *port)
	if *httpsMode {
		log.Printf("[serve] Alternative URLs: %s://127.0.0.1:%d/ (IPv4)", protocol, *port)
		log.Printf("[serve] Note: Accept browser security warning for self-signed certificate")
		log.Printf("[serve] Tip: Use HTTP (--port without --https) to avoid certificate issues")
	}
	log.Printf("[serve] Optimized for high concurrency (unlimited goroutines)")
	log.Printf("[serve] Connection timeouts: Read=15s, Write=15s, Idle=60s")
	if *devMode {
		log.Printf("[serve-dev] Live reload enabled - HTML files will auto-reload on change")
	}
	if *noGzip {
		log.Printf("[serve] Gzip compression disabled for faster serving")
	}
	log.Printf("[serve] Press Ctrl+C to stop the server\n")

	// Start server
	var err2 error
	if *httpsMode {
		certPath := filepath.Join(*dir, "server.crt")
		keyPath := filepath.Join(*dir, "server.key")
		
		// Generate certificates if they don't exist
		if _, err := os.Stat(certPath); os.IsNotExist(err) {
			log.Printf("[info] Generating self-signed SSL certificate...")
			if err := generateSelfSignedCert(certPath, keyPath); err != nil {
				log.Fatalf("[error] Failed to generate certificate: %v", err)
			}
			log.Printf("[info] Certificate generated: %s", certPath)
		} else if _, err := os.Stat(keyPath); os.IsNotExist(err) {
			// Certificate exists but key doesn't - regenerate both
			log.Printf("[info] Key missing, regenerating certificate...")
			if err := generateSelfSignedCert(certPath, keyPath); err != nil {
				log.Fatalf("[error] Failed to generate certificate: %v", err)
			}
			log.Printf("[info] Certificate regenerated: %s", certPath)
		}
		
		protocol = "https"
		// Enable HTTP/2 for better performance with HTTPS
		// HTTP/2 provides multiplexing, header compression, and better pipelining
		server.TLSConfig = &tls.Config{
			MinVersion:         tls.VersionTLS12,
			NextProtos:         []string{"h2", "http/1.1"}, // Enable HTTP/2
			InsecureSkipVerify: false,
		}
		log.Printf("[serve] HTTP/2 enabled (multiplexing, header compression)")
		err2 = server.ListenAndServeTLS(certPath, keyPath)
	} else {
		// For HTTP, we can't use HTTP/2 (requires HTTPS)
		// But we can optimize HTTP/1.1 with keep-alive (already enabled)
		err2 = server.ListenAndServe()
	}

	if err2 != nil {
		log.Fatalf("[error] Failed to start server: %v", err2)
	}
}

