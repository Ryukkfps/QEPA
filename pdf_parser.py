"""
pdf_parser.py
Extracts text from PDF files using PyMuPDF (fitz).
"""

import fitz
import os

def parse_pdf(
    file_path: str, area: str = "entire", cleanup_non_english: bool = False,
    start_page: int = 1, end_page: int | None = None
) -> list[dict]:
    """
    Opens a .pdf file and extracts text content from all pages.
    """
    results = []
    area = area.lower()
    
    try:
        doc = fitz.open(file_path)
        num_pages = len(doc)
        limit_page = end_page if (end_page and end_page <= num_pages) else num_pages

        for i, page in enumerate(doc):
            page_num = i + 1
            if page_num < start_page or page_num > limit_page:
                continue
                
            rect = page.rect
            clip = None
            
            if area == "left":
                clip = fitz.Rect(0, 0, rect.width / 2, rect.height)
            elif area == "right":
                clip = fitz.Rect(rect.width / 2, 0, rect.width, rect.height)
                
            text = page.get_text("text", clip=clip)
            
            if cleanup_non_english:
                text = _cleanup_text(text)
                
            if text.strip():
                results.append({
                    "story_name": f"Page {i + 1}",
                    "text": text
                })
        doc.close()
    except Exception as e:
        print(f"[PDF Parser] Failed to parse {file_path}: {e}")
        
    return results


def _cleanup_text(text: str) -> str:
    """Filter out lines with high non-ASCII content (mojibake)."""
    lines = text.split("\n")
    clean_lines = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        non_ascii = len([c for c in stripped if ord(c) > 127])
        if len(stripped) > 0 and (non_ascii / len(stripped) > 0.3):
            continue
        clean_lines.append(line)
    return "\n".join(clean_lines)
