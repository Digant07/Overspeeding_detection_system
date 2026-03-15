from __future__ import annotations

import logging
import mimetypes
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Iterable, Optional

from dotenv import load_dotenv


load_dotenv()

logger = logging.getLogger(__name__)

EMAIL_HOST: Optional[str] = os.getenv("EMAIL_HOST")
EMAIL_PORT: int = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USER: Optional[str] = os.getenv("EMAIL_USER")
EMAIL_PASS: Optional[str] = os.getenv("EMAIL_PASS")
EMAIL_FROM: str = os.getenv("EMAIL_FROM", EMAIL_USER or "")


def _smtp_configured() -> bool:
    return all([EMAIL_HOST, EMAIL_PORT, EMAIL_USER, EMAIL_PASS, EMAIL_FROM])


def send_violation_email(
    to_email: str,
    subject: str,
    html_body: str,
    attachments: Iterable[str],
) -> None:
    """
    Send the e-challan email with attachments.

    Raises:
        RuntimeError: if SMTP credentials are not configured.
        smtplib.SMTPException: on delivery failure.
    """
    if not _smtp_configured():
        logger.warning(
            "Email not sent to %s — SMTP not configured. "
            "Set EMAIL_HOST, EMAIL_PORT, EMAIL_USER, EMAIL_PASS in .env",
            to_email,
        )
        # FIX: raise instead of silently returning so the caller can update
        # email_sent status correctly.
        raise RuntimeError("SMTP not configured")

    msg = EmailMessage()
    msg["From"] = EMAIL_FROM
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content("Please enable HTML to view this email.")
    msg.add_alternative(html_body, subtype="html")

    for path_str in attachments:
        if not path_str:
            continue
        path = Path(path_str)
        if not path.exists():
            logger.warning("Attachment not found, skipping: %s", path_str)
            continue

        # FIX: detect correct MIME type per attachment instead of always using
        # application/octet-stream, so email clients can preview PDFs and images.
        mime_type, _ = mimetypes.guess_type(str(path))
        if mime_type:
            maintype, subtype = mime_type.split("/", 1)
        else:
            maintype, subtype = "application", "octet-stream"

        with path.open("rb") as f:
            data = f.read()

        msg.add_attachment(
            data,
            maintype=maintype,
            subtype=subtype,
            filename=path.name,
        )
        logger.debug("Attached %s (%s/%s, %d bytes)", path.name, maintype, subtype, len(data))

    with smtplib.SMTP(EMAIL_HOST, EMAIL_PORT, timeout=30) as server:
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(EMAIL_USER, EMAIL_PASS)
        server.send_message(msg)
        logger.info("Email sent to %s | subject: %s", to_email, subject)


def build_violation_email_html(
    vehicle: dict,
    violation: dict,
    payment_link: str,
) -> str:
    """
    Build a rich HTML email body for the violation notice.
    """
    excess = violation["speed_kmph"] - violation["speed_limit_kmph"]
    ts = violation.get("timestamp", "N/A")
    # Format ISO timestamp if present
    if isinstance(ts, str) and "T" in ts:
        try:
            from datetime import datetime
            ts = datetime.fromisoformat(ts).strftime("%d %b %Y, %I:%M %p UTC")
        except ValueError:
            pass

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <style>
    body      {{ font-family: Arial, sans-serif; background: #f4f4f4; margin: 0; padding: 0; }}
    .container{{ max-width: 600px; margin: 30px auto; background: #fff;
                 border-radius: 8px; overflow: hidden;
                 box-shadow: 0 2px 8px rgba(0,0,0,.15); }}
    .header   {{ background: #1a237e; color: #fff; padding: 24px 30px; }}
    .header h2{{ margin: 0; font-size: 20px; }}
    .header p {{ margin: 4px 0 0; font-size: 13px; opacity: .85; }}
    .badge    {{ background: #b71c1c; color: #fff; display: inline-block;
                 padding: 6px 14px; border-radius: 20px; font-size: 13px;
                 margin: 16px 30px 0; }}
    .body     {{ padding: 20px 30px; }}
    table     {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
    td        {{ padding: 8px 10px; border-bottom: 1px solid #e0e0e0; font-size: 14px; }}
    td:first-child {{ color: #546e7a; width: 45%; }}
    td:last-child  {{ font-weight: bold; color: #1a237e; }}
    .pay-btn  {{ display: block; width: fit-content; margin: 24px auto;
                 background: #1a237e; color: #fff; padding: 12px 32px;
                 border-radius: 6px; text-decoration: none; font-size: 15px; }}
    .footer   {{ background: #f5f5f5; padding: 14px 30px;
                 font-size: 11px; color: #9e9e9e; text-align: center; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h2>🚔 Traffic Police Department – Demo City</h2>
      <p>E-Challan for Overspeeding – Challan ID: {violation['challan_id']}</p>
    </div>

    <span class="badge">⚠ Overspeeding by {excess:.1f} km/h</span>

    <div class="body">
      <p>Dear <strong>{vehicle.get('owner_name', 'Vehicle Owner')}</strong>,</p>
      <p>
        Your vehicle <strong>{vehicle.get('vehicle_number', 'N/A')}</strong> was detected
        travelling at <strong>{violation['speed_kmph']:.1f} km/h</strong> in a
        <strong>{violation['speed_limit_kmph']:.1f} km/h</strong> zone.
        A fine of <strong>₹ {violation['fine_amount']:.2f}</strong> has been levied.
      </p>

      <table>
        <tr><td>Challan ID</td>       <td>{violation['challan_id']}</td></tr>
        <tr><td>Vehicle Number</td>   <td>{vehicle.get('vehicle_number', 'N/A')}</td></tr>
        <tr><td>Owner Name</td>       <td>{vehicle.get('owner_name', 'N/A')}</td></tr>
        <tr><td>Speed Recorded</td>   <td>{violation['speed_kmph']:.1f} km/h</td></tr>
        <tr><td>Speed Limit</td>      <td>{violation['speed_limit_kmph']:.1f} km/h</td></tr>
        <tr><td>Fine Amount</td>      <td>₹ {violation['fine_amount']:.2f}</td></tr>
        <tr><td>Date &amp; Time</td>  <td>{ts}</td></tr>
        <tr><td>Location</td>         <td>{violation.get('location', 'N/A')}</td></tr>
      </table>

      <p style="margin-top:18px;">
        The challan PDF and violation image are attached to this email.
        Please pay within <strong>30 days</strong> to avoid prosecution.
      </p>

      <a class="pay-btn" href="{payment_link}">Pay Fine Online</a>
    </div>

    <div class="footer">
      This is an auto-generated notice. Do not reply to this email.<br/>
      Traffic Police Department, Demo City &nbsp;|&nbsp; Helpline: 1800-XXX-XXXX
    </div>
  </div>
</body>
</html>"""