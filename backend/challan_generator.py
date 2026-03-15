from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate,
    Table,
    TableStyle,
    Paragraph,
    Spacer,
    Image as RLImage,
    HRFlowable,
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT


BASE_DIR = Path(__file__).resolve().parent
GENERATED_DIR = BASE_DIR / "generated_challans"
GENERATED_DIR.mkdir(parents=True, exist_ok=True)

BASE_PAYMENT_URL = "https://pay-challan-demo.com/pay"


def _make_qr(data: str, path: Path) -> Path:
    qr = qrcode.QRCode(version=1, box_size=4, border=2)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    img.save(str(path))
    return path


def generate_challan_pdf(vehicle: Dict, violation: Dict) -> Dict:
    """
    Generate a professional e-challan PDF using ReportLab Platypus (flowable
    layout) which is much more reliable than the low-level canvas API for
    multi-line content.

    Returns a dict with keys: challan_id, pdf_path, payment_link.
    """
    challan_id: str = violation["challan_id"]
    pdf_path = GENERATED_DIR / f"challan_{challan_id}.pdf"
    qr_path = GENERATED_DIR / f"qr_{challan_id}.png"

    payment_link = f"{BASE_PAYMENT_URL}/{vehicle['vehicle_number']}?challan={challan_id}"

    # FIX: generate QR before building PDF so it's available as a flowable
    _make_qr(payment_link, qr_path)

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
    )

    styles = getSampleStyleSheet()

    heading_style = ParagraphStyle(
        "Heading",
        parent=styles["Heading1"],
        fontSize=16,
        textColor=colors.HexColor("#1a237e"),
        alignment=TA_CENTER,
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "Sub",
        parent=styles["Normal"],
        fontSize=10,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#37474f"),
        spaceAfter=2,
    )
    label_style = ParagraphStyle(
        "Label",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#546e7a"),
    )
    value_style = ParagraphStyle(
        "Value",
        parent=styles["Normal"],
        fontSize=10,
        fontName="Helvetica-Bold",
    )
    warning_style = ParagraphStyle(
        "Warning",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#b71c1c"),
        alignment=TA_CENTER,
        spaceAfter=4,
    )
    footer_style = ParagraphStyle(
        "Footer",
        parent=styles["Normal"],
        fontSize=8,
        textColor=colors.grey,
        alignment=TA_CENTER,
    )

    # ── Format values ─────────────────────────────────────────────────────────
    ts = violation.get("timestamp", "")
    if isinstance(ts, str) and "T" in ts:
        try:
            ts = datetime.fromisoformat(ts).strftime("%d %b %Y, %I:%M %p UTC")
        except ValueError:
            pass

    excess_speed = violation["speed_kmph"] - violation["speed_limit_kmph"]

    # ── Build flowables ───────────────────────────────────────────────────────
    story = []

    # Header
    story.append(Paragraph("🚔  Traffic Police Department – Demo City", heading_style))
    story.append(Paragraph("E-Challan for Overspeeding Violation", sub_style))
    story.append(Paragraph(f"Challan ID: <b>{challan_id}</b>", sub_style))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#1a237e"), spaceAfter=8))

    # Warning banner
    story.append(
        Paragraph(
            f"⚠  Vehicle exceeded speed limit by <b>{excess_speed:.1f} km/h</b>",
            warning_style,
        )
    )
    story.append(Spacer(1, 6))

    # ── Details table ─────────────────────────────────────────────────────────
    def row(label: str, value: str):
        return [
            Paragraph(label, label_style),
            Paragraph(str(value), value_style),
        ]

    vehicle_number = vehicle.get("vehicle_number", "N/A")
    table_data = [
        row("Vehicle Number", vehicle_number),
        row("Owner Name", vehicle.get("owner_name", "N/A")),
        row("Address", vehicle.get("address", "N/A")),
        row("Vehicle Type", vehicle.get("vehicle_type", "N/A")),
        row("Phone", vehicle.get("phone", "N/A")),
        row("Email", vehicle.get("email", "N/A")),
        row("Speed Recorded", f"{violation['speed_kmph']:.1f} km/h"),
        row("Speed Limit", f"{violation['speed_limit_kmph']:.1f} km/h"),
        row("Excess Speed", f"{excess_speed:.1f} km/h"),
        row("Fine Amount", f"₹ {violation['fine_amount']:.2f}"),
        row("Date & Time", ts),
        row("Location", violation.get("location", "N/A")),
    ]

    table = Table(table_data, colWidths=[65 * mm, 105 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#e8eaf6")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#b0bec5")),
                ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#f5f5f5")]),
                ("PADDING", (0, 0), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 12))

    # ── Payment section ───────────────────────────────────────────────────────
    story.append(HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#b0bec5"), spaceAfter=6))
    story.append(
        Paragraph(
            "Pay your fine online at the link below or scan the QR code:",
            ParagraphStyle("pl", parent=styles["Normal"], fontSize=9, alignment=TA_CENTER),
        )
    )
    story.append(
        Paragraph(
            f'<link href="{payment_link}"><u>{payment_link}</u></link>',
            ParagraphStyle("link", parent=styles["Normal"], fontSize=9, textColor=colors.blue, alignment=TA_CENTER),
        )
    )
    story.append(Spacer(1, 6))

    # QR code centred
    qr_img = RLImage(str(qr_path), width=38 * mm, height=38 * mm)
    qr_img.hAlign = "CENTER"
    story.append(qr_img)
    story.append(Spacer(1, 4))
    story.append(Paragraph("Scan to Pay", ParagraphStyle("sc", parent=styles["Normal"], fontSize=8, alignment=TA_CENTER)))

    # ── Vehicle snapshot (if available) ──────────────────────────────────────
    img_path_str: Optional[str] = violation.get("image_path")
    if img_path_str and Path(img_path_str).exists():
        story.append(Spacer(1, 8))
        story.append(HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#b0bec5"), spaceAfter=4))
        story.append(
            Paragraph(
                "Violation Image",
                ParagraphStyle("vi", parent=styles["Normal"], fontSize=9, alignment=TA_CENTER, textColor=colors.HexColor("#37474f")),
            )
        )
        try:
            veh_img = RLImage(img_path_str, width=100 * mm, height=65 * mm)
            veh_img.hAlign = "CENTER"
            story.append(veh_img)
        except Exception:
            pass  # Image embedding is best-effort

    # Footer
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#b0bec5"), spaceAfter=4))
    story.append(
        Paragraph(
            "This is a computer-generated challan and does not require a physical signature.\n"
            "Non-payment within 30 days may result in prosecution.",
            footer_style,
        )
    )

    doc.build(story)

    return {
        "challan_id": challan_id,
        "pdf_path": str(pdf_path),
        "payment_link": payment_link,
    }