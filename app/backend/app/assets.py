"""Offline-safe clean studio SVG product artwork for each SKU.

Renders a crisp, frameless studio garment preview on a neutral light grey
background (#F8F9FB) tailored to colour and size so every SKU has a distinct
image URL without external CDN dependencies.
"""

from __future__ import annotations

from typing import Dict, Tuple

_PALETTE: Dict[str, Tuple[str, str, str]] = {
    "Obsidian": ("#24292f", "#374151", "#e5e7eb"),
    "Sage": ("#4b6354", "#637d6c", "#e5eee8"),
    "Sand": ("#b89f82", "#cbb499", "#f5efe6"),
}

_SIZE_SCALE: Dict[str, Tuple[int, str]] = {
    "S": (0, "Size S · Tailored"),
    "M": (6, "Size M · Regular"),
    "L": (12, "Size L · Relaxed"),
}


def render_sku_svg(colour: str, size: str, sku_id: str) -> str:
    """Return a clean frameless studio overshirt SVG for a SKU."""
    body_fill, lapel_fill, accent = _PALETTE.get(
        colour, ("#334155", "#475569", "#e2e8f0")
    )
    delta, subtitle = _SIZE_SCALE.get(size, (0, f"Size {size}"))
    left = 152 - delta
    right = 328 + delta
    width = right - left

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 480" role="img" aria-label="Merino Field Overshirt in {colour}, size {size}">
  <rect width="480" height="480" fill="#f8f9fb"/>

  <!-- Garment silhouette -->
  <g>
    <!-- Sleeves -->
    <path d="M {left} 112 L {left - 56} 188 L {left - 22} 214 L {left + 4} 164 Z" fill="{lapel_fill}"/>
    <path d="M {right} 112 L {right + 56} 188 L {right + 22} 214 L {right - 4} 164 Z" fill="{lapel_fill}"/>
    <!-- Torso -->
    <rect x="{left}" y="104" width="{width}" height="248" rx="8" fill="{body_fill}"/>
    <!-- Collar -->
    <path d="M 206 104 L 240 142 L 274 104 L 260 90 L 240 114 L 220 90 Z" fill="{lapel_fill}"/>
    <!-- Placket & buttons -->
    <line x1="240" y1="142" x2="240" y2="352" stroke="{accent}" stroke-opacity="0.35" stroke-width="1.5"/>
    <circle cx="240" cy="176" r="3" fill="{accent}" fill-opacity="0.85"/>
    <circle cx="240" cy="220" r="3" fill="{accent}" fill-opacity="0.85"/>
    <circle cx="240" cy="264" r="3" fill="{accent}" fill-opacity="0.85"/>
    <circle cx="240" cy="308" r="3" fill="{accent}" fill-opacity="0.85"/>
    <!-- Chest pockets -->
    <rect x="{left + 22}" y="172" width="44" height="48" rx="4" fill="{lapel_fill}" fill-opacity="0.9"/>
    <rect x="{right - 66}" y="172" width="44" height="48" rx="4" fill="{lapel_fill}" fill-opacity="0.9"/>
  </g>

  <!-- Clean variant caption -->
  <circle cx="38" cy="436" r="6" fill="{body_fill}"/>
  <text x="52" y="440" font-family="'Noto Sans', Roboto, Arial, sans-serif" font-size="13" font-weight="400" fill="#424242">{colour} · {subtitle}</text>
  <text x="442" y="440" text-anchor="end" font-family="'Noto Sans', Roboto, Arial, sans-serif" font-size="12" font-weight="400" fill="#757575">{sku_id}</text>
</svg>
"""


def render_product_default_svg() -> str:
    """Default studio triptych when no single SKU is selected."""
    return """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 480" role="img" aria-label="Merino Field Overshirt collection">
  <rect width="480" height="480" fill="#f8f9fb"/>
  <rect x="58" y="96" width="106" height="248" rx="8" fill="#24292f"/>
  <rect x="187" y="78" width="106" height="266" rx="8" fill="#4b6354"/>
  <rect x="316" y="96" width="106" height="248" rx="8" fill="#b89f82"/>
  <text x="240" y="438" text-anchor="middle" font-family="'Noto Sans', Roboto, Arial, sans-serif" font-size="13" font-weight="400" fill="#424242">Merino Field Overshirt · Obsidian / Sage / Sand</text>
</svg>
"""
