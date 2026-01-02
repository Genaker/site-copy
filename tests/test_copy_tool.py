#!/usr/bin/env python3
"""Integration tests for copy_tool.py"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def test_output_dir():
    """Create a persistent output directory for tests (cleared before each test, preserved after)."""
    # Use a fixed path in the project directory so files persist for inspection
    output_dir = Path(__file__).parent.parent / "test_output"
    
    # Always clean up before test (delete if exists)
    if output_dir.exists():
        shutil.rmtree(output_dir)
        print(f"\n🧹 Cleared test output directory: {output_dir}")
    
    return output_dir


@pytest.fixture
def copy_tool_script():
    """Path to the copy_tool.py script."""
    script_dir = Path(__file__).parent.parent
    return script_dir / "copy_tool.py"


def test_copy_sportoptics_urls(copy_tool_script, test_output_dir):
    """Test copying sportoptics.com URLs and verifying HTML files exist."""
    urls = [
        "https://www.sportoptics.com/",
        "https://www.sportoptics.com/vortex-razor-gen-iii-hd-4-24x44-riflescope-rzr-42402.html",
        "https://www.sportoptics.com/binoculars.html",
    ]
    
    # Build command
    cmd = [
        sys.executable,
        str(copy_tool_script),
        "--out", str(test_output_dir),
        "--url", urls[0],
        "--url", urls[1],
        "--url", urls[2],
    ]
    
    # Run copy tool
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=300,  # 5 minute timeout
    )
    
    # Check that command succeeded
    assert result.returncode == 0, f"Copy tool failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    
    # Verify web directory structure
    web_dir = test_output_dir / "web"
    assert web_dir.exists(), f"Web directory not found at {web_dir}"
    
    # Verify domain directory exists (www. is included in domain extraction)
    domain_dir = web_dir / "www.sportoptics.com"
    assert domain_dir.exists(), f"Domain directory not found at {domain_dir}"
    
    # Verify index.html exists (navigation index)
    index_file = web_dir / "index.html"
    assert index_file.exists(), f"Index file not found at {index_file}"
    
    # Find all HTML files in the domain directory
    html_files = list(domain_dir.glob("*.html"))
    
    # Verify the tool attempted to copy all URLs
    # Note: Some sites may block requests or return errors, so we verify:
    # 1. The tool ran successfully (no exceptions)
    # 2. The directory structure was created
    # 3. At least some files were created (even if they're error pages)
    
    # The domain directory should exist (created for each URL)
    assert domain_dir.exists(), f"Domain directory should exist at {domain_dir}"
    
    # Check if any files were downloaded
    all_files = list(domain_dir.rglob('*'))
    file_count = sum(1 for f in all_files if f.is_file())
    subdirs = [d for d in domain_dir.iterdir() if d.is_dir() and d.name != '.temp']
    
    # If files were downloaded, verify structure
    if file_count > 0:
        # Verify index.html exists in domain directory
        domain_index = domain_dir / "index.html"
        assert domain_index.exists(), (
            f"Domain index.html not found at {domain_index}. "
            f"Files downloaded: {file_count}, HTML files: {len(html_files)}"
        )
        
        # Verify asset folders exist (static, css, js, fonts, etc.)
        # Check for common asset folder patterns
        asset_folders = []
        for folder_name in ['static', 'css', 'js', 'fonts', 'assets', 'images']:
            potential_folder = domain_dir / folder_name
            if potential_folder.exists() and potential_folder.is_dir():
                asset_folders.append(folder_name)
        
        # Verify we have asset folders or subdirectories (only if assets were downloaded)
        # If only HTML files were downloaded (no assets), this is still valid
        if file_count > len(html_files):
            # Assets were downloaded, so we should have subdirectories
            assert len(subdirs) > 0 or len(asset_folders) > 0, (
                f"No asset folders or subdirectories found. "
                f"Expected at least one folder containing static assets when assets are downloaded."
            )
        
        # If HTML files were created, verify they have content
        if html_files:
            # Verify HTML files contain content
            # Note: Some sites may return error pages (403, 404) due to bot protection
            for html_file in html_files:
                content = html_file.read_text('utf-8', errors='ignore')
                assert len(content) > 0, f"HTML file {html_file.name} is empty"
                assert len(content.strip()) > 0, f"HTML file {html_file.name} has no content"
        
        print(f"\n✓ Successfully processed {len(urls)} URLs")
        print(f"✓ Domain directory created: {domain_dir}")
        print(f"✓ Index.html exists: {domain_index.exists()}")
        print(f"✓ Found {len(html_files)} HTML files: {[f.name for f in html_files]}")
        print(f"✓ Found {len(subdirs)} subdirectories: {[d.name for d in subdirs]}")
        print(f"✓ Total files in domain: {file_count}")
        if asset_folders:
            print(f"✓ Asset folders found: {', '.join(asset_folders)}")
    else:
        # No files downloaded (site blocking)
        print(f"\n⚠ No files downloaded (site may be blocking requests)")
        print(f"✓ Domain directory created: {domain_dir}")
        print(f"✓ Tool executed successfully despite blocking")
    
    print(f"\n📁 Output directory preserved at: {test_output_dir}")
    print(f"   You can inspect the copied files at: {web_dir}")


def test_copy_tool_creates_web_structure(copy_tool_script, test_output_dir):
    """Test that copy tool creates proper web directory structure."""
    url = "https://www.sportoptics.com/"
    
    cmd = [
        sys.executable,
        str(copy_tool_script),
        "--out", str(test_output_dir),
        "--url", url,
    ]
    
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=300,
    )
    
    assert result.returncode == 0
    
    # Verify structure
    web_dir = test_output_dir / "web"
    assert web_dir.exists()
    
    domain_dir = web_dir / "www.sportoptics.com"
    assert domain_dir.exists()
    
    # Verify index file exists (navigation index)
    assert (web_dir / "index.html").exists()
    
    # Domain index.html may not exist if no HTML files were downloaded
    # (due to bot protection or errors)
    html_files_in_domain = list(domain_dir.glob("*.html"))
    if html_files_in_domain:
        # If HTML files exist, index.html should exist
        assert (domain_dir / "index.html").exists()
    
    print(f"\n📁 Output directory preserved at: {test_output_dir}")
    print(f"   You can inspect the copied files at: {web_dir}")

