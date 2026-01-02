#!/usr/bin/env python3
import argparse
import importlib.util
import os
import shutil
import subprocess
import urllib3
import re
import requests
import threading
import http.server
import socketserver
import gzip
import io
from pathlib import Path
from urllib.parse import urlparse, urljoin
from concurrent.futures import ThreadPoolExecutor, as_completed
from queue import Queue

from cloudflare import Cloudflare
from pywebcopy import save_webpage
from pywebcopy.configs import get_config

# Disable SSL warnings for sites with certificate issues
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def extract_domain(url: str) -> str:
    """Extract domain from URL for folder naming."""
    parsed = urlparse(url)
    domain = parsed.netloc
    # Remove port if present
    if ':' in domain:
        domain = domain.split(':')[0]
    return domain


def is_same_domain(url: str, base_url: str) -> bool:
    """Check if URL belongs to the same domain as base URL."""
    try:
        url_domain = extract_domain(url)
        base_domain = extract_domain(base_url)
        return url_domain == base_domain
    except Exception:
        return False


def download_file_with_requests(url: str, dest_path: Path, session: requests.Session, file_counter: list, base_url: str) -> bool:
    """Download a single file using requests library."""
    try:
        file_counter[0] += 1
        counter = file_counter[0]
        print(f"[fetch] [{counter}] Fetching {url}...")
        
        response = session.get(url, timeout=30, stream=True)
        status_code = response.status_code
        
        if 200 <= status_code < 300:
            # Ensure destination directory exists
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            
            # Write file
            with open(dest_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
            
            file_size = dest_path.stat().st_size
            print(f"[fetch] [{counter}] ✓ HTTP {status_code} ({file_size} bytes) - {url}")
            return True
        else:
            print(f"[fetch] [{counter}] ✗ HTTP {status_code} - {url}")
            return False
    except Exception as e:
        print(f"[fetch] [{counter}] ✗ Failed - {url}: {str(e)[:100]}")
        return False


def extract_assets_from_html(html_content: str, base_url: str) -> set:
    """Extract asset URLs (CSS, JS, images, fonts) from HTML content."""
    import html
    assets = set()
    base_domain = extract_domain(base_url)
    
    def is_valid_url(url: str) -> bool:
        """Check if URL is valid and from same domain."""
        if not url or url.startswith('data:') or url.startswith('#'):
            return False
        # Skip HTML-encoded URLs (they're external)
        if '&#x' in url or '&#' in url:
            return False
        # Decode HTML entities
        try:
            url = html.unescape(url)
        except:
            pass
        full_url = urljoin(base_url, url)
        return extract_domain(full_url) == base_domain
    
    # Extract CSS links - improved pattern to catch all CSS links
    # Pattern 1: rel="stylesheet" href="..."
    css_pattern1 = r'<link[^>]*rel=["\']stylesheet["\'][^>]*href=["\']([^"\']+)["\']'
    # Pattern 2: href="..." rel="stylesheet"
    css_pattern2 = r'<link[^>]*href=["\']([^"\']+)["\'][^>]*rel=["\']stylesheet["\']'
    # Pattern 3: Any link with .css extension
    css_pattern3 = r'<link[^>]*href=["\']([^"\']+\.css[^"\']*)["\']'
    
    for pattern in [css_pattern1, css_pattern2, css_pattern3]:
        for match in re.finditer(pattern, html_content, re.IGNORECASE):
            url = match.group(1)
            if is_valid_url(url):
                url = html.unescape(url)
                full_url = urljoin(base_url, url)
                assets.add(full_url)
    
    # Extract JS scripts
    js_pattern = r'<script[^>]*src=["\']([^"\']+)["\'][^>]*>'
    for match in re.finditer(js_pattern, html_content, re.IGNORECASE):
        url = match.group(1)
        if is_valid_url(url):
            url = html.unescape(url)
            full_url = urljoin(base_url, url)
            assets.add(full_url)
    
    # Extract JSON files and API endpoints referenced in JavaScript code
    # Pattern 1: URLs in quotes (strings)
    json_url_pattern = r'["\'](https?://[^"\']+\.json[^"\']*)["\']'
    for match in re.finditer(json_url_pattern, html_content, re.IGNORECASE):
        url = match.group(1)
        if is_valid_url(url):
            url = html.unescape(url)
            full_url = urljoin(base_url, url)
            assets.add(full_url)
    
    # Pattern 2: URLs in JavaScript code (XMLHttpRequest, fetch, ajax, etc.)
    # Use dynamic domain from base_url instead of hardcoded domain
    base_domain_escaped = re.escape(base_domain)
    js_url_patterns = [
        rf'["\'](https?://{base_domain_escaped}/[^"\']+)["\']',  # Any URL in quotes
    ]
    for pattern in js_url_patterns:
        for match in re.finditer(pattern, html_content, re.IGNORECASE):
            url = match.group(1)
            # Only add JSON files and API endpoints
            if ('.json' in url or '/rest/' in url or '/api/' in url) and is_valid_url(url):
                url = html.unescape(url)
                full_url = urljoin(base_url, url)
                assets.add(full_url)
    
    # Extract images
    img_pattern = r'<img[^>]*src=["\']([^"\']+)["\'][^>]*>'
    for match in re.finditer(img_pattern, html_content, re.IGNORECASE):
        url = match.group(1)
        if is_valid_url(url):
            url = html.unescape(url)
            full_url = urljoin(base_url, url)
            assets.add(full_url)
    
    # Extract favicon and icon links
    favicon_patterns = [
        r'<link[^>]*rel=["\'](?:icon|shortcut icon|apple-touch-icon)["\'][^>]*href=["\']([^"\']+)["\']',
        r'<link[^>]*href=["\']([^"\']+)["\'][^>]*rel=["\'](?:icon|shortcut icon|apple-touch-icon)["\']',
    ]
    for pattern in favicon_patterns:
        for match in re.finditer(pattern, html_content, re.IGNORECASE):
            url = match.group(1)
            if is_valid_url(url):
                url = html.unescape(url)
                full_url = urljoin(base_url, url)
                assets.add(full_url)
    
    # Extract background images from inline styles (more precise regex)
    bg_pattern = r'background-image:\s*url\(["\']?([^"\'()]+?)["\']?\)'
    for match in re.finditer(bg_pattern, html_content, re.IGNORECASE):
        url = match.group(1).strip()
        # Clean up URL - remove any trailing CSS/JS that might have been captured
        url = url.split(';')[0].split('}')[0].split(')')[0].strip()
        if is_valid_url(url):
            url = html.unescape(url)
            full_url = urljoin(base_url, url)
            assets.add(full_url)
    
    return assets


def extract_assets_from_css(css_content: str, base_url: str) -> set:
    """Extract asset URLs (fonts, images) from CSS content."""
    assets = set()
    base_domain = extract_domain(base_url)
    
    # Extract ALL url() patterns (fonts, images, etc.) - catches all URLs including
    # multiple URLs in src: url(...) url(...) format() declarations
    url_pattern = r'url\(["\']?([^"\'()?#]+)["\']?\)'
    for match in re.finditer(url_pattern, css_content, re.IGNORECASE):
        url = match.group(1).strip()
        # Skip data URIs and empty URLs
        if not url or url.startswith('data:'):
            continue
        
        # Remove query strings and fragments (e.g., ?#iefix)
        url = url.split('?')[0].split('#')[0].strip()
        
        # Convert relative URL to absolute
        full_url = urljoin(base_url, url)
        
        # Only add if same domain
        if extract_domain(full_url) == base_domain:
            assets.add(full_url)
    
    # Extract @import URLs
    import_pattern = r'@import\s+["\']([^"\']+)["\']'
    for match in re.finditer(import_pattern, css_content, re.IGNORECASE):
        url = match.group(1).strip()
        if url and not url.startswith('data:'):
            full_url = urljoin(base_url, url)
            if extract_domain(full_url) == base_domain:
                assets.add(full_url)
    
    return assets


def convert_urls_to_relative(domain_dir: Path, base_url: str):
    """Convert absolute URLs in HTML and JavaScript files to relative paths."""
    base_domain = extract_domain(base_url)
    parsed_base = urlparse(base_url)
    base_path = parsed_base.path.rstrip('/') or '/'
    
    def url_to_relative(full_url: str, file_depth: int) -> str:
        """Convert absolute URL to relative path."""
        parsed_url = urlparse(full_url)
        url_path = parsed_url.path
        
        if file_depth == 0:
            relative_path = url_path.lstrip('/')
        else:
            up_path = '../' * file_depth
            relative_path = up_path + url_path.lstrip('/')
        
        return relative_path
    
    # Find all HTML files
    html_files = list(domain_dir.rglob('*.html'))
    
    for html_file in html_files:
        try:
            html_content = html_file.read_text('utf-8', errors='ignore')
            original_content = html_content
            
            # Get relative path from domain_dir to html_file for calculating relative paths
            html_rel_path = html_file.relative_to(domain_dir)
            html_depth = len(html_rel_path.parent.parts) if html_rel_path.parent != Path('.') else 0
            
            # Convert href attributes (CSS links, etc.)
            def replace_href(match):
                attr = match.group(1)  # href=" or href='
                full_url = match.group(2)  # The URL
                if extract_domain(full_url) == base_domain:
                    relative = url_to_relative(full_url, html_depth)
                    return f'{attr}{relative}'
                return match.group(0)
            
            html_content = re.sub(
                r'(href=["\'])(https?://[^"\']+)',
                replace_href,
                html_content,
                flags=re.IGNORECASE
            )
            
            # Convert src attributes (scripts, images)
            def replace_src(match):
                attr = match.group(1)  # src=" or src='
                full_url = match.group(2)  # The URL
                if extract_domain(full_url) == base_domain:
                    relative = url_to_relative(full_url, html_depth)
                    return f'{attr}{relative}'
                return match.group(0)
            
            html_content = re.sub(
                r'(src=["\'])(https?://[^"\']+)',
                replace_src,
                html_content,
                flags=re.IGNORECASE
            )
            
            # Convert absolute URLs in JavaScript code (for AJAX/fetch requests)
            # Pattern 1: Strings in JavaScript code like "https://domain.com/path"
            def replace_js_url(match):
                quote = match.group(1)  # " or '
                full_url = match.group(2)
                if extract_domain(full_url) == base_domain:
                    relative = url_to_relative(full_url, html_depth)
                    return f'{quote}{relative}{quote}'
                return match.group(0)
            
            # Replace URLs in JavaScript strings (both single and double quotes)
            # Use dynamic domain from base_url instead of hardcoded domain
            base_domain_escaped = re.escape(base_domain)
            html_content = re.sub(
                rf'(["\'])(https?://{base_domain_escaped}/[^"\']+)\1',
                replace_js_url,
                html_content,
                flags=re.IGNORECASE
            )
            
            # Also handle URLs without quotes (in JavaScript variables)
            def replace_js_url_no_quote(match):
                full_url = match.group(1)
                if extract_domain(full_url) == base_domain:
                    relative = url_to_relative(full_url, html_depth)
                    return relative
                return match.group(0)
            
            # Replace URLs in JavaScript code (e.g., XMLHttpRequest, fetch, etc.)
            html_content = re.sub(
                rf'https://{base_domain_escaped}/([^\s"\'<>]+)',
                replace_js_url_no_quote,
                html_content,
                flags=re.IGNORECASE
            )
            
            # Convert background-image URLs in style attributes and style tags
            def convert_bg_url(match):
                style_content = match.group(1)
                # Find url() patterns in style and convert them
                def replace_url_in_style(url_match):
                    url = url_match.group(1)
                    if extract_domain(url) == base_domain:
                        relative = url_to_relative(url, html_depth)
                        quote = url_match.group(2) if len(url_match.groups()) > 1 and url_match.group(2) else ''
                        return f'url({quote}{relative}{quote})'
                    return url_match.group(0)
                
                style_content = re.sub(
                    r'url\((["\']?)(https?://[^"\'()]+)\1\)',
                    replace_url_in_style,
                    style_content,
                    flags=re.IGNORECASE
                )
                return f'style="{style_content}"'
            
            html_content = re.sub(
                r'style=["\']([^"\']+)["\']',
                convert_bg_url,
                html_content,
                flags=re.IGNORECASE
            )
            
            # Also convert URLs in <style> tags (CSS content)
            def convert_style_tag_url(match):
                full_match = match.group(0)
                style_tag_content = match.group(1)
                
                # Replace URLs in url() functions in CSS
                def replace_url_in_css(m):
                    quote = m.group(1) if m.lastindex >= 1 else ''
                    url = m.group(2) if m.lastindex >= 2 else m.group(1)
                    if extract_domain(url) == base_domain:
                        relative = url_to_relative(url, html_depth)
                        return f'url({quote}{relative}{quote})'
                    return m.group(0)
                
                # Pattern for url() functions - use dynamic domain
                base_domain_escaped = re.escape(base_domain)
                style_tag_content = re.sub(
                    rf'url\((["\']?)(https?://{base_domain_escaped}/[^"\'()]+)\2\)',
                    replace_url_in_css,
                    style_tag_content,
                    flags=re.IGNORECASE
                )
                
                # Replace standalone URLs in CSS (not in url(), e.g., in @import)
                def replace_standalone_url(m):
                    url = m.group(0)
                    if extract_domain(url) == base_domain:
                        relative = url_to_relative(url, html_depth)
                        return relative
                    return m.group(0)
                
                # Use dynamic domain from base_url instead of hardcoded domain
                base_domain_escaped = re.escape(base_domain)
                style_tag_content = re.sub(
                    rf'https://{base_domain_escaped}/[^\s;}})]+',
                    replace_standalone_url,
                    style_tag_content,
                    flags=re.IGNORECASE
                )
                
                return f'<style>{style_tag_content}</style>'
            
            # Match style tags (including multiline)
            html_content = re.sub(
                r'<style[^>]*>([^<]*(?:<[^/][^>]*>[^<]*)*)</style>',
                convert_style_tag_url,
                html_content,
                flags=re.IGNORECASE | re.DOTALL
            )
            
            # Only write if content changed
            if html_content != original_content:
                html_file.write_text(html_content, 'utf-8')
                print(f"[progress] Updated URLs in {html_file.relative_to(domain_dir)}")
        except Exception as e:
            print(f"[warn] Failed to convert URLs in {html_file}: {e}")


def download_assets_standard_python(url: str, domain_dir: Path, num_threads: int = 10):
    """Download webpage and assets using standard Python tools with threading."""
    file_counter = [0]
    
    # Create session with browser-like headers
    session = requests.Session()
    session.verify = False
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
        'Accept-Encoding': 'gzip, deflate, br',
        'Connection': 'keep-alive',
        'Upgrade-Insecure-Requests': '1',
    })
    
    # Download main HTML page
    print(f"[fetch] [0] Fetching main page {url}...")
    try:
        response = session.get(url, timeout=30)
        status_code = response.status_code
        
        if 200 <= status_code < 300:
            print(f"[fetch] [0] ✓ HTTP {status_code} - {url}")
            
            # Determine HTML file name
            parsed = urlparse(url)
            html_filename = parsed.path.strip('/').split('/')[-1] or 'index.html'
            if not html_filename.endswith('.html'):
                html_filename = 'index.html'
            
            html_path = domain_dir / html_filename
            html_path.parent.mkdir(parents=True, exist_ok=True)
            html_path.write_text(response.text, encoding='utf-8')
            
            # Extract assets from HTML
            print(f"[progress] Extracting assets from HTML...")
            assets = extract_assets_from_html(response.text, url)
            print(f"[progress] Found {len(assets)} assets to download")
            
            # Download assets in parallel (recursively download CSS assets like fonts)
            downloaded_files = set()
            
            def download_asset_recursive(asset_url, depth=0):
                """Download a single asset and recursively download assets from CSS files."""
                if asset_url in downloaded_files or depth > 3:  # Prevent infinite recursion
                    return True
                
                parsed_asset = urlparse(asset_url)
                # Create relative path structure
                asset_path = parsed_asset.path.strip('/')
                if not asset_path:
                    asset_path = 'index.html'
                
                dest_path = domain_dir / asset_path
                success = download_file_with_requests(asset_url, dest_path, session, file_counter, url)
                
                if success:
                    downloaded_files.add(asset_url)
                    
                    # If it's a CSS file, extract and download assets from it (fonts, images)
                    if dest_path.suffix.lower() == '.css' and dest_path.exists():
                        try:
                            css_content = dest_path.read_text('utf-8', errors='ignore')
                            css_assets = extract_assets_from_css(css_content, asset_url)
                            if css_assets:
                                print(f"[progress] Found {len(css_assets)} assets in CSS file {asset_path}")
                                for css_asset_url in css_assets:
                                    if css_asset_url not in downloaded_files:
                                        download_asset_recursive(css_asset_url, depth + 1)
                        except Exception as e:
                            print(f"[warn] Failed to parse CSS {asset_url}: {e}")
                
                return success
            
            if assets and num_threads > 0:
                print(f"[progress] Downloading {len(assets)} assets with {num_threads} threads...")
                
                # Use ThreadPoolExecutor for parallel downloads
                with ThreadPoolExecutor(max_workers=num_threads) as executor:
                    futures = {executor.submit(download_asset_recursive, asset_url): asset_url for asset_url in assets}
                    results = []
                    for future in as_completed(futures):
                        asset_url = futures[future]
                        try:
                            success = future.result()
                            results.append(success)
                        except Exception as e:
                            print(f"[error] Failed to download {asset_url}: {e}")
                            results.append(False)
                
                successful = sum(results)
                print(f"[progress] Downloaded {successful}/{len(assets)} assets successfully")
            elif assets:
                # Sequential download if threading disabled
                print(f"[progress] Downloading {len(assets)} assets sequentially...")
                for asset_url in assets:
                    download_asset_recursive(asset_url)
            
            # Convert absolute URLs to relative paths immediately after download
            print(f"[progress] Converting absolute URLs to relative paths...")
            try:
                convert_urls_to_relative(domain_dir, url)
            except Exception as e:
                print(f"[warn] Failed to convert URLs: {e}")
            
            return True
        else:
            print(f"[fetch] [0] ✗ HTTP {status_code} - {url}")
            return False
    except Exception as e:
        print(f"[error] Failed to download {url}: {e}")
        return False


