"""Marketplace label cropper and AWB paste processing.

Supports the supplied seller-export templates for Amazon, Flipkart and Meesho.
It preserves each label's original barcode artwork and fails safely when SKU/qty
or page pairing cannot be identified confidently.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Iterable

import fitz  # PyMuPDF

from processor import process_pdf_bytes as process_meesho_awb, ProcessingError

MARKETPLACES = ("Amazon", "Flipkart", "Meesho")
OUTPUT_LABEL_ONLY = "Label Only (invoice remove)"
OUTPUT_LABEL_INVOICE = "Label + Invoice"
OUTPUT_LABEL_INVOICE_SEPARATE = "Label + Invoice (Separate Crops)"


@dataclass
class ItemInfo:
    sku: str
    qty: int

    def display(self) -> str:
        return f"{self.sku} × {self.qty}"


def _clean_sku(s: str) -> str:
    s = s.strip().strip("|,;:()[]{}")
    s = re.sub(r"\s+", "", s)
    return s


def _extract_qty_in_box(page: fitz.Page, box: fitz.Rect, label: str) -> int:
    candidates = []
    for w in page.get_text("words"):
        x0, y0, x1, y1, token = w[:5]
        if not box.contains(fitz.Point((x0 + x1) / 2, (y0 + y1) / 2)):
            continue
        if re.fullmatch(r"\d{1,4}", token.strip()):
            candidates.append((y0, x0, int(token)))
    candidates.sort()
    if not candidates:
        raise ProcessingError(f"{label}: invoice se Quantity clear nahi mili. File process nahi ki gayi.")
    return candidates[0][2]


def _add_sku_qty(page: fitz.Page, box: fitz.Rect, items: list[ItemInfo], fontsize: float = 9.5,
                 align: int = 0, border: bool = False) -> None:
    """Write a clear SKU/qty note inside a known blank label section."""
    if not items:
        raise ProcessingError("SKU/Quantity details missing hain.")
    if len(items) == 1:
        text = f"SKU: {items[0].sku}      QTY: {items[0].qty}"
    else:
        text = "SKU / QTY: " + "   |   ".join(item.display() for item in items)
    page.draw_rect(box, color=(0, 0, 0) if border else None, fill=(1, 1, 1), width=0.5,
                   overlay=True)
    rc = fitz.Rect(box.x0 + 5, box.y0 + 3, box.x1 - 5, box.y1 - 2)
    fs = fontsize
    while fs >= 6.5:
        result = page.insert_textbox(rc, text, fontname="hebo", fontsize=fs, color=(0, 0, 0),
                                     align=align, overlay=True)
        if result >= 0:
            return
        fs -= 0.5
    # Keep the label intact even if the note is too long; this should be rare for known templates.
    raise ProcessingError("SKU/Quantity text label ke blank area mein fit nahi ho raha. Output nahi banayi gayi.")


def _amazon_page_pairs(src: fitz.Document) -> list[tuple[int, int, fitz.Page, fitz.Page, list[ItemInfo]]]:
    if len(src) == 0 or len(src) % 2:
        raise ProcessingError("Amazon PDF mein label/invoice pages ki jodi complete nahi hai. Original download wali PDF upload karein.")
    pairs = []
    for i in range(0, len(src), 2):
        label = src[i]
        invoice = src[i + 1]
        text = invoice.get_text()
        if "Order Number" not in text or "Invoice Number" not in text:
            raise ProcessingError(f"Amazon page {i+2}: is page par invoice identify nahi hui. PDF order badla hua ho sakta hai.")
        # The supplied Amazon export has image-only shipping labels in odd pages and text/vector invoices next.
        if len(label.get_text().strip()) > 80 or not label.get_images(full=True):
            raise ProcessingError(f"Amazon page {i+1}: expected image-based shipping label nahi mila. Processing rok di gayi.")
        order = re.search(r"Order\s+Number\s*:\s*([0-9][0-9\- ]+)", text, re.I)
        if not order:
            raise ProcessingError(f"Amazon page {i+2}: invoice Order Number nahi mila.")
        sku_matches = re.findall(r"\(\s*([A-Z0-9][A-Z0-9_-]{2,})\s*\)", text)
        sku_matches = list(dict.fromkeys(_clean_sku(x) for x in sku_matches))
        # Avoid silently applying a wrong SKU for multi-SKU/ambiguous invoices.
        if len(sku_matches) != 1:
            raise ProcessingError(f"Amazon order {order.group(1).strip()}: ek unique seller SKU identify nahi hua ({', '.join(sku_matches) or 'none'}). Is order ko manually check karein.")
        qty_words = []
        for w in invoice.get_text("words"):
            x0, y0, x1, y1, token = w[:5]
            if 370 <= x0 <= 395 and 415 <= y0 <= 490 and re.fullmatch(r"\d{1,4}", token.strip()):
                qty_words.append((y0, int(token)))
        qty_words.sort()
        if not qty_words:
            raise ProcessingError(f"Amazon order {order.group(1).strip()}: invoice se item Quantity clear nahi mili.")
        # Single product SKU is supported by this layout; product quantity is the first item-row value.
        items = [ItemInfo(sku_matches[0], qty_words[0][1])]
        pairs.append((i, i + 1, label, invoice, items))
    return pairs


def _amazon_sku_box(page: fitz.Page, crop_origin: tuple[float, float] = (0, 0)) -> None:
    # The Amazon shipping label image has a clear strip above the bottom routing boxes.
    # Place SKU/Qty in the middle-left open band below the self-declaration area.
    xoff, yoff = crop_origin
    rect = fitz.Rect(25 - xoff, 635 - yoff, 570 - xoff, 678 - yoff)
    _add_sku_qty(page, rect, getattr(page, "_market_items", []), fontsize=10, border=True)


def _extract_flipkart(page: fitz.Page, page_number: int) -> list[ItemInfo]:
    text = page.get_text()
    if "AWB No." not in text or "Tax Invoice" not in text or "E-Kart Logistics" not in text:
        raise ProcessingError(f"Flipkart page {page_number}: shipping label + invoice format identify nahi hua.")
    sku_matches = re.findall(r"\|\s*([A-Z0-9]+(?:-[A-Z0-9]+)?)\s*\|", text)
    sku_matches = list(dict.fromkeys(sku_matches))
    if len(sku_matches) != 1:
        raise ProcessingError(f"Flipkart page {page_number}: invoice se ek unique SKU nahi mila ({', '.join(sku_matches) or 'none'}).")
    words = page.get_text("words")
    qty_headers = [w for w in words if w[4].strip().lower() == "qty" and 260 <= w[0] <= 310 and 475 <= w[1] <= 610]
    qty = None
    for header in sorted(qty_headers, key=lambda w: w[1]):
        hx = (header[0] + header[2]) / 2
        candidates = []
        for w in words:
            x0, y0, x1, y1, token = w[:5]
            cx = (x0 + x1) / 2
            if abs(cx - hx) <= 18 and header[3] < y0 < header[3] + 38 and re.fullmatch(r"\d{1,4}", token.strip()):
                candidates.append((y0, int(token)))
        if candidates:
            qty = sorted(candidates)[0][1]
            break
    if qty is None:
        raise ProcessingError(f"Flipkart page {page_number}: invoice se Quantity clear nahi mili. File process nahi ki gayi.")
    # Validate that label's own SKU ID/QTY row agrees with the invoice extraction.
    label_sku = re.search(r"(?m)^\s*1\s+([A-Z0-9]+(?:-[A-Z0-9]+)?)\s*\|", text)
    if label_sku and label_sku.group(1) != sku_matches[0]:
        raise ProcessingError(f"Flipkart page {page_number}: label SKU aur invoice SKU mismatch hai.")
    return [ItemInfo(sku_matches[0], qty)]


def _meesho_sku_from_label(page: fitz.Page, page_number: int) -> str:
    # SKU row moves vertically on Meesho labels with different address/label lengths.
    words = page.get_text("words")
    headers = [w for w in words if w[4].strip().lower() == "sku" and w[0] < 60 and 285 <= w[1] <= 345]
    for header in sorted(headers, key=lambda w: w[1]):
        candidates = []
        for w in words:
            x0, y0, x1, y1, token = w[:5]
            if x0 >= 190 or not (header[3] < y0 < header[3] + 35):
                continue
            cleaned = re.split(r"Free|One\s*Size|Standard", token, maxsplit=1, flags=re.I)[0]
            m = re.match(r"[A-Z0-9][A-Z0-9_-]{2,}", cleaned)
            if m and cleaned.lower() not in {"size", "sku", "qty", "color"}:
                candidates.append((y0, x0, _clean_sku(m.group(0))))
        if candidates:
            candidates.sort()
            return candidates[0][2]
    raise ProcessingError(f"Meesho page {page_number}: Product Details mein SKU clear nahi mila.")


def _extract_meesho(page: fitz.Page, page_number: int) -> list[ItemInfo]:
    text = page.get_text()
    if "Customer Address" not in text or "Product Details" not in text or "TAX INVOICE" not in text:
        raise ProcessingError(f"Meesho page {page_number}: label + invoice format identify nahi hua.")
    sku = _meesho_sku_from_label(page, page_number)
    # Read the invoice's Qty column, before the row for optional logistics/other charges.
    qty = None
    words = page.get_text("words")
    # Locate the invoice table's Qty header by its horizontal position; row coordinates can shift.
    qty_headers = [w for w in words if w[4].strip().lower() == "qty" and 155 <= w[0] <= 205 and 405 <= w[1] <= 500]
    for header in sorted(qty_headers, key=lambda w: w[1]):
        hx = (header[0] + header[2]) / 2
        candidates = []
        for w in words:
            x0, y0, x1, y1, token = w[:5]
            cx = (x0 + x1) / 2
            if abs(cx - hx) <= 18 and header[3] < y0 < header[3] + 70 and re.fullmatch(r"\d{1,4}", token.strip()):
                candidates.append((y0, int(token)))
        if candidates:
            qty = sorted(candidates)[0][1]
            break
    if qty is None:
        # Fallback to the Qty printed in the label's product-details row.
        label_qty_headers = [w for w in words if w[4].strip().lower() == "qty" and 270 <= w[0] <= 330 and 290 <= w[1] <= 350]
        for header in sorted(label_qty_headers, key=lambda w: w[1]):
            hx = (header[0] + header[2]) / 2
            candidates = []
            for w in words:
                x0, y0, x1, y1, token = w[:5]
                cx = (x0 + x1) / 2
                if abs(cx - hx) <= 18 and header[3] < y0 < header[3] + 35 and re.fullmatch(r"\d{1,4}", token.strip()):
                    candidates.append((y0, int(token)))
            if candidates:
                qty = sorted(candidates)[0][1]
                break
    if qty is None:
        raise ProcessingError(f"Meesho page {page_number}: invoice se Quantity clear nahi mili.")
    return [ItemInfo(sku, qty)]


def _label_cut_rect(marketplace: str, page: fitz.Page) -> fitz.Rect:
    width, height = page.rect.width, page.rect.height
    if marketplace == "Amazon":
        # The Amazon label itself is a full-page image with a black outer frame; invoice is next page.
        return fitz.Rect(12, 12, min(width - 12, 583), min(height - 12, 830))
    if marketplace == "Flipkart":
        # Detect the tall outer rectangle around the E-Kart label and trim off the invoice below its dashed cut line.
        verticals = []
        for d in page.get_drawings():
            r = fitz.Rect(d["rect"])
            if r.width < 2 and r.height > height * 0.35 and 15 <= r.x0 <= width - 15 and r.y0 < 50 and r.y1 < 400:
                verticals.append(r)
        if len(verticals) >= 2:
            left = min(r.x0 for r in verticals) - 2
            right = max(r.x1 for r in verticals) + 2
            top = min(r.y0 for r in verticals) - 2
            bottom = max(r.y1 for r in verticals) + 2
            return fitz.Rect(max(0, left), max(0, top), min(width, right), min(height, bottom))
        raise ProcessingError("Flipkart label ka outer crop boundary identify nahi hua. PDF process nahi ki gayi.")
    if marketplace == "Meesho":
        lines = []
        for d in page.get_drawings():
            r = fitz.Rect(d["rect"])
            if r.height < 2 and r.width > width * 0.85 and 330 <= r.y0 <= 400:
                lines.append(r.y0)
        if not lines:
            raise ProcessingError("Meesho label/invoice separator identify nahi hua. Original-format PDF upload karein.")
        cut = min(lines, key=lambda y: abs(y - 367.5))
        return fitz.Rect(10, 10, width - 10, min(height, cut + 2))
    raise ProcessingError("Marketplace crop setting unsupported hai.")


def _flipkart_invoice_cut_rect(page: fitz.Page, label_crop: fitz.Rect, page_number: int) -> fitz.Rect:
    """Find the invoice below Flipkart's dashed separator and crop it independently."""
    width, height = page.rect.width, page.rect.height
    text = page.get_text()
    if "AWB No." not in text or "Tax Invoice" not in text or "E-Kart Logistics" not in text:
        raise ProcessingError(
            f"Flipkart page {page_number}: shipping label + Tax Invoice format identify nahi hua."
        )

    # In the supplied E-Kart layout, a long horizontal dashed line separates the label
    # from the invoice. Identify it just below the label's detected outer boundary.
    separators = []
    for drawing in page.get_drawings():
        rect = fitz.Rect(drawing["rect"])
        if (
            rect.height <= 3
            and rect.width >= width * 0.75
            and rect.y0 >= label_crop.y1 - 1
            and rect.y0 <= label_crop.y1 + 22
            and rect.y0 < height * 0.60
        ):
            separators.append((abs(rect.y0 - label_crop.y1), (rect.y0 + rect.y1) / 2))
    if not separators:
        raise ProcessingError(
            f"Flipkart page {page_number}: label aur invoice ke beech separator line nahi mili. "
            "Original Flipkart PDF upload karein."
        )
    cut_y = min(separators, key=lambda item: item[0])[1]

    # Determine the invoice's actual content bounds from text and embedded images.
    # The extra margin preserves table rules, QR code, signature and footer artwork.
    boxes = []
    for block in page.get_text("dict").get("blocks", []):
        bbox = block.get("bbox")
        if not bbox:
            continue
        rect = fitz.Rect(bbox)
        if rect.y1 > cut_y + 2 and rect.y0 < height:
            boxes.append(rect)
    for info in page.get_image_info(xrefs=True):
        rect = fitz.Rect(info["bbox"])
        if rect.y1 > cut_y + 2:
            boxes.append(rect)

    if not boxes:
        raise ProcessingError(f"Flipkart page {page_number}: invoice content bounds identify nahi hue.")

    content_left = min(box.x0 for box in boxes)
    content_right = max(box.x1 for box in boxes)
    content_bottom = max(box.y1 for box in boxes)
    invoice_crop = fitz.Rect(
        max(0, content_left - 18),
        min(height, cut_y + 3),
        min(width, content_right + 18),
        min(height, content_bottom + 28),
    )
    if invoice_crop.is_empty or invoice_crop.width <= 0 or invoice_crop.height <= 0:
        raise ProcessingError(f"Flipkart page {page_number}: invoice crop area invalid hai.")
    return invoice_crop


