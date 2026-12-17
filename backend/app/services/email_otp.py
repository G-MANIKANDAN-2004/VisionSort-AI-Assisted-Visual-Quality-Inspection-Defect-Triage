"""Cryptographic email OTP generation, hashing, SMTP delivery, and verification."""
import hashlib
import hmac
import json
import logging
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

logger = logging.getLogger("visionsort.otp")

from dotenv import dotenv_values
from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import (
    ENV_PATH,
    OTP_EXPIRY_MINUTES,
    OTP_MAX_ATTEMPTS,
    OTP_RESEND_COOLDOWN_SECONDS,
    SECRET_KEY,
    SMTP_FROM,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USE_SSL,
    SMTP_USERNAME,
)
from ..models import EmailOTP

VALID_PURPOSES = {"REGISTER", "LOGIN", "PASSWORD_RESET", "PASSWORD_CHANGE"}
_BOOT_SMTP = (SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM, SMTP_USE_SSL)


def get_smtp_settings() -> dict:
    """Resolve SMTP settings dynamically from .env (preserving explicit test monkeypatches)."""
    if (SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM, SMTP_USE_SSL) != _BOOT_SMTP:
        host = (SMTP_HOST or "").strip()
        port = int(SMTP_PORT or 587)
        user = (SMTP_USERNAME or "").strip()
        pwd = SMTP_PASSWORD or ""
        sender = (SMTP_FROM or "").strip() or user
        use_ssl = bool(SMTP_USE_SSL) or port == 465
    else:
        file_vals = dotenv_values(ENV_PATH) if ENV_PATH.is_file() else {}
        host = str(file_vals.get("SMTP_HOST") or SMTP_HOST or "").strip()
        port = int(str(file_vals.get("SMTP_PORT") or SMTP_PORT or "587").strip() or "587")
        user = str(file_vals.get("SMTP_USERNAME") or SMTP_USERNAME or "").strip()
        pwd = str(file_vals.get("SMTP_PASSWORD") or SMTP_PASSWORD or "").strip()
        sender = str(file_vals.get("SMTP_FROM") or SMTP_FROM or "").strip() or user
        raw_ssl = str(file_vals.get("SMTP_USE_SSL") or SMTP_USE_SSL or "false").strip().lower()
        use_ssl = (raw_ssl == "true") or (port == 465)

    if "gmail.com" in host.lower() and len(pwd.replace(" ", "")) == 16:
        pwd = pwd.replace(" ", "")
    return {"host": host, "port": port, "username": user, "password": pwd, "sender": sender, "use_ssl": use_ssl}


def smtp_configured() -> bool:
    cfg = get_smtp_settings()
    return all((cfg["host"], cfg["username"], cfg["password"], cfg["sender"]))


def _resolved_smtp_password() -> str:
    return get_smtp_settings()["password"]


def generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(email: str, purpose: str, otp: str) -> str:
    msg = f"{email.strip().lower()}:{purpose.strip().upper()}:{otp.strip()}".encode()
    return hmac.new(SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()


def _email_subject_and_body(recipient_name: str, purpose: str, otp: str) -> tuple[str, str]:
    greeting = f"Hello {recipient_name or 'VisionSort User'},"
    if purpose == "REGISTER":
        subject = "Verify your VisionSort account creation (OTP)"
        action = "complete creating your VisionSort account"
    elif purpose == "LOGIN":
        subject = "Your VisionSort Sign-In OTP"
        action = "complete signing in to your VisionSort account"
    elif purpose == "PASSWORD_CHANGE":
        subject = "Confirm your VisionSort password update (OTP)"
        action = "update your VisionSort account password"
    else:
        subject = "Reset your VisionSort password (OTP)"
        action = "reset your VisionSort password"

    body = (
        f"{greeting}\n\n"
        f"Your 6-digit verification OTP to {action} is:\n\n"
        f"    {otp}\n\n"
        f"This code expires in {OTP_EXPIRY_MINUTES} minutes and can only be used once.\n"
        "If you did not request this code, please ignore this email.\n"
    )
    return subject, body


def send_otp_email(email: str, recipient_name: str, purpose: str, otp: str) -> str:
    cfg = get_smtp_settings()
    if not all((cfg["host"], cfg["username"], cfg["password"], cfg["sender"])):
        raise HTTPException(
            503,
            "Email service is not configured. Add SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD, and SMTP_FROM in .env.",
        )

    subject, body = _email_subject_and_body(recipient_name, purpose, otp)
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = cfg["sender"]
    message["To"] = email
    message.set_content(body)

    if cfg["use_ssl"]:
        with smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=15) as smtp:
            smtp.login(cfg["username"], cfg["password"])
            smtp.send_message(message)
    else:
        with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(cfg["username"], cfg["password"])
            smtp.send_message(message)
    return "smtp"