def ensure_pages_project(token: str, account_id: str, project: str):
    """Ensure Cloudflare Pages project exists, create if missing."""
    cf = Cloudflare(api_token=token)
    try:
        cf.pages.projects.get(project, account_id=account_id)
        print(f"[cf] Project exists: {project}")
    except Exception:
        cf.pages.projects.create(
            account_id=account_id,
            name=project,
            production_branch="main",
        )
        print(f"[cf] Project created: {project}")


def deploy_pages(project: str, web_dir: Path, branch: str):
    """Deploy web directory to Cloudflare Pages."""
    cmd = [
        "npx", "wrangler", "pages", "deploy", str(web_dir),
        "--project-name", project,
        "--branch", branch,
    ]
    subprocess.run(cmd, check=True)


def load_processors(processors_dir: Path):
    """Load processor classes from processors directory, sorted by order."""
    processors = []
    
    if not processors_dir.exists():
        print(f"[warn] Processors directory not found: {processors_dir}")
        return processors
    
    # Find all Python files in processors directory
    for py_file in processors_dir.glob("*.py"):
        if py_file.name == "__init__.py":
            continue
        
        try:
            # Load module dynamically
            spec = importlib.util.spec_from_file_location(
                py_file.stem, py_file
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            
            # Find processor classes (classes with 'order' attribute and 'process' method)
            for attr_name in dir(module):
                attr = getattr(module, attr_name)
                if (isinstance(attr, type) and 
                    hasattr(attr, 'order') and 
                    hasattr(attr, 'process')):
                    processors.append(attr())
        except Exception as e:
            print(f"[warn] Failed to load processor from {py_file}: {e}")
    
    # Sort by order field (lower numbers first)
    processors.sort(key=lambda p: getattr(p, 'order', 999))
    return processors


def run_processors(processors: list, html_files: list[Path]):
    """Run processors on HTML files in order."""
    if not processors:
        print("[info] No processors to run")
        return
    
    print(f"[info] Running {len(processors)} processor(s) on {len(html_files)} HTML file(s)")
    for processor in processors:
        processor_name = processor.__class__.__name__
        print(f"[processor] Running {processor_name} (order: {processor.order})")
        processed_count = 0
        for html_file in html_files:
            try:
                processor.process(html_file)
                processed_count += 1
            except Exception as e:
                print(f"[error] Processor {processor_name} failed on {html_file}: {e}")
        print(f"[processor] {processor_name} processed {processed_count}/{len(html_files)} HTML file(s)")


def make_index(web_dir: Path, domains: list[str]):
    """Generate navigation index page."""
    links = [
        f'<li><a href="/{domain}/">{domain}</a></li>'
        for domain in sorted(domains)
    ]
    html = f"""<!doctype html>
<html>
<head>
    <title>Web Copy Tool - Index</title>
</head>
<body>
    <h1>Copied Sites</h1>
    <ul>{''.join(links)}</ul>
</body>
</html>
"""
    (web_dir / "index.html").write_text(html, "utf-8")


def show_statistics(web_dir: Path):
    """Display statistics by file type (CSS, JS, fonts) and folders."""
    from collections import defaultdict
    
    # Define file types to track
    target_extensions = {'.css', '.js', '.woff', '.woff2', '.ttf', '.otf', '.eot'}
    font_extensions = {'.woff', '.woff2', '.ttf', '.otf', '.eot'}
    
    # Collect statistics
    file_types = defaultdict(int)
    folder_stats = defaultdict(lambda: {'files': 0, 'size': 0})
    total_files = 0
    total_size = 0
    css_files = 0
    js_files = 0
    font_files = 0
    
    # Walk through all files
    for file_path in web_dir.rglob('*'):
        if file_path.is_file():
            file_size = file_path.stat().st_size
            ext = file_path.suffix.lower()
            
            # Only count target file types
            if ext in target_extensions:
                total_files += 1
                total_size += file_size
                file_types[ext] += 1
                
                # Categorize
                if ext == '.css':
                    css_files += 1
                elif ext == '.js':
                    js_files += 1
                elif ext in font_extensions:
                    font_files += 1
                
                # Get relative path from web_dir
                rel_path = file_path.relative_to(web_dir)
                # Get folder (parent directory)
                folder = rel_path.parent
                folder_str = str(folder) if folder != Path('.') else 'root'
                
                folder_stats[folder_str]['files'] += 1
                folder_stats[folder_str]['size'] += file_size
    
    # Print statistics
    print("\n" + "="*60)
    print("COPY STATISTICS")
    print("="*60)
    
    print(f"\n📊 Total Files (CSS/JS/Fonts): {total_files}")
    print(f"💾 Total Size: {total_size / 1024 / 1024:.2f} MB")
    
    # Collect sizes by type during the loop
    css_size = 0
    js_size = 0
    font_size_by_ext = defaultdict(int)
    
    # Recalculate sizes efficiently
    for file_path in web_dir.rglob('*'):
        if file_path.is_file():
            ext = file_path.suffix.lower()
            file_size = file_path.stat().st_size
            
            if ext == '.css':
                css_size += file_size
            elif ext == '.js':
                js_size += file_size
            elif ext in font_extensions:
                font_size_by_ext[ext] += file_size
    
    total_font_size = sum(font_size_by_ext.values())
    
    # File type statistics - grouped by category
    print(f"\n📁 Files by Type:")
    print("-" * 60)
    
    # CSS files - always show
    css_size_mb = css_size / 1024 / 1024
    print(f"  CSS (.css)              {css_files:6d} files ({css_size_mb:7.2f} MB)")
    
    # JS files - always show
    js_size_mb = js_size / 1024 / 1024
    print(f"  JavaScript (.js)        {js_files:6d} files ({js_size_mb:7.2f} MB)")
    
    # Font files (grouped) - always show
    font_size_mb = total_font_size / 1024 / 1024
    print(f"  Fonts (woff/woff2/ttf/otf/eot) {font_files:6d} files ({font_size_mb:7.2f} MB)")
    
    # Show font breakdown if fonts exist
    if font_files > 0:
        for ext in sorted(font_extensions):
            if file_types.get(ext, 0) > 0:
                ext_size = font_size_by_ext.get(ext, 0)
                print(f"    - {ext:6s}           {file_types[ext]:6d} files ({ext_size / 1024 / 1024:7.2f} MB)")
    
    # Performance warnings
    warnings = []
    
    # Check for large CSS files
    if css_size_mb > 0.2:  # > 200KB
        warnings.append(f"⚠️  CSS files are large ({css_size_mb:.2f} MB). Large CSS blocks rendering and delays First Contentful Paint (FCP).")
    
    # Check for large JS files
    if js_size_mb > 0.5:  # > 500KB
        warnings.append(f"⚠️  JavaScript files are large ({js_size_mb:.2f} MB). Large JS delays Time to Interactive (TTI) and blocks page interactivity.")
    
    # Check for large total size
    total_size_mb = total_size / 1024 / 1024
    if total_size_mb > 2.0:  # > 2MB
        warnings.append(f"⚠️  Total asset size is large ({total_size_mb:.2f} MB). This increases load time, especially on slow connections.")
    
    # Check for large individual files
    large_files = []
    for file_path in web_dir.rglob('*'):
        if file_path.is_file():
            ext = file_path.suffix.lower()
            if ext in target_extensions:
                file_size = file_path.stat().st_size
                file_size_mb = file_size / 1024 / 1024
                if file_size_mb > 1.0:  # > 1MB individual file
                    rel_path = file_path.relative_to(web_dir)
                    large_files.append((str(rel_path), file_size_mb, ext))
    
    if large_files:
        warnings.append(f"⚠️  Found {len(large_files)} large file(s) (>1MB). Large files increase download time and block other resources.")
        for file_path, size_mb, ext in sorted(large_files, key=lambda x: x[1], reverse=True)[:5]:
            warnings.append(f"     - {file_path} ({size_mb:.2f} MB)")
    
    # Display warnings
    if warnings:
        print(f"\n⚠️  PERFORMANCE WARNINGS:")
        print("-" * 60)
        for warning in warnings:
            print(f"  {warning}")
        print("\n💡 Why this matters:")
        print("  • Large files increase page load time and bandwidth usage")
        print("  • CSS blocks rendering - users see blank page longer")
        print("  • JavaScript blocks interactivity - page feels unresponsive")
        print("  • Large files hurt mobile users on slow connections most")
        print("  • Consider: minification, compression (gzip/brotli), code splitting, lazy loading")
        print("-" * 60)
    
    # Folder statistics (only folders containing CSS/JS/Fonts)
    print(f"\n📂 Files by Folder:")
    print("-" * 60)
    # Sort by file count, then by folder name
    sorted_folders = sorted(folder_stats.items(), key=lambda x: (x[1]['files'], x[0]), reverse=True)
    for folder, stats in sorted_folders[:20]:  # Show top 20 folders
        size_mb = stats['size'] / 1024 / 1024
        print(f"  {folder:40s} {stats['files']:6d} files ({size_mb:7.2f} MB)")
    
    if len(sorted_folders) > 20:
        print(f"  ... and {len(sorted_folders) - 20} more folders")
    
    print("="*60 + "\n")


def main():
    ap = argparse.ArgumentParser(
        description="Copy web pages and optionally deploy to Cloudflare Pages"
    )
    ap.add_argument("--account-id", help="Cloudflare account ID (required for deployment)")
    ap.add_argument("--project", dest="deploy", help="Cloudflare Pages project name to deploy to (optional)")
    ap.add_argument("--branch", default="main", help="Deployment branch (default: main)")
    ap.add_argument("--out", default="./test_output", help="Output directory (default: ./test_output)")
    ap.add_argument("--processors", default="processors", nargs='?', const="processors", help="Path to processors directory (default: processors)")
    ap.add_argument("--threads", type=int, default=10, help="Number of threads for parallel asset downloads (default: 10, set to 0 to disable)")
    ap.add_argument("--url", action="append", required=False, help="URL(s) to copy (can be repeated)")
    ap.add_argument("--serve", type=int, metavar="PORT", help="Start a local HTTP server on the specified port to serve the copied files")
    ap.add_argument("--serve-dev", type=int, metavar="PORT", help="Start a local HTTP server with live reload on file changes (dev mode)")
    ap.add_argument("--serve-only", action="store_true", help="Start server only without downloading websites (requires --serve)")
    ap.add_argument("--no-gzip", action="store_true", help="Disable gzip compression for served files (faster serving)")

    args = ap.parse_args()
    
    # Handle serve-only mode (skip downloading, just start server)
    if args.serve_only:
        if not args.serve and not args.serve_dev:
            raise SystemExit("--serve PORT or --serve-dev PORT is required when --serve-only is provided")
        web_dir = Path(args.out) / "web"
        if not web_dir.exists():
            raise SystemExit(f"Output directory {web_dir} does not exist. Run without --serve-only first to download websites.")
        # Start server directly (code is below)
        pass  # Will fall through to server startup code
    elif not args.url:
        raise SystemExit("--url is required (or use --serve-only to start server without downloading)")
    
    # Validate deployment requirements
    if args.deploy:
        if not args.account_id:
            raise SystemExit("--account-id is required when --deploy is provided")
        token = os.environ.get("CLOUDFLARE_API_TOKEN")
        if not token:
            raise SystemExit("CLOUDFLARE_API_TOKEN environment variable is required for deployment")
    else:
        token = None

    # Setup directories
    out_dir = Path(args.out).resolve()
    web_dir = out_dir / "web"
    
    # Skip downloading if serve-only mode
    if not args.serve_only:
        if web_dir.exists():
            shutil.rmtree(web_dir)
        web_dir.mkdir(parents=True)

    # Copy each page organized by domain (skip if serve-only)
    domains = set()
    if not args.serve_only and args.url:
        for url in args.url:
            domain = extract_domain(url)
            domains.add(domain)
            domain_dir = web_dir / domain
            domain_dir.mkdir(exist_ok=True)
            
            print(f"[copy] Copying {url} to {domain_dir}")
            
            try:
                # Use standard Python tools with threading instead of pywebcopy file copying
                print(f"[info] Using standard Python tools with {args.threads} threads")
                success = download_assets_standard_python(url, domain_dir, args.threads)
                
                if success:
                    # Ensure index.html exists
                    if not (domain_dir / "index.html").exists():
                        htmls = list(domain_dir.glob("*.html"))
                        if htmls:
                            shutil.copy(htmls[0], domain_dir / "index.html")
                    
                    # Show summary
                    all_files = list(domain_dir.rglob('*'))
                    file_count = sum(1 for f in all_files if f.is_file())
                    html_count = len(list(domain_dir.rglob('*.html')))
                    css_count = len(list(domain_dir.rglob('*.css')))
                    js_count = len(list(domain_dir.rglob('*.js')))
                    image_extensions = {'.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico', '.webp', '.avif', '.apng'}
                    image_count = len([f for f in all_files if f.is_file() and f.suffix.lower() in image_extensions])
                    
                    print(f"[ok] ✓ Copied {url}")
                    print(f"     Files: {file_count} total ({html_count} HTML, {css_count} CSS, {js_count} JS, {image_count} images)")
                else:
                    print(f"[error] ✗ Failed to copy {url}")
            except Exception as e:
                print(f"[error] ✗ Failed to copy {url}: {e}")
        
        # OLD CODE BELOW - using pywebcopy (commented out)
        """
        
        try:
            # Use standard Python tools with threading instead of pywebcopy file copying
            print(f"[info] Using standard Python tools with {args.threads} threads")
            success = download_assets_standard_python(url, domain_dir, args.threads)
            
            if success:
                # Ensure index.html exists
                if not (domain_dir / "index.html").exists():
                    htmls = list(domain_dir.glob("*.html"))
                    if htmls:
                        shutil.copy(htmls[0], domain_dir / "index.html")
                
                # Convert absolute URLs to relative paths in HTML files
                print(f"[progress] Converting absolute URLs to relative paths...")
                try:
                    convert_urls_to_relative(domain_dir, url)
                except Exception as e:
                    print(f"[warn] Failed to convert URLs: {e}")
                    import traceback
                    traceback.print_exc()
                
                # Show summary
                all_files = list(domain_dir.rglob('*'))
                file_count = sum(1 for f in all_files if f.is_file())
                html_count = len(list(domain_dir.rglob('*.html')))
                css_count = len(list(domain_dir.rglob('*.css')))
                js_count = len(list(domain_dir.rglob('*.js')))
                image_extensions = {'.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico', '.webp', '.avif', '.apng'}
                image_count = len([f for f in all_files if f.is_file() and f.suffix.lower() in image_extensions])
                
                print(f"[ok] ✓ Copied {url}")
                print(f"     Files: {file_count} total ({html_count} HTML, {css_count} CSS, {js_count} JS, {image_count} images)")
            else:
                print(f"[error] ✗ Failed to copy {url}")
        
        except Exception as e:
            print(f"[error] ✗ Failed to copy {url}: {e}")
        
        # Skip pywebcopy approach - commented out for now
        """
        # Use a temporary directory for pywebcopy
        temp_dir = domain_dir / ".temp"
        temp_dir.mkdir(exist_ok=True)
        
        try:
            # Configure latest Chrome user agent to bypass bot protection
            chrome_user_agent = (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
            
            # Set user agent in pywebcopy config
            config = get_config(
                project_url=url,
                project_folder=str(temp_dir),
                project_name="site",
            )
            config['http_headers'] = {
                'User-Agent': chrome_user_agent,
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
                'Accept-Language': 'en-US,en;q=0.9',
                'Accept-Encoding': 'gzip, deflate, br, zstd',
                'Connection': 'keep-alive',
                'Upgrade-Insecure-Requests': '1',
                'Sec-Fetch-Dest': 'document',
                'Sec-Fetch-Mode': 'navigate',
                'Sec-Fetch-Site': 'none',
                'Sec-Fetch-User': '?1',
                'Cache-Control': 'max-age=0',
                'DNT': '1',  # Do Not Track
            }
            
            # Configure connection settings
            config['delay'] = 1  # Delay between requests to avoid rate limiting
            
            # Configure threading for parallel asset downloads
            if args.threads > 0:
                config['threaded'] = True
                print(f"[info] Parallel downloads enabled with {args.threads} threads")
            else:
                config['threaded'] = False
                print("[info] Sequential downloads (threading disabled)")
            
            # Use the configured save_webpage
            page = config.create_page()
            
            # Disable SSL verification to avoid certificate issues
            # This helps with sites that have SSL certificate problems
            if hasattr(page, 'session') and page.session:
                page.session.verify = False
                print(f"[info] SSL verification disabled (to handle certificate issues)")
            
            # Note: pywebcopy manages thread pool internally
            # The 'threaded' config enables/disables threading
            # Thread pool size is managed by pywebcopy's scheduler
            
            # Track files being fetched
            file_counter = [0]  # Use list to allow modification in nested scope
            seen_urls = set()
            
            def log_fetch(file_url, status=None):
                """Log each file being fetched."""
                if file_url in seen_urls:
                    return
                seen_urls.add(file_url)
                file_counter[0] += 1
                if status is not None:
                    status_msg = "✓" if 200 <= status < 300 else "✗"
                    print(f"[fetch] [{file_counter[0]}] {status_msg} HTTP {status} - {file_url}")
                else:
                    print(f"[fetch] [{file_counter[0]}] Fetching {file_url}...")
            
            # Hook into requests library to intercept all HTTP calls
            import requests
            original_request = requests.Session.request
            
            def logged_request(self, method, url, **kwargs):
                """Intercept HTTP requests to log file fetches."""
                log_fetch(url)
                try:
                    response = original_request(self, method, url, **kwargs)
                    log_fetch(url, response.status_code)
                    return response
                except Exception as e:
                    print(f"[fetch] ✗ Failed - {url}: {str(e)[:100]}")
                    raise
            
            # Patch the session's request method
            if hasattr(page, 'session') and page.session:
                page.session.request = lambda method, url, **kwargs: logged_request(page.session, method, url, **kwargs)
            
            print(f"[fetch] [0] Fetching main page {url}...")
            seen_urls.add(url)  # Don't log main URL twice
            page.get(url)
            
            # Show response status for main page
            if hasattr(page, 'response') and page.response:
                status_code = getattr(page.response, 'status_code', None)
                if status_code:
                    status_msg = "✓" if 200 <= status_code < 300 else "✗"
                    print(f"[fetch] [0] {status_msg} HTTP {status_code} - {url}")
                else:
                    print(f"[fetch] [0] Response received - {url}")
            else:
                print(f"[fetch] [0] Processing... - {url}")
            
            print(f"[progress] Downloading assets...")
            page.save_complete(pop=False)
            
            # Show download progress
            if hasattr(page, 'get_files'):
                try:
                    files = page.get_files()
                    print(f"[progress] Downloaded {len(files)} assets")
                except:
                    pass
            
            # Flatten folder structure
            # pywebcopy creates: temp_dir/site/domain/...
            print(f"[progress] Organizing files...")
            site_dir = temp_dir / "site"
            files_moved = False
            
            # Wait a moment for filesystem to sync
            import time
            time.sleep(0.2)
            
            if site_dir.exists():
                # Use os.listdir for more reliable directory listing
                import os
                try:
                    site_items = [site_dir / name for name in os.listdir(site_dir)]
                except OSError:
                    site_items = list(site_dir.iterdir())
                
                # Check if there's a nested domain directory
                domain_subdir = site_dir / domain
                target_dir = None
                
                # Check if domain_subdir exists (try multiple methods)
                if domain_subdir.exists():
                    target_dir = domain_subdir
                else:
                    # Look for domain as a subdirectory
                    for item in site_items:
                        if item.name == domain and (item.is_dir() or item.exists()):
                            target_dir = item
                            break
                
                if target_dir and target_dir.exists():
                    print(f"[progress] Moving files from {target_dir}...")
                    print(f"[progress] Moving files from {domain_subdir}...")
                    # Move contents from domain subdirectory (including subdirectories like static/)
                    try:
                        items = list(domain_subdir.iterdir())
                        print(f"[progress] Found {len(items)} items to move")
                        for item in items:
                            dest = domain_dir / item.name
                            try:
                                if item.is_dir():
                                    # Move directory (merge if exists)
                                    if dest.exists() and dest.is_dir():
                                        # Merge directories
                                        for src_file in item.rglob('*'):
                                            if src_file.is_file():
                                                rel_path = src_file.relative_to(item)
                                                dest_file = dest / rel_path
                                                dest_file.parent.mkdir(parents=True, exist_ok=True)
                                                shutil.copy2(str(src_file), str(dest_file))
                                        shutil.rmtree(item)
                                    else:
                                        # Move directory
                                        shutil.move(str(item), domain_dir)
                                else:
                                    # Move file
                                    if dest.exists():
                                        dest.unlink()  # Remove existing file
                                    shutil.move(str(item), domain_dir)
                                files_moved = True
                                print(f"[progress] Moved {item.name}")
                            except Exception as move_error:
                                print(f"[warn] Failed to move {item.name}: {move_error}")
                        # Remove empty domain subdirectory
                        try:
                            target_dir.rmdir()
                        except OSError:
                            pass  # Directory not empty or doesn't exist
                    except Exception as e:
                        print(f"[error] Error moving files: {e}")
                else:
                    # Move items directly from site directory
                    print(f"[progress] Moving files from {site_dir}...")
                    items = list(site_dir.iterdir())
                    for item in items:
                        dest = domain_dir / item.name
                        if item.is_dir():
                            # Move directory (merge if exists)
                            if dest.exists() and dest.is_dir():
                                # Merge directories
                                for src_file in item.rglob('*'):
                                    if src_file.is_file():
                                        rel_path = src_file.relative_to(item)
                                        dest_file = dest / rel_path
                                        dest_file.parent.mkdir(parents=True, exist_ok=True)
                                        shutil.copy2(str(src_file), str(dest_file))
                                shutil.rmtree(item)
                            else:
                                shutil.move(str(item), domain_dir)
                        else:
                            # Move file
                            if dest.exists():
                                dest.unlink()
                            shutil.move(str(item), domain_dir)
                        files_moved = True
                
                # Remove site directory
                try:
                    shutil.rmtree(site_dir)
                except OSError:
                    pass
            
            # Clean up temp directory (only if empty or after moving files)
            if temp_dir.exists():
                try:
                    # Check if temp_dir is empty or only contains empty dirs
                    if not any(temp_dir.rglob('*')):
                        temp_dir.rmdir()
                    else:
                        # Force remove temp directory
                        shutil.rmtree(temp_dir)
                except OSError:
                    pass
            
            # Filter external resources from downloaded HTML files (post-processing)
            # This removes third-party static assets after download
            import re
            for html_file in domain_dir.glob("*.html"):
                html_content = html_file.read_text('utf-8', errors='ignore')
                original_content = html_content
                
                def filter_external_url(match):
                    """Filter out external URLs in HTML attributes."""
                    url_match = match.group(1)
                    # Skip if it's a relative URL or data URI
                    if url_match.startswith('/') or url_match.startswith('data:') or url_match.startswith('#'):
                        return match.group(0)
                    # Check if same domain
                    if is_same_domain(url_match, url):
                        return match.group(0)
                    # Remove external resource
                    return ''
                
                # Remove external CSS links
                html_content = re.sub(
                    r'<link[^>]*href=["\'](https?://[^"\']+)["\'][^>]*>',
                    filter_external_url,
                    html_content,
                    flags=re.IGNORECASE
                )
                
                # Remove external script sources
                html_content = re.sub(
                    r'<script[^>]*src=["\'](https?://[^"\']+)["\'][^>]*>.*?</script>',
                    filter_external_url,
                    html_content,
                    flags=re.IGNORECASE | re.DOTALL
                )
                
                # Remove external image sources
                html_content = re.sub(
                    r'<img([^>]*)\ssrc=["\'](https?://[^"\']+)["\']([^>]*)>',
                    lambda m: '' if not is_same_domain(m.group(2), url) else m.group(0),
                    html_content,
                    flags=re.IGNORECASE
                )
                
                # Only write if content changed
                if html_content != original_content:
                    html_file.write_text(html_content, 'utf-8')
            
            # Clean up temp directory
            if temp_dir.exists():
                shutil.rmtree(temp_dir)
            
            # Ensure index.html exists
            if not (domain_dir / "index.html").exists():
                htmls = list(domain_dir.glob("*.html"))
                if htmls:
                    shutil.copy(htmls[0], domain_dir / "index.html")
            
            # Show final summary
            all_files = list(domain_dir.rglob('*'))
            file_count = sum(1 for f in all_files if f.is_file())
            dir_count = sum(1 for f in all_files if f.is_dir())
            
            if file_count > 0:
                html_count = len(list(domain_dir.rglob('*.html')))
                css_count = len(list(domain_dir.rglob('*.css')))
                js_count = len(list(domain_dir.rglob('*.js')))
                image_extensions = {'.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico', '.webp', '.avif', '.apng'}
                image_count = len([f for f in all_files if f.is_file() and f.suffix.lower() in image_extensions])
                
                print(f"[ok] ✓ Copied {url}")
                print(f"     Files: {file_count} total ({html_count} HTML, {css_count} CSS, {js_count} JS, {image_count} images)")
                print(f"     Directories: {dir_count}")
            else:
                print(f"[ok] ✓ Copied {url} (no files downloaded - site may be blocking)")
        except Exception as e:
            error_msg = str(e)
            # Check if it's an SSL/TLS error
            if "SSL" in error_msg or "certificate" in error_msg.lower() or "CERTIFICATE" in error_msg or "TLS" in error_msg or "SSLError" in error_msg:
                print(f"[error] ✗ SSL/TLS error for {url}")
                print(f"     SSL Certificate verification failed")
                print(f"     Possible causes:")
                print(f"     - Invalid or expired SSL certificate")
                print(f"     - Self-signed certificate")
                print(f"     - Certificate chain issues")
                print(f"     - SSL/TLS version mismatch")
                print(f"     - Certificate hostname mismatch")
            # Check if it's a connection error
            elif "Connection refused" in error_msg or "Failed to establish" in error_msg:
                print(f"[error] ✗ Connection refused for {url}")
                print(f"     Possible causes:")
                print(f"     - Site is blocking automated requests")
                print(f"     - Network/firewall restrictions")
                print(f"     - Site requires authentication or cookies")
                print(f"     - Rate limiting or IP blocking")
                print(f"     - SSL/TLS handshake failure")
            elif "timeout" in error_msg.lower():
                print(f"[error] ✗ Connection timeout for {url}")
                print(f"     The site took too long to respond")
            elif "HTTP" in error_msg or "status" in error_msg.lower():
                print(f"[error] ✗ HTTP error for {url}: {error_msg}")
            else:
                print(f"[error] ✗ Failed to copy {url}: {error_msg}")

    # Skip processing if serve-only mode
    if not args.serve_only:
        # Load processors
        processors_dir = Path(args.processors).resolve()
        processors = load_processors(processors_dir)
        
        # Find all HTML files in web directory (excluding navigation index which is generated later)
        html_files = [f for f in web_dir.rglob("*.html") if f.name != "index.html" or f.parent != web_dir]
        
        if processors and html_files:
            run_processors(processors, html_files)

        # Generate index page
        make_index(web_dir, list(domains))
        
        # Process the navigation index.html if processors are available
        nav_index = web_dir / "index.html"
        if processors and nav_index.exists():
            print(f"[info] Processing navigation index.html with processors")
            run_processors(processors, [nav_index])

        # Show statistics
        show_statistics(web_dir)

        # Deploy if requested
        if args.deploy:
            ensure_pages_project(token, args.account_id, args.deploy)
            deploy_pages(args.deploy, web_dir, args.branch)
            print(f"[ok] Deployed to Cloudflare Pages project: {args.deploy}")

    # Start local server if requested
    if args.serve or args.serve_dev:
        if args.serve and args.serve_dev:
            raise SystemExit("Cannot use both --serve and --serve-dev at the same time")
        port = args.serve if args.serve else args.serve_dev
        dev_mode = bool(args.serve_dev)
        
        if dev_mode:
            print(f"\n[serve-dev] Starting HTTP server with live reload on port {port}...")
            print(f"[serve-dev] Serving files from: {web_dir}")
            print(f"[serve-dev] Open in browser: http://localhost:{port}/")
            print(f"[serve-dev] Live reload enabled - files will auto-reload on change")
            if args.no_gzip:
                print(f"[serve-dev] Gzip compression disabled for faster serving")
            print(f"[serve-dev] Press Ctrl+C to stop the server\n")
        else:
            print(f"\n[serve] Starting HTTP server on port {port}...")
            print(f"[serve] Serving files from: {web_dir}")
            print(f"[serve] Open in browser: http://localhost:{port}/")
            if args.no_gzip:
                print(f"[serve] Gzip compression disabled for faster serving")
            print(f"[serve] Press Ctrl+C to stop the server\n")
        
        # Change to web directory to serve files
        # Use explicit reference to global os module to avoid scoping issues
        import os as _os
        original_dir = Path.cwd()
        _os.chdir(str(web_dir))
        
        # File change event for live reload (dev mode only)
        file_changed_event = None
        if dev_mode:
            file_changed_event = threading.Event()
        
        # Create custom HTTP handler to fix Content-Length issues
        # Capture dev_mode, file_changed_event, and no_gzip in closure
        handler_dev_mode = dev_mode
        handler_file_changed_event = file_changed_event
        handler_no_gzip = args.no_gzip
        
        class FixedHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
            """HTTP handler that fixes Content-Length mismatches by reading files in binary mode."""
            
            def end_headers(self):
                # Disable caching to avoid stale content issues
                self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
                self.send_header('Pragma', 'no-cache')
                self.send_header('Expires', '0')
                # Remove Content-Length if parent class added it to avoid ERR_CONTENT_LENGTH_MISMATCH
                # _headers_buffer is a list of bytes, filter out Content-Length headers
                if hasattr(self, '_headers_buffer') and self._headers_buffer:
                    self._headers_buffer = [
                        header for header in self._headers_buffer 
                        if not header.startswith(b'Content-Length:')
                    ]
                super().end_headers()
            
            def guess_type(self, path):
                """Override to ensure correct MIME types."""
                mimetype = super().guess_type(path)
                # Ensure CSS files have correct MIME type
                if path.endswith('.css'):
                    return 'text/css'
                return mimetype
            
            def do_GET(self):
                """Override do_GET to handle live reload endpoint."""
                if handler_dev_mode and self.path == '/__reload':
                    # Server-Sent Events endpoint for live reload
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/event-stream')
                    self.send_header('Cache-Control', 'no-cache')
                    self.send_header('Connection', 'keep-alive')
                    self.end_headers()
                    
                    # Send initial connection message
                    self.wfile.write(b'data: connected\n\n')
                    self.wfile.flush()
                    
                    # Wait for file change events
                    while True:
                        if handler_file_changed_event and handler_file_changed_event.wait(timeout=1):
                            self.wfile.write(b'data: reload\n\n')
                            self.wfile.flush()
                            handler_file_changed_event.clear()
                else:
                    super().do_GET()
            
            def send_head(self):
                """Override send_head to add gzip compression for HTML, CSS, and JS files."""
                import os as _os_module
                from http import HTTPStatus
                import urllib.parse
                
                path = self.translate_path(self.path)
                f = None
                
                # Handle directories (let parent handle it)
                if _os_module.path.isdir(path):
                    parts = urllib.parse.urlsplit(self.path)
                    if not parts.path.endswith('/'):
                        # redirect browser - doing basically what apache does
                        self.send_response(HTTPStatus.MOVED_PERMANENTLY)
                        new_parts = (parts[0], parts[1], parts[2] + '/',
                                    parts[3], parts[4])
                        new_url = urllib.parse.urlunsplit(new_parts)
                        self.send_header("Location", new_url)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return None
                    for index in "index.html", "index.htm":
                        index = _os_module.path.join(path, index)
                        if _os_module.path.exists(index):
                            path = index
                            break
                    else:
                        return self.list_directory(path)
                
                ctype = self.guess_type(path)
                # check for trailing "/" which should return 404
                if path.endswith("/"):
                    self.send_error(HTTPStatus.NOT_FOUND, "File not found")
                    return None
                
                # Check if file should be compressed (HTML, CSS, or JS)
                # Skip compression if --no-gzip flag is set
                should_compress = not handler_no_gzip and path.endswith(('.html', '.css', '.js'))
                accepts_gzip = False
                if should_compress:
                    accept_encoding = self.headers.get('Accept-Encoding', '')
                    accepts_gzip = 'gzip' in accept_encoding.lower()
                
                # Handle files
                try:
                    f = open(path, 'rb')
                except OSError:
                    self.send_error(HTTPStatus.NOT_FOUND, "File not found")
                    return None
                
                try:
                    fs = _os_module.fstat(f.fileno())
                    
                    # Read file content
                    content = f.read()
                    f.close()
                    
                    # Inject live reload script into HTML files in dev mode
                    if handler_dev_mode and path.endswith('.html') and isinstance(content, bytes):
                        try:
                            html_content = content.decode('utf-8', errors='ignore')
                            # Inject live reload script before closing </body> tag
                            reload_script = '''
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
'''
                            # Insert before </body> or at end if no </body>
                            if '</body>' in html_content.lower():
                                html_content = html_content.replace('</body>', reload_script + '</body>')
                            else:
                                html_content = html_content + reload_script
                            content = html_content.encode('utf-8')
                        except Exception as e:
                            # If injection fails, use original content
                            pass
                    
                    # Compress if needed
                    if should_compress and accepts_gzip:
                        # Compress content
                        compressed = io.BytesIO()
                        with gzip.GzipFile(fileobj=compressed, mode='wb') as gz:
                            gz.write(content)
                        compressed_content = compressed.getvalue()
                        
                        # Use compressed content if it's smaller
                        if len(compressed_content) < len(content):
                            content = compressed_content
                            self.send_response(HTTPStatus.OK)
                            self.send_header("Content-type", ctype)
                            self.send_header("Content-Encoding", "gzip")
                            # Don't send Content-Length to avoid ERR_CONTENT_LENGTH_MISMATCH
                            # Browser will read until EOF with Connection: close
                            self.send_header("Last-Modified", self.date_time_string(fs.st_mtime))
                            self.send_header("Connection", "close")
                            self.end_headers()
                            return io.BytesIO(content)
                    
                    # Return uncompressed content
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-type", ctype)
                    self.send_header("Last-Modified", self.date_time_string(fs.st_mtime))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return io.BytesIO(content)
                except:
                    if f:
                        f.close()
                    raise
            
            def copyfile(self, source, outputfile):
                """Override to copy file content (handles both BytesIO and file objects)."""
                # Ensure file pointer is at the beginning
                source.seek(0)
                # Copy content
                if isinstance(source, io.BytesIO):
                    outputfile.write(source.read())
                else:
                    shutil.copyfileobj(source, outputfile)
        
        handler = FixedHTTPRequestHandler
        
        # Check if port is already in use before starting server
        import socket
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("", port))
            sock.close()
        except OSError:
            sock.close()
            print(f"[error] Port {port} is already in use. Please choose a different port.")
            print(f"[error] You can kill the process using: lsof -ti:{port} | xargs kill")
            _os.chdir(str(original_dir))
            return
        
        # Allow socket reuse to avoid "Address already in use" errors
        socketserver.TCPServer.allow_reuse_address = True
        
        # Use ThreadingTCPServer for better performance with concurrent requests
        ThreadingTCPServer = socketserver.ThreadingTCPServer
        ThreadingTCPServer.allow_reuse_address = True
        
        # Start file watcher in dev mode
        watcher = None
        if dev_mode:
            try:
                from watchdog.observers import Observer
                from watchdog.events import FileSystemEventHandler
                
                class ReloadHandler(FileSystemEventHandler):
                    """Handle file system events and trigger reload only for HTML files."""
                    def __init__(self, event):
                        self.event = event
                    
                    def on_modified(self, event):
                        if not event.is_directory:
                            # Only trigger reload for HTML files
                            if event.src_path.endswith(('.html', '.htm')):
                                # Ignore temporary files
                                if not event.src_path.endswith(('.tmp', '.swp', '.swpx', '~')):
                                    self.event.set()
                    
                    def on_created(self, event):
                        if not event.is_directory:
                            # Only trigger reload for HTML files
                            if event.src_path.endswith(('.html', '.htm')):
                                self.event.set()
                
                observer = Observer()
                observer.schedule(ReloadHandler(file_changed_event), str(web_dir), recursive=True)
                observer.start()
                watcher = observer
                print(f"[serve-dev] File watcher started, monitoring: {web_dir}")
            except ImportError:
                print("[warn] watchdog not installed. Install with: pip install watchdog")
                print("[warn] Live reload will not work without watchdog")
                dev_mode = False
            except Exception as e:
                print(f"[warn] Failed to start file watcher: {e}")
                print("[warn] Live reload disabled")
                dev_mode = False
        
        try:
            # Use ThreadingTCPServer for concurrent request handling
            with ThreadingTCPServer(("", port), handler) as httpd:
                # Set thread pool size (default is unlimited, but we can limit if needed)
                # For static file serving, 20 threads should be sufficient
                print(f"[serve] Server running with threading support (up to 20 concurrent connections)")
                httpd.serve_forever()
        except KeyboardInterrupt:
            if dev_mode:
                print("\n[serve-dev] Server stopped.")
            else:
                print("\n[serve] Server stopped.")
            if watcher:
                watcher.stop()
                watcher.join()
            _os.chdir(str(original_dir))
        except OSError as e:
            if watcher:
                watcher.stop()
                watcher.join()
            _os.chdir(str(original_dir))
            error_msg = str(e).lower()
            if "address already in use" in error_msg or "already in use" in error_msg:
                print(f"[error] Port {port} is already in use. Please choose a different port.")
                print(f"[error] You can kill the process using: lsof -ti:{port} | xargs kill")
            else:
                print(f"[error] Failed to start server: {e}")
    else:
        print("Done.")


if __name__ == "__main__":
    main()