def _build_flipkart_separate_crops(src: fitz.Document) -> tuple[bytes, bytes, list[str]]:
    """Return label-only and invoice-only PDFs as two independent byte streams.

    Each crop imports the original PDF page content as PDF vectors/images. Nothing is
    retyped, rasterized, or overlaid, so the source artwork remains unchanged.
    """
    label_pdf = fitz.open()
    invoice_pdf = fitz.open()
    try:
        for index, page in enumerate(src):
            label_crop = _label_cut_rect("Flipkart", page)
            invoice_crop = _flipkart_invoice_cut_rect(page, label_crop, index + 1)

            label_page = label_pdf.new_page(width=label_crop.width, height=label_crop.height)
            label_page.show_pdf_page(label_page.rect, src, index, clip=label_crop)

            invoice_page = invoice_pdf.new_page(width=invoice_crop.width, height=invoice_crop.height)
            invoice_page.show_pdf_page(invoice_page.rect, src, index, clip=invoice_crop)

        return (
            label_pdf.tobytes(garbage=4, deflate=True),
            invoice_pdf.tobytes(garbage=4, deflate=True),
            [
                f"Flipkart labels: {len(label_pdf)} page(s)",
                f"Flipkart invoices: {len(invoice_pdf)} page(s)",
            ],
        )
    finally:
        label_pdf.close()
        invoice_pdf.close()


