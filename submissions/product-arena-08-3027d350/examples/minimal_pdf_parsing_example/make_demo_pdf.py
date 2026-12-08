#!/usr/bin/env python3
"""Generate a minimal synthetic two-column scientific PDF using Python stdlib only (for self-tests)."""

from __future__ import annotations

import argparse
from pathlib import Path


def build_minimal_pdf_bytes() -> bytes:
    """Build a valid single-page two-column PDF with header, heading, equation, and table."""
    stream_lines = [
        "BT /F1 8 Tf 40 765 Td (JOURNAL OF TEST SCIENCE, VOL. 1, 2026) Tj ET",
        "BT /F1 8 Tf 530 765 Td (101) Tj ET",
        "BT /F2 16 Tf 120 720 Td (Synthetic Double-Column Electroadhesion Study) Tj ET",
        "BT /F2 11 Tf 40 680 Td (1. Introduction) Tj ET",
        "BT /F1 10 Tf 40 662 Td (Electroadhesion pads generate controllable nor-) Tj ET",
        "BT /F1 10 Tf 40 649 Td (mal force on dielectric substrates. The ideal) Tj ET",
        "BT /F1 10 Tf 40 636 Td (force scales with applied voltage squared.) Tj ET",
        "BT /F1 10 Tf 55 612 Td (Fn = 0.5 * eps * A * U^2 / d^2) Tj ET",
        "BT /F1 10 Tf 255 612 Td ((1)) Tj ET",
        "BT /F2 11 Tf 310 680 Td (2. Prototype Parameters) Tj ET",
        "BT /F1 9 Tf 315 658 Td (Electrode width) Tj ET",
        "BT /F1 9 Tf 430 658 Td (1.0 mm) Tj ET",
        "BT /F1 9 Tf 315 644 Td (Dielectric thickness) Tj ET",
        "BT /F1 9 Tf 430 644 Td (25 um) Tj ET",
        "BT /F1 9 Tf 315 630 Td (Drive voltage) Tj ET",
        "BT /F1 9 Tf 430 630 Td (1000 V) Tj ET",
        "BT /F2 9 Tf 310 612 Td (Table 1. Synthetic pad parameters) Tj ET",
    ]
    content = "\n".join(stream_lines).encode("latin1")

    objs: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 792] "
            b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n",
        f"6 0 obj\n<< /Length {len(content)} >>\nstream\n".encode("latin1")
        + content
        + b"\nendstream\nendobj\n",
    ]

    header = b"%PDF-1.4\n"
    buf = bytearray(header)
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("latin1"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin1"))
    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin1"
        )
    )
    return bytes(buf)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a minimal synthetic two-column PDF.")
    parser.add_argument("--out", required=True, help="Output PDF path.")
    args = parser.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(build_minimal_pdf_bytes())
    print(f"Wrote synthetic demo PDF to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
