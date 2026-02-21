"""
idml_parser.py
Parses an IDML file (which is a ZIP archive) and extracts all text content
from Stories/*.xml entries using ElementTree.
"""

import zipfile
import xml.etree.ElementTree as ET
import os


IDPKG_NS = "http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging"


def parse_idml(
    file_path: str, area: str = "entire", cleanup_non_english: bool = False,
    start_page: int = 1, end_page: int | None = None
) -> list[dict]:
    """
    Opens an .idml file and extracts text content from all Story XML files.
    Optionally filters stories based on their position in the Spreads (left/right side)
    and their page range.
    """
    results = []
    area = area.lower()

    # Validate file exists
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"IDML file not found: {file_path}")
    
    # Validate file is readable
    if not os.path.isfile(file_path):
        raise ValueError(f"Path is not a file: {file_path}")
    
    # Check file size (warn if > 100MB)
    file_size = os.path.getsize(file_path)
    if file_size > 100 * 1024 * 1024:  # 100MB
        print(f"[IDML Parser] Warning: Large file detected ({file_size / (1024*1024):.1f}MB). Processing may be slow.")
    
    if file_size == 0:
        raise ValueError("IDML file is empty")

    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            entries = zf.namelist()
            
            # 1. Map story IDs to their horizontal positions in the spreads
            story_positions = {}
            if area in ["left", "right"]:
                story_positions = _get_story_positions_from_spreads(zf)

            # 2. Map story IDs to their page numbers if range specified
            # (or if we want to be safe and only include stories that actually appear on pages)
            target_story_ids = None
            if start_page > 1 or end_page is not None:
                target_story_ids = _get_story_ids_in_page_range(zf, start_page, end_page)

            story_entries = [
                e for e in entries
                if e.startswith("Stories/") and e.endswith(".xml")
            ]

            for story_entry in story_entries:
                try:
                    story_id = os.path.splitext(os.path.basename(story_entry))[0]
                    
                    # 3. Filter by page range if requested
                    if target_story_ids is not None and story_id not in target_story_ids:
                        continue

                    # 4. Filter by area if requested
                    if area in ["left", "right"]:
                        if story_id not in story_positions:
                            # Skip stories not found on any spread if filtering by area
                            continue
                            
                        is_left, is_right = story_positions[story_id]
                        if area == "left" and not is_left:
                            continue
                        if area == "right" and not is_right:
                            continue

                    xml_bytes = zf.read(story_entry)
                    text = _extract_text_from_story_xml(xml_bytes)
                    
                    if cleanup_non_english:
                        text = _cleanup_text(text)
                    
                    if text.strip():
                        results.append({"story_name": story_id, "text": text})
                except Exception as e:
                    print(f"[IDML Parser] Failed to parse {story_entry}: {e}")

    except zipfile.BadZipFile as e:
        raise ValueError(f"Invalid or corrupted IDML file: {e}")
    except Exception as e:
        raise RuntimeError(f"Error processing IDML file: {e}")

    return results


def _get_story_ids_in_page_range(zf: zipfile.ZipFile, start_page: int, end_page: int | None) -> set[str]:
    """
    Parses designmap.xml to find which Story IDs are present on pages 
    within the [start_page, end_page] range (1-based).
    """
    target_ids = set()
    try:
        design_map_entry = next((e for e in zf.namelist() if e.lower() == "designmap.xml"), None)
        if not design_map_entry:
            return target_ids

        xml_bytes = zf.read(design_map_entry)
        root = ET.fromstring(xml_bytes)
        
        # In IDML DesignMap, pages are usually under Document element
        pages = list(root.iter("Page"))
        if not pages:
            # Try to find pages in Spreads if not in designmap (though server.js suggests they are here)
            return target_ids

        limit = end_page if (end_page and end_page <= len(pages)) else len(pages)
        
        for i in range(start_page - 1, limit):
            page = pages[i]
            # Find PageItem references
            for item in page.iter():
                # Some items might have a ParentStory attribute (like TextFrame)
                story_ref = item.attrib.get("Self")
                if story_ref and "Story" in story_ref:
                    target_ids.add(story_ref)
                
                # Also check ParentStory for frames
                parent_story = item.attrib.get("ParentStory")
                if parent_story:
                    target_ids.add(parent_story)
                    
    except Exception as e:
        print(f"[IDML Parser] Error determining page range story IDs: {e}")
        
    return target_ids


