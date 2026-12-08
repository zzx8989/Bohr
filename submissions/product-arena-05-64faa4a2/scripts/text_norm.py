"""Shared LaTeX/unit normalization and pattern utilities for extraction and alignment."""

from __future__ import annotations

import re

UNIT_ALT = (
    r"MV/m|kV/mm|kV/m|V/m|mm/s|m/s|N/m2|"
    r"kV|mV|V|mA|uA|A|GHz|MHz|kHz|Hz|"
    r"mm2|cm2|m2|mm|um|µm|μm|nm|cm|m|"
    r"MPa|kPa|Pa|mN|kN|N|"
    r"ms|us|s|min|h|GB|MB|KB|%|deg|°C|℃|K|rpm|kg|g"
)

# Negative lookbehind blocks identifiers AND LaTeX exponents/subscripts like \nabla^2 V or \varepsilon_r^2 A
UNIT_PATTERN = re.compile(
    rf"(?<![A-Za-z0-9_^])([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*({UNIT_ALT})(?![A-Za-z0-9_])"
)

# Dimension chains such as 10 × 40 × 0.065 mm or 300 mm × 240 mm
DIM_CHAIN_PATTERN = re.compile(
    rf"(?<![A-Za-z0-9_^])(\d+(?:\.\d+)?(?:\s*(?:[×xX]|\\times)\s*\d+(?:\.\d+)?)+)\s*({UNIT_ALT})(?![A-Za-z0-9_])"
)

# Unit conversion table to canonical SI base unit
UNIT_SCALE: dict[str, tuple[float, str]] = {
    "MV/m": (1e6, "V/m"),
    "kV/mm": (1e6, "V/m"),
    "kV/m": (1e3, "V/m"),
    "V/m": (1.0, "V/m"),
    "kV": (1e3, "V"),
    "mV": (1e-3, "V"),
    "V": (1.0, "V"),
    "mA": (1e-3, "A"),
    "uA": (1e-6, "A"),
    "A": (1.0, "A"),
    "GHz": (1e9, "Hz"),
    "MHz": (1e6, "Hz"),
    "kHz": (1e3, "Hz"),
    "Hz": (1.0, "Hz"),
    "m": (1.0, "m"),
    "cm": (1e-2, "m"),
    "mm": (1e-3, "m"),
    "um": (1e-6, "m"),
    "µm": (1e-6, "m"),
    "μm": (1e-6, "m"),
    "nm": (1e-9, "m"),
    "MPa": (1e6, "Pa"),
    "kPa": (1e3, "Pa"),
    "Pa": (1.0, "Pa"),
    "kN": (1e3, "N"),
    "mN": (1e-3, "N"),
    "N": (1.0, "N"),
    "ms": (1e-3, "s"),
    "us": (1e-6, "s"),
    "s": (1.0, "s"),
    "min": (60.0, "s"),
    "h": (3600.0, "s"),
    "kg": (1e3, "g"),
    "g": (1.0, "g"),
    "℃": (1.0, "°C"),
    "°C": (1.0, "°C"),
}


KEY_SUFFIX_UNITS: dict[str, str] = {
    "um": "um",
    "mm": "mm",
    "cm": "cm",
    "nm": "nm",
    "kv": "kV",
    "mv": "mV",
    "v": "V",
    "ma": "mA",
    "hz": "Hz",
    "khz": "kHz",
    "mhz": "MHz",
    "ms": "ms",
    "us": "us",
    "s": "s",
    "n": "N",
    "mn": "mN",
    "kn": "kN",
    "pa": "Pa",
    "kpa": "kPa",
    "mpa": "MPa",
    "percent": "%",
    "cm2": "cm2",
    "mm2": "mm2",
    "mm_s": "mm/s",
}


def infer_unit_from_key(key: str) -> str:
    """Infer physical unit from key suffixes like `dielectric_thickness_um` or `pull_speed_mm_s`."""
    lower = key.split(".")[-1].lower()
    for suffix in ("mm_s", "cm2", "mm2", "percent", "khz", "mhz", "kpa", "mpa", "um", "mm", "cm", "nm", "kv", "mv", "ma", "hz", "ms", "us", "mn", "kn", "pa", "v", "s", "n"):
        if lower.endswith(f"_{suffix}"):
            return KEY_SUFFIX_UNITS[suffix]
    return ""


def clean_latex_math_for_extraction(text: str) -> str:
    """Normalize inline LaTeX notation into plain ASCII/Unicode key-value/unit expressions."""
    out = text
    out = re.sub(r"\\mu\s*\\(?:text|mathrm)\{m\}", "um", out)
    out = re.sub(r"\\(?:text|mathrm|mathbf|mathit)\{([^{}]+)\}", r" \1 ", out)
    out = out.replace(r"\varepsilon", "eps").replace(r"\mu", "u")
    out = out.replace(r"\pm", "±").replace(r"\times", "×").replace(r"\sim", "~")
    out = out.replace(r"\ ", " ").replace(r"\,", " ")
    out = re.sub(r"\bu\s+m\b", "um", out)
    # Flatten subscripts like t_{ cu } -> t_cu, g_{ air } -> g_air
    out = re.sub(r"([A-Za-z0-9])_\{([^{}]+)\}", lambda m: f"{m.group(1)}_{m.group(2).strip()}", out)
    # Strip math delimiters $...$
    out = out.replace("$", "")
    # Collapse excess spaces
    out = re.sub(r"\s{2,}", " ", out)
    return out


def canonicalize_value_unit(value: float, unit: str) -> tuple[float, str]:
    """Convert value+unit to base SI representation when known."""
    if unit in UNIT_SCALE:
        factor, base_unit = UNIT_SCALE[unit]
        return value * factor, base_unit
    return value, unit


def values_equivalent(v1: float, u1: str, v2: float, u2: str, rel_tol: float = 1e-4) -> bool:
    """Return True if two (value, unit) pairs represent the same physical quantity."""
    c1, b1 = canonicalize_value_unit(abs(v1), u1)
    c2, b2 = canonicalize_value_unit(abs(v2), u2)
    if b1 != b2 and u1 != u2:
        return False
    scale = max(abs(c1), abs(c2), 1e-12)
    return abs(c1 - c2) <= rel_tol * scale
