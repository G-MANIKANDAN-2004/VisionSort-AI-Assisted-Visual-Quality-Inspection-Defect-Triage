"""Cryptographic email OTP generation, hashing, Gmail API / SMTP delivery, and verification."""
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import smtplib
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

logger = logging.getLogger("visionsort.otp")

from dotenv import dotenv_values, set_key
from fastapi import HTTPException
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from sqlalchemy.orm import Session

from ..config import (
    ENV_PATH,
    GMAIL_CLIENT_ID,
    GMAIL_CLIENT_SECRET,
    GMAIL_REDIRECT_URI,
    GMAIL_REFRESH_TOKEN,
    GMAIL_SENDER,
    OTP_EXPIRY_MINUTES,
    OTP_MAX_ATTEMPTS,
    OTP_RESEND_COOLDOWN_SECONDS,
    ROOT_DIR,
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
GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.send"]
_BOOT_SMTP = (SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM, SMTP_USE_SSL)
_BOOT_GMAIL = (GMAIL_SENDER, GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REDIRECT_URI, GMAIL_REFRESH_TOKEN)
_PENDING_OAUTH_STATES: dict[str, dict] = {}
_CACHED_GMAIL_STATE: dict = {"key": None, "creds": None}


def _read_local_oauth_client_json() -> tuple[str, str]:
    json_path = ROOT_DIR / "credentials" / "gmail-oauth-client.json"
    if not json_path.is_file():
        return "", ""
    try:
        raw = json.loads(json_path.read_text(encoding="utf-8"))
        section = raw.get("web") or raw.get("installed") or {}
        return str(section.get("client_id") or "").strip(), str(section.get("client_secret") or "").strip()
    except (OSError, ValueError, TypeError):
        return "", ""


def _clean_env_val(raw: str | None) -> str:
    return str(raw or "").strip().strip('"').strip("'")


def get_gmail_settings() -> dict:
    """Resolve Gmail API OAuth settings dynamically from env and .env (preserving test monkeypatches)."""
    if (GMAIL_SENDER, GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REDIRECT_URI, GMAIL_REFRESH_TOKEN) != _BOOT_GMAIL:
        sender = _clean_env_val(GMAIL_SENDER)
        client_id = _clean_env_val(GMAIL_CLIENT_ID)
        client_secret = _clean_env_val(GMAIL_CLIENT_SECRET)
        redirect_uri = _clean_env_val(GMAIL_REDIRECT_URI) or "http://localhost:8001/oauth/google/callback"
        refresh_token = _clean_env_val(GMAIL_REFRESH_TOKEN)
    else:
        file_vals = dotenv_values(ENV_PATH) if ENV_PATH.is_file() else {}
        sender = _clean_env_val(
            os.getenv("GMAIL_SENDER")
            or os.getenv("GMAIL_SENDER_EMAIL")
            or os.getenv("GMAIL_FROM")
            or file_vals.get("GMAIL_SENDER")
            or file_vals.get("GMAIL_SENDER_EMAIL")
            or file_vals.get("GMAIL_FROM")
            or GMAIL_SENDER
        )
        client_id = _clean_env_val(os.getenv("GMAIL_CLIENT_ID") or file_vals.get("GMAIL_CLIENT_ID") or GMAIL_CLIENT_ID)
        client_secret = _clean_env_val(os.getenv("GMAIL_CLIENT_SECRET") or file_vals.get("GMAIL_CLIENT_SECRET") or GMAIL_CLIENT_SECRET)
        if not client_id or not client_secret:
            json_id, json_secret = _read_local_oauth_client_json()
            client_id = client_id or json_id
            client_secret = client_secret or json_secret
        redirect_uri = _clean_env_val(
            os.getenv("GMAIL_REDIRECT_URI") or file_vals.get("GMAIL_REDIRECT_URI") or GMAIL_REDIRECT_URI
        ) or "http://localhost:8001/oauth/google/callback"
        refresh_token = _clean_env_val(os.getenv("GMAIL_REFRESH_TOKEN") or file_vals.get("GMAIL_REFRESH_TOKEN") or GMAIL_REFRESH_TOKEN)
    return {
        "sender": sender,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "refresh_token": refresh_token,
    }


def missing_gmail_vars() -> list[str]:
    cfg = get_gmail_settings()
    mapping = [
        ("GMAIL_SENDER", cfg["sender"]),
        ("GMAIL_CLIENT_ID", cfg["client_id"]),
        ("GMAIL_CLIENT_SECRET", cfg["client_secret"]),
        ("GMAIL_REFRESH_TOKEN", cfg["refresh_token"]),
    ]
    return [name for name, val in mapping if not val]


def gmail_configured() -> bool:
    return not missing_gmail_vars()


def gmail_unconfigured_message() -> str:
    missing = missing_gmail_vars()
    missing_part = f" Missing: {', '.join(missing)}." if missing else ""
    return (
        "Email service is not configured."
        f"{missing_part} Set GMAIL_SENDER, GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, and GMAIL_REFRESH_TOKEN in Render Environment or .env."
    )


def get_gmail_credentials() -> Credentials:
    """Build OAuth credentials from the stored refresh token and ensure a valid access token."""
    cfg = get_gmail_settings()
    if missing_gmail_vars():
        raise HTTPException(503, gmail_unconfigured_message())

    cache_key = (cfg["client_id"], cfg["client_secret"], cfg["refresh_token"])
    creds = _CACHED_GMAIL_STATE["creds"] if _CACHED_GMAIL_STATE["key"] == cache_key else None
    if creds is None:
        creds = Credentials(
            token=None,
            refresh_token=cfg["refresh_token"],
            token_uri="https://oauth2.googleapis.com/token",
            client_id=cfg["client_id"],
            client_secret=cfg["client_secret"],
        )
        _CACHED_GMAIL_STATE["key"] = cache_key
        _CACHED_GMAIL_STATE["creds"] = creds
    if not creds.valid:
        creds.refresh(GoogleAuthRequest())
    return creds


def get_gmail_service():
    """Create an authenticated Gmail API v1 client over HTTPS."""
    return build("gmail", "v1", credentials=get_gmail_credentials(), cache_discovery=False)


def _gmail_client_config(cfg: dict) -> dict:
    return {
        "web": {
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }


def create_gmail_authorization_url(redirect_uri: str | None = None) -> str:
    """Generate a Google OAuth consent URL requesting offline access for gmail.send."""
    cfg = get_gmail_settings()
    if not cfg["client_id"] or not cfg["client_secret"]:
        raise HTTPException(
            503,
            "Add GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET to .env before authorizing Gmail API.",
        )
    callback = (redirect_uri or cfg["redirect_uri"]).strip()
    now = time.time()
    for stale_key in [k for k, v in _PENDING_OAUTH_STATES.items() if now - v["created_at"] > 600]:
        _PENDING_OAUTH_STATES.pop(stale_key, None)

    state = secrets.token_urlsafe(24)
    flow = Flow.from_client_config(_gmail_client_config(cfg), scopes=GMAIL_SCOPES, redirect_uri=callback)
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state,
    )
    _PENDING_OAUTH_STATES[state] = {
        "created_at": now,
        "redirect_uri": callback,
        "code_verifier": getattr(flow, "code_verifier", None),
    }
    return auth_url


def exchange_gmail_authorization_code(code: str, state: str, redirect_uri: str | None = None) -> dict:
    """Exchange the OAuth callback code for a refresh token and save it into local .env."""
    pending = _PENDING_OAUTH_STATES.pop(state or "", None)
    if not pending or (time.time() - pending["created_at"] > 600):
        raise HTTPException(400, "Invalid or expired OAuth state. Start authorization again at /oauth/google/authorize.")

    cfg = get_gmail_settings()
    if not cfg["client_id"] or not cfg["client_secret"]:
        raise HTTPException(503, "GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET must be set.")

    callback = (redirect_uri or pending["redirect_uri"] or cfg["redirect_uri"]).strip()
    flow = Flow.from_client_config(_gmail_client_config(cfg), scopes=GMAIL_SCOPES, redirect_uri=callback)
    if pending.get("code_verifier"):
        flow.code_verifier = pending["code_verifier"]
    flow.fetch_token(code=code)

    refresh_token = (flow.credentials.refresh_token or "").strip()
    if not refresh_token:
        raise HTTPException(
            400,
            "Google did not return a refresh token. Revoke existing app access in Google Account permissions and authorize again with prompt=consent.",
        )

    saved_to_env = False
    if ENV_PATH.parent.is_dir():
        if not ENV_PATH.exists():
            ENV_PATH.touch()
        set_key(str(ENV_PATH), "GMAIL_CLIENT_ID", cfg["client_id"])
        set_key(str(ENV_PATH), "GMAIL_CLIENT_SECRET", cfg["client_secret"])
        set_key(str(ENV_PATH), "GMAIL_REFRESH_TOKEN", refresh_token)
        saved_to_env = True

    return {
        "authorized": True,
        "sender": cfg["sender"] or None,
        "saved_to_env": saved_to_env,
    }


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


def email_delivery_configured() -> bool:
    return gmail_configured() or smtp_configured()


def active_delivery_method() -> str | None:
    if gmail_configured():
        return "gmail_api"
    if smtp_configured():
        return "smtp"
    return None


def active_sender_email() -> str | None:
    if gmail_configured():
        return get_gmail_settings()["sender"] or None
    if smtp_configured():
        return get_smtp_settings()["sender"] or None
    return None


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


def send_via_gmail_api(email: str, recipient_name: str, purpose: str, otp: str) -> str:
    cfg = get_gmail_settings()
    subject, body = _email_subject_and_body(recipient_name, purpose, otp)
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = cfg["sender"]
    message["To"] = email
    message.set_content(body)

    raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    service = get_gmail_service()
    service.users().messages().send(userId="me", body={"raw": raw_message}).execute()
    return "gmail_api"


def send_otp_email(email: str, recipient_name: str, purpose: str, otp: str) -> str:
    if gmail_configured():
        return send_via_gmail_api(email, recipient_name, purpose, otp)

    cfg = get_smtp_settings()
    if not all((cfg["host"], cfg["username"], cfg["password"], cfg["sender"])):
        raise HTTPException(503, gmail_unconfigured_message())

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
    except RefreshError as exc:
        _CACHED_GMAIL_STATE["key"] = None
        _CACHED_GMAIL_STATE["creds"] = None
        err_text = str(exc)
        logger.warning("Gmail OAuth refresh failed for %s: %s", clean_email, err_text)
        db.delete(row)
        db.commit()
        if "invalid_client" in err_text or "unauthorized_client" in err_text:
            raise HTTPException(503, "Gmail OAuth client error (invalid_client). Check GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET in Render Environment.")
        if "invalid_grant" in err_text:
            raise HTTPException(503, "Gmail refresh token rejected (invalid_grant: expired, revoked, or belongs to a different OAuth client). Re-authorize Gmail OAuth locally and update GMAIL_REFRESH_TOKEN in Render.")
        raise HTTPException(503, "Gmail API authorization expired or invalid. Re-authorize Gmail OAuth and update GMAIL_REFRESH_TOKEN.")
    except HttpError as exc:
        logger.warning("Gmail API request failed for %s: %s", clean_email, exc)
        db.delete(row)
        db.commit()
        raise HTTPException(503, "Gmail API could not deliver the verification email. Check Gmail API settings and try again.")
    except smtplib.SMTPAuthenticationError as exc:
        logger.warning("SMTP auth failed for %s: %s", clean_email, exc)
        db.delete(row)
        db.commit()
        raise HTTPException(503, "SMTP login failed. Verify SMTP_USERNAME and your App Password in .env.")
    except Exception as exc:
        logger.warning("Email OTP send failed for %s: %s", clean_email, exc)
        db.delete(row)
        db.commit()
        raise HTTPException(503, "Unable to send verification email. Please check backend email configuration and try again.")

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