def _sku_box_for_crop(marketplace: str, crop: fitz.Rect | None = None) -> fitz.Rect:
    if marketplace == "Amazon":
        original = fitz.Rect(25, 645, 290, 685)
    elif marketplace == "Flipkart":
        original = fitz.Rect(193, 302, 402, 332)
    else:
        original = fitz.Rect(14, 348, 255, 365)
    if crop is not None:
        return fitz.Rect(original.x0 - crop.x0, original.y0 - crop.y0,
                         original.x1 - crop.x0, original.y1 - crop.y0)
    return original


def _draw_sku_box(page: fitz.Page, marketplace: str, items: list[ItemInfo], crop: fitz.Rect | None = None) -> None:
    box = _sku_box_for_crop(marketplace, crop)
    _add_sku_qty(page, box, items,
                 fontsize=10 if marketplace == "Amazon" else (8.2 if marketplace == "Flipkart" else 8.1),
                 border=(marketplace == "Amazon"))


def process_label_cropper(pdf_bytes: bytes, marketplace: str, output_mode: str) -> tuple[bytes | tuple[bytes, bytes], list[str]]:
    """Create marketplace crops; separate Flipkart mode returns two independent PDFs."""
    if marketplace not in MARKETPLACES:
        raise ProcessingError("Marketplace select karein: Amazon, Flipkart ya Meesho.")
    valid_modes = (OUTPUT_LABEL_ONLY, OUTPUT_LABEL_INVOICE, OUTPUT_LABEL_INVOICE_SEPARATE)
    if output_mode not in valid_modes:
        raise ProcessingError("Output mode select karein: Label Only ya Label + Invoice.")
    if output_mode == OUTPUT_LABEL_INVOICE_SEPARATE and marketplace != "Flipkart":
        raise ProcessingError("Separate Label + Invoice crop abhi sirf Flipkart ke liye available hai.")
    try:
        src = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ProcessingError(f"PDF open nahi hui: {exc}") from exc
    out = None
    try:
        if src.needs_pass:
            raise ProcessingError("Password-protected PDF support nahi hai. Pehle PDF unlock karein.")
        if marketplace == "Flipkart" and output_mode == OUTPUT_LABEL_INVOICE_SEPARATE:
            label_data, invoice_data, notes = _build_flipkart_separate_crops(src)
            return (label_data, invoice_data), notes

        infos: dict[int, list[ItemInfo]] = {}
        invoice_pages: set[int] = set()
        if marketplace == "Amazon":
            pairs = _amazon_page_pairs(src)
            for label_idx, inv_idx, _label, _invoice, items in pairs:
                infos[label_idx] = items
                invoice_pages.add(inv_idx)
            if output_mode == OUTPUT_LABEL_ONLY:
                out = fitz.open()
                for label_idx, _inv_idx, _label, _invoice, items in pairs:
                    label = src[label_idx]
                    crop = _label_cut_rect("Amazon", label)
                    newpage = out.new_page(width=crop.width, height=crop.height)
                    newpage.show_pdf_page(newpage.rect, src, label_idx, clip=crop)
                    _draw_sku_box(newpage, "Amazon", items, crop)
            else:
                out = fitz.open(stream=pdf_bytes, filetype="pdf")
                for label_idx, _inv_idx, _label, _invoice, items in pairs:
                    _draw_sku_box(out[label_idx], "Amazon", items)
        else:
            # User requirement: Flipkart and Meesho are crop-only. SKU/Quantity must
            # NOT be added to their labels; only Amazon gets SKU/Qty annotation.
            per_page = []
            for i, page in enumerate(src):
                crop = _label_cut_rect(marketplace, page)  # validate layout before output
                per_page.append((i, page, crop))
            if output_mode == OUTPUT_LABEL_ONLY:
                out = fitz.open()
                for i, page, crop in per_page:
                    newpage = out.new_page(width=crop.width, height=crop.height)
                    newpage.show_pdf_page(newpage.rect, src, i, clip=crop)
            else:
                out = fitz.open(stream=pdf_bytes, filetype="pdf")
        if out is None or len(out) == 0:
            raise ProcessingError("Koi output label nahi bana.")
        if marketplace == "Amazon":
            names = [" + ".join(i.display() for i in items) for items in infos.values()]
        else:
            names = [f"{marketplace} label page {i + 1}" for i in range(len(out))]
        return out.tobytes(garbage=4, deflate=True), names
    finally:
        src.close()
        if out is not None:
            out.close()


