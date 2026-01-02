#!/usr/bin/env python3
"""Processor to move Magento JavaScript to bottom of page and add defer attribute."""
import re
from pathlib import Path


class MoveMagentoJS:
    """Move Magento JavaScript scripts to bottom of page and add defer attribute."""
    
    order = 10  # Run after basic processors
    
    def process(self, file_path: Path):
        """Move Magento JS scripts to bottom and add defer attribute."""
        html = file_path.read_text('utf-8', errors='ignore')
        original_html = html
        
        # Get relative path for logging
        try:
            rel_path = file_path.relative_to(file_path.parents[2] if len(file_path.parts) > 2 else file_path.parent)
        except:
            rel_path = file_path.name
        
        scripts_to_move = []
        
        # Pattern 1: Script tags with src attribute (external Magento JS files)
        script_src_pattern = r'(<script[^>]*src=["\']([^"\']+)["\'][^>]*>)(\s*</script>)?'
        
        def collect_script_with_src(match):
            """Collect script tags with src that should be moved."""
            full_script = match.group(0)
            src_url = match.group(2)
            
            # Decode HTML entities in URL
            import html
            try:
                src_url_decoded = html.unescape(src_url)
            except:
                src_url_decoded = src_url
            
            # Identify Magento scripts:
            # - Scripts with src pointing to local paths (not external domains)
            # - Scripts containing 'static', 'frontend', 'Magento', or version numbers
            # - Exclude inline scripts (no src) and external scripts (http://, https://, //)
            # - Also exclude HTML-encoded external URLs (https&#x3A; etc.)
            is_external = (
                src_url_decoded.startswith('http://') or
                src_url_decoded.startswith('https://') or
                src_url_decoded.startswith('//') or
                '&#x3A;' in src_url or  # HTML-encoded colon (:)
                '&#x2F;&#x2F;' in src_url  # HTML-encoded //
            )
            
            is_magento_script = (
                src_url and
                not is_external and
                (
                    'static' in src_url_decoded or
                    'frontend' in src_url_decoded or
                    'Magento' in src_url_decoded or
                    '/js/' in src_url_decoded or
                    re.search(r'version\d+', src_url_decoded) is not None
                )
            )
            
            if is_magento_script:
                scripts_to_move.append(full_script)
                return ''  # Remove from original location
            return full_script  # Keep non-Magento scripts in place
        
        # Pattern 2: Inline scripts with type="text/x-magento-init" (Magento initialization scripts)
        magento_init_pattern = r'(<script[^>]*type=["\']text/x-magento-init["\'][^>]*>.*?</script>)'
        
        def collect_magento_init(match):
            """Collect Magento init scripts."""
            full_script = match.group(0)
            scripts_to_move.append(full_script)
            return ''  # Remove from original location
        
        # Pattern 3: Scripts with HTML-encoded type="text/javascript" (type="text&#x2F;javascript")
        # Only move inline scripts (no src attribute) that are Magento-related
        html_encoded_js_pattern = r'(<script[^>]*type=["\']text&#x2F;javascript["\'][^>]*>.*?</script>)'
        
        def collect_html_encoded_js(match):
            """Collect HTML-encoded JavaScript scripts (only inline, no external src)."""
            full_script = match.group(0)
            # Only move inline scripts (no src attribute) - external scripts with src are handled separately
            if 'src=' not in full_script.lower():
                scripts_to_move.append(full_script)
                return ''  # Remove from original location
            return full_script  # Keep scripts with src (they're external)
        
        # Pattern 4: All other inline scripts (<script>...</script> without src attribute)
        # This catches remaining inline scripts after magento-init and html-encoded are removed
        inline_script_pattern = r'(<script[^>]*(?<!src=)[^>]*>.*?</script>)'
        
        def collect_inline_scripts(match):
            """Collect all remaining inline scripts (no src attribute)."""
            full_script = match.group(0)
            # Check if script has src attribute in the opening tag (before first >)
            opening_tag_end = full_script.find('>')
            if opening_tag_end > 0:
                opening_tag = full_script[:opening_tag_end]
                has_src_in_tag = 'src=' in opening_tag.lower()
            else:
                has_src_in_tag = 'src=' in full_script.lower()
            
            # Only move inline scripts (no src attribute in tag)
            # Skip if it's magento-init or html-encoded (already handled)
            if (not has_src_in_tag and 
                'text/x-magento-init' not in opening_tag.lower() if opening_tag_end > 0 else 'text/x-magento-init' not in full_script.lower() and
                'text&#x2F;javascript' not in opening_tag.lower() if opening_tag_end > 0 else 'text&#x2F;javascript' not in full_script.lower()):
                scripts_to_move.append(full_script)
                return ''  # Remove from original location
            return full_script  # Keep scripts with src or already handled
        
        # Remove Magento scripts from their current locations
        html = re.sub(script_src_pattern, collect_script_with_src, html, flags=re.IGNORECASE)
        html = re.sub(magento_init_pattern, collect_magento_init, html, flags=re.IGNORECASE | re.DOTALL)
        html = re.sub(html_encoded_js_pattern, collect_html_encoded_js, html, flags=re.IGNORECASE | re.DOTALL)
        html = re.sub(inline_script_pattern, collect_inline_scripts, html, flags=re.IGNORECASE | re.DOTALL)
        
        # If we found scripts to move, add them before </body> tag
        if scripts_to_move:
            # Separate scripts into two groups: scripts with src and inline scripts
            scripts_with_src = []
            inline_scripts = []
            
            for script in scripts_to_move:
                # Check if script has src attribute
                if 'src=' in script.lower():
                    scripts_with_src.append(script)
                else:
                    inline_scripts.append(script)
            
            # Add defer attribute to scripts with src
            deferred_src_scripts = []
            for script in scripts_with_src:
                # Add defer attribute if not already present
                if 'defer' not in script.lower():
                    # Insert defer before closing > or before />
                    script = re.sub(
                        r'(>|/>)',
                        r' defer\1',
                        script,
                        count=1
                    )
                deferred_src_scripts.append(script)
            
            # Add defer attribute to inline scripts (even though it doesn't do anything for inline scripts)
            deferred_inline_scripts = []
            for script in inline_scripts:
                # Add defer attribute if not already present
                if 'defer' not in script.lower():
                    # For inline scripts, add defer before the closing > of opening tag
                    # Pattern: <script ... > -> <script ... defer>
                    script = re.sub(
                        r'(<script[^>]*)(>)',
                        r'\1 defer\2',
                        script,
                        count=1,
                        flags=re.IGNORECASE
                    )
                deferred_inline_scripts.append(script)
            
            # Combine: scripts with src first, then inline scripts
            all_deferred_scripts = deferred_src_scripts + deferred_inline_scripts
            scripts_html = '\n    '.join(all_deferred_scripts)
            
            # Find </body> tag and insert scripts before it
            body_close_pattern = r'(</body>)'
            
            if re.search(body_close_pattern, html, re.IGNORECASE):
                # Use a lambda to avoid f-string backslash issues
                html = re.sub(
                    body_close_pattern,
                    lambda m: f'    {scripts_html}\n{m.group(1)}',
                    html,
                    flags=re.IGNORECASE
                )
            else:
                # If no </body> tag, append before </html>
                html_close_pattern = r'(</html>)'
                html = re.sub(
                    html_close_pattern,
                    lambda m: f'    {scripts_html}\n{m.group(1)}',
                    html,
                    flags=re.IGNORECASE
                )
        
        # Only write if content changed
        if html != original_html:
            file_path.write_text(html, 'utf-8')
            print(f"[processor] {rel_path}: Moved {len(scripts_to_move)} Magento script(s) to bottom with defer")
        elif scripts_to_move:
            print(f"[processor] {rel_path}: No Magento scripts found to move")