def issue_otp(
    db: Session,
    email: str,
    purpose: str,
    recipient_name: str = "",
    payload: dict | None = None,
    enforce_cooldown: bool = True,
) -> tuple[EmailOTP, str, str]:
    clean_email = email.strip().lower()
    clean_purpose = purpose.strip().upper()
    if clean_purpose not in VALID_PURPOSES:
        raise HTTPException(422, "Invalid OTP purpose")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    latest = (
        db.query(EmailOTP)
        .filter(EmailOTP.email == clean_email, EmailOTP.purpose == clean_purpose, EmailOTP.used_at.is_(None))
        .order_by(EmailOTP.id.desc())
        .first()
    )
    if enforce_cooldown and latest is not None and latest.expires_at > now:
        elapsed = (now - latest.created_at).total_seconds()
        if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
            wait_secs = max(1, int(OTP_RESEND_COOLDOWN_SECONDS - elapsed))
            raise HTTPException(429, f"Please wait {wait_secs}s before requesting another OTP.")

    # Invalidate any previously issued unused OTPs for this email and purpose
    previous = (
        db.query(EmailOTP)
        .filter(EmailOTP.email == clean_email, EmailOTP.purpose == clean_purpose, EmailOTP.used_at.is_(None))
        .all()
    )
    for item in previous:
        item.used_at = now

    raw_otp = generate_otp()
    row = EmailOTP(
        email=clean_email,
        purpose=clean_purpose,
        otp_hash=hash_otp(clean_email, clean_purpose, raw_otp),
        payload_json=json.dumps(payload or {}),
        attempts=0,
        expires_at=now + timedelta(minutes=OTP_EXPIRY_MINUTES),
        created_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    try:
        delivery = send_otp_email(clean_email, recipient_name, clean_purpose, raw_otp)
    except HTTPException:
        db.delete(row)
        db.commit()
        raise
    except smtplib.SMTPAuthenticationError as exc:
        logger.warning("SMTP auth failed for %s: %s", clean_email, exc)
        db.delete(row)
        db.commit()
        raise HTTPException(503, "SMTP login failed. Verify SMTP_USERNAME and your App Password in .env.")
    except Exception as exc:
        logger.warning("SMTP send failed for %s: %s", clean_email, exc)
        db.delete(row)
        db.commit()
        raise HTTPException(503, "Unable to send verification email. Please check backend SMTP settings and try again.")

    return row, raw_otp, delivery


def verify_otp_code(db: Session, email: str, purpose: str, otp: str) -> EmailOTP:
    clean_email = email.strip().lower()
    clean_purpose = purpose.strip().upper()
    clean_otp = (otp or "").strip()
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    row = (
        db.query(EmailOTP)
        .filter(EmailOTP.email == clean_email, EmailOTP.purpose == clean_purpose, EmailOTP.used_at.is_(None))
        .order_by(EmailOTP.id.desc())
        .first()
    )
    if not row:
        raise HTTPException(400, "No active verification OTP found. Request a new OTP.")
    if row.expires_at <= now:
        row.used_at = now
        db.commit()
        raise HTTPException(400, "This verification OTP has expired. Request a new OTP.")
    if row.attempts >= OTP_MAX_ATTEMPTS:
        row.used_at = now
        db.commit()
        raise HTTPException(429, "Maximum OTP attempts exceeded. Request a new OTP.")

    expected_hash = hash_otp(clean_email, clean_purpose, clean_otp)
    if not hmac.compare_digest(row.otp_hash, expected_hash):
        row.attempts += 1
        if row.attempts >= OTP_MAX_ATTEMPTS:
            row.used_at = now
            db.commit()
            raise HTTPException(429, "Maximum OTP attempts exceeded. Request a new OTP.")
        remaining = OTP_MAX_ATTEMPTS - row.attempts
        db.commit()
        raise HTTPException(400, f"Invalid verification OTP. {remaining} attempt(s) remaining.")

    row.used_at = now
    db.commit()
    db.refresh(row)
    return row