def _get_story_positions_from_spreads(zf: zipfile.ZipFile) -> dict[str, tuple[bool, bool]]:
    """
    Parses all Spread XML files to determine if each story has text frames 
    on the left side, right side, or both.
    Returns a dict: story_id -> (has_left_frame, has_right_frame)
    """
    story_map = {} # story_id -> [is_left, is_right]
    
    spread_entries = [e for e in zf.namelist() if e.startswith("Spreads/") and e.endswith(".xml")]
    
    for entry in spread_entries:
        try:
            xml_bytes = zf.read(entry)
            root = ET.fromstring(xml_bytes)
            
            # Find all TextFrame elements
            for frame in root.iter():
                try:
                    local = frame.tag.split("}")[-1] if "}" in frame.tag else frame.tag
                    if local == "TextFrame":
                        story_id = frame.attrib.get("ParentStory")
                        bounds = frame.attrib.get("GeometricBounds")
                        
                        if story_id and bounds:
                            # GeometricBounds format: "top left bottom right"
                            parts = bounds.split()
                            if len(parts) >= 4:
                                try:
                                    left = float(parts[1])
                                    right = float(parts[3])
                                    mid_x = (left + right) / 2
                                    
                                    # Heuristic: In InDesign spreads, x=0 is usually the spine.
                                    # Left page has negative x, Right page has positive x.
                                    # If it's a single page spread, it might be different, 
                                    # but let's assume mid_x < 0 is left, mid_x > 0 is right.
                                    on_left = mid_x < 0
                                    on_right = mid_x >= 0
                                    
                                    if story_id not in story_map:
                                        story_map[story_id] = [False, False]
                                    
                                    if on_left: story_map[story_id][0] = True
                                    if on_right: story_map[story_id][1] = True
                                except (ValueError, IndexError) as e:
                                    print(f"[IDML Parser] Invalid GeometricBounds format in {entry}: {bounds}")
                                    continue
                except Exception as e:
                    print(f"[IDML Parser] Error processing frame in {entry}: {e}")
                    continue
        except ET.ParseError as e:
            print(f"[IDML Parser] XML parse error in spread {entry}: {e}")
        except Exception as e:
            print(f"[IDML Parser] Error reading spread {entry}: {e}")
            
    return {k: tuple(v) for k, v in story_map.items()}


def _cleanup_text(text: str) -> str:
    """
    Heuristic: Filter out lines that look like mojibake (high non-ASCII count).
    Legacy Hindi fonts often use characters like efveoxMeve, SJeb etc.
    """
    lines = text.split("\n")
    clean_lines = []
    
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
            
        # Count non-ASCII characters
        non_ascii = len([c for c in stripped if ord(c) > 127])
        # If > 30% of characters are non-ASCII, it's likely mojibake
        if non_ascii / len(stripped) > 0.3:
            continue
        clean_lines.append(line)
        
    return "\n".join(clean_lines)


def _extract_text_from_story_xml(xml_bytes: bytes) -> str:
    """
    Walks an InDesign Story XML and collects the text from every <Content> element.
    Handles the idPkg namespace transparently.
    """
    all_text: list[str] = []

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        print(f"[IDML Parser] XML parse error: {e}")
        return ""

    # Collect all <Content> elements regardless of namespace depth
    for elem in root.iter():
        local = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
        if local == "Content" and elem.text:
            all_text.append(elem.text)

    return "\n".join(all_text)