def process_amazon_awb_paste(pdf_bytes: bytes) -> tuple[bytes, list[str]]:
    """Copy the original AWB + linear barcode artwork from Amazon's image label to its blank lower-right area."""
    try:
        src = fitz.open(stream=pdf_bytes, filetype="pdf")
        out = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ProcessingError(f"PDF open nahi hui: {exc}") from exc
    try:
        if src.needs_pass or len(src) == 0:
            raise ProcessingError("Amazon AWB Paste ke liye valid, unlocked PDF chahiye.")
        page_is_invoice = ["Order Number" in p.get_text() and "Invoice Number" in p.get_text() for p in src]
        label_indices = []
        if any(page_is_invoice):
            if len(src) % 2:
                raise ProcessingError("Amazon PDF mein label/invoice pages ki jodi complete nahi hai.")
            for i in range(0, len(src), 2):
                if page_is_invoice[i] or not page_is_invoice[i + 1] or not src[i].get_images(full=True):
                    raise ProcessingError(f"Amazon page {i+1}-{i+2}: expected label ke baad invoice nahi mili.")
                label_indices.append(i)
        else:
            # Also permit a label-only Amazon PDF produced by this app: one image label per page.
            for i, p in enumerate(src):
                if not p.get_images(full=True):
                    raise ProcessingError(f"Amazon page {i+1}: image-based shipping label identify nahi hua.")
                label_indices.append(i)
        # The original AWB barcode + printed number is copied as artwork, never regenerated.
        for i in label_indices:
            page = out[i]
            # Cropped Amazon Label Only output is inset by 12 pt at the original top-left.
            ox = 12 if page.rect.width < 580 and page.rect.height < 830 else 0
            oy = ox
            source_clip = fitz.Rect(70 - ox, 58 - oy, 312 - ox, 174 - oy)
            target = fitz.Rect(299 - ox, 646 - oy, 566 - ox, 773 - oy)
            page.draw_rect(target, color=(1, 1, 1), fill=(1, 1, 1), width=0, overlay=True)
            page.show_pdf_page(target, src, i, clip=source_clip, overlay=True)
        awb_notes = [f"Amazon label page {i+1}: original barcode artwork copied" for i in label_indices]
        return out.tobytes(garbage=4, deflate=True), awb_notes
    finally:
        src.close()
        out.close()


def process_awb_paste(pdf_bytes: bytes, marketplace: str) -> tuple[bytes, list[str]]:
    if marketplace == "Meesho":
        return process_meesho_awb(pdf_bytes)
    if marketplace == "Amazon":
        raise ProcessingError("AWB Paste sirf Meesho ke liye enabled hai. Amazon ke liye AWB Paste use na karein.")
    if marketplace == "Flipkart":
        raise ProcessingError("Flipkart label mein AWB/barcode pehle se hai; AWB Paste ki zarurat nahi.")
    raise ProcessingError("Marketplace select karein: Amazon, Flipkart ya Meesho.")
