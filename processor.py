"""Core PDF processor for the Meesho AWB + barcode helper.

The tool deliberately copies each page's original AWB/barcode artwork as vector PDF
content. It never re-generates barcode data or mixes content between pages.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Tuple

import fitz  # PyMuPDF

# Seen in common Meesho/Valmo, Delhivery and Shadowfax labels.
AWB_RE = re.compile(r"^(?:VL\d{10,}|\d{13,18}|SF[A-Z0-9]{8,})$", re.IGNORECASE)

@dataclass
class PageMatch:
    page_number: int
    awb: str
    clip: fitz.Rect
    barcode_rect: fitz.Rect

class ProcessingError(Exception):
    """A user-friendly error that prevents partial output when a page is ambiguous."""


def _find_page_match(page: fitz.Page, page_number: int) -> PageMatch:
    width = page.rect.width
    height = page.rect.height
    words = page.get_text("words")

    # AWB must be in the upper shipping-label area, not in invoice/order details.
    awb_words = [
        w for w in words
        if AWB_RE.fullmatch(w[4].strip())
        and width * 0.40 <= (w[0] + w[2]) / 2 <= width * 0.98
        and height * 0.20 <= (w[1] + w[3]) / 2 <= height * 0.34
    ]
    # A printed AWB must be unique in this label region; no guessing.
    if len(awb_words) != 1:
        found = [w[4] for w in awb_words]
        raise ProcessingError(
            f"Page {page_number}: original AWB number could not be identified uniquely. "
            f"Detected: {', '.join(found) if found else 'none'}. "
            "Please upload the original text/vector Meesho shipping-label PDF."
        )

    awb_word = awb_words[0]
    awb_rect = fitz.Rect(awb_word[:4])

    # The linear barcode is a vector group directly under the AWB on these labels.
    barcode_candidates: List[Tuple[float, fitz.Rect]] = []
    for drawing in page.get_drawings():
        rect = fitz.Rect(drawing["rect"])
        fill = drawing.get("fill")
        items = drawing.get("items", [])
        if not fill or max(fill) > 0.08:
            continue  # only dark-filled vector groups
        if len(items) < 20:
            continue  # barcode bars are represented by many vector items
        if rect.width < width * 0.33 or rect.height < 18 or rect.height > 90:
            continue
        if rect.x0 < width * 0.35 or rect.x1 > width * 0.995:
            continue
        if rect.y0 < awb_rect.y1 - 6 or rect.y0 > awb_rect.y1 + 32:
            continue
        if rect.y1 > height * 0.40:
            continue
        # Prefer the barcode group closest below the printed AWB; then wider artwork.
        score = abs(rect.y0 - awb_rect.y1) - (rect.width / width) * 0.01
        barcode_candidates.append((score, rect))

    if not barcode_candidates:
        raise ProcessingError(
            f"Page {page_number}: AWB {awb_word[4]} mil gaya, lekin uska linear barcode "
            "clear vector artwork ke roop mein nahi mila. Safety ke liye PDF process nahi ki gayi."
        )

    barcode_rect = min(barcode_candidates, key=lambda item: item[0])[1]

    # Some ValmoPlus labels place the AWB on a black strip. Include that strip so the
    # original white AWB text/background remains together with its original barcode.
    background_rects: List[fitz.Rect] = []
    for drawing in page.get_drawings():
        rect = fitz.Rect(drawing["rect"])
        if (
            rect.width > width * 0.30
            and rect.x0 <= awb_rect.x0 + 1
            and rect.x1 >= awb_rect.x1 - 1
            and rect.y0 >= awb_rect.y0 - 22
            and rect.y0 <= awb_rect.y0 + 2
            and rect.y1 >= awb_rect.y1 - 2
            and rect.y1 <= barcode_rect.y0 + 6
        ):
            background_rects.append(rect)

    if background_rects:
        # Tight padding around a label strip prevents a nearby full-height divider line
        # from being copied into the enlarged footer as a stray vertical bar.
        clip_x0 = min(r.x0 for r in background_rects) - 2
        clip_x1 = max([awb_rect.x1, barcode_rect.x1] + [r.x1 for r in background_rects]) + 2
    else:
        clip_x0 = min(awb_rect.x0, barcode_rect.x0) - 8
        clip_x1 = max(awb_rect.x1, barcode_rect.x1) + 8
    clip_y0 = min([awb_rect.y0 - 4] + [r.y0 - 4 for r in background_rects])
    clip_y1 = barcode_rect.y1 + 6
    clip = fitz.Rect(
        max(0, clip_x0), max(0, clip_y0), min(width, clip_x1), min(height, clip_y1)
    )

    if clip.is_empty or clip.width <= 0 or clip.height <= 0:
        raise ProcessingError(f"Page {page_number}: AWB/barcode crop area invalid. PDF process nahi hui.")

    return PageMatch(page_number, awb_word[4], clip, barcode_rect)


def process_pdf_bytes(pdf_bytes: bytes, target_width_fraction: float = 0.82) -> tuple[bytes, list[str]]:
    """Return (processed_pdf_bytes, per-page AWBs). Fails closed if any page is unclear."""
    if not pdf_bytes:
        raise ProcessingError("PDF file khali hai.")

    try:
        source = fitz.open(stream=pdf_bytes, filetype="pdf")
        output = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ProcessingError(f"PDF open nahi hui. File valid PDF hai ya nahi check karein. ({exc})") from exc

    try:
        if source.needs_pass:
            raise ProcessingError("Yeh PDF password-protected hai. Pehle password-protection hata kar upload karein.")
        if len(source) == 0:
            raise ProcessingError("PDF mein koi page nahi hai.")

        # Validate every page before changing anything so there is never a partial result.
        matches = [_find_page_match(page, i + 1) for i, page in enumerate(source)]
        awbs = [match.awb for match in matches]

        for i, match in enumerate(matches):
            page = output[i]
            page_width, page_height = page.rect.width, page.rect.height

            # Known Meesho label template has its invoice end above ~686 pt on A4 pages.
            # This also clears an earlier footer if the same PDF is processed again.
            clear_top = min(page_height - 40, max(page_height * 0.815, 686 * (page_height / 842)))
            page.draw_rect(
                fitz.Rect(14, clear_top, page_width - 14, page_height - 7),
                color=None, fill=(1, 1, 1), overlay=True
            )

            target_bottom = page_height - 14
            max_top = clear_top + 4
            target_width = page_width * target_width_fraction
            target_height = target_width * match.clip.height / match.clip.width
            available_height = target_bottom - max_top
            if target_height > available_height:
                target_width = available_height * match.clip.width / match.clip.height
                target_height = available_height
            x0 = (page_width - target_width) / 2
            y0 = target_bottom - target_height
            target = fitz.Rect(x0, y0, x0 + target_width, target_bottom)

            # Copy this page's own original vector content only; never generate a barcode.
            page.show_pdf_page(target, source, i, clip=match.clip, overlay=True)

        return output.tobytes(garbage=4, deflate=True), awbs
    finally:
        source.close()
        output.close()
