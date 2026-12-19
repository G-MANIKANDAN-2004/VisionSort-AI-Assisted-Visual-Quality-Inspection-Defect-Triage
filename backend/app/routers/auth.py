import hashlib
import hmac
import json
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func
from sqlalchemy.orm import Session
from ..auth import hash_password, verify_password, create_token, current_user
from ..config import ALLOWED_TYPES, FRONTEND_BASE_URL, GOOGLE_CLIENT_ID, OTP_EXPIRY_MINUTES, STORAGE_DIR
from ..database import get_db
from ..models import EmailOTP, PasswordResetToken, QRLoginSession, User
from ..services import preprocess
from ..services.qr_code import render_qr_svg
from ..schemas import (
    ChangePasswordVerifyIn,
    ForgotPasswordIn,
    GoogleCredentialIn,
    LoginOtpVerifyIn,
    OtpResendIn,
    ProfileUpdateIn,
    QrApproveIn,
    RegisterIn,
    RegisterOtpVerifyIn,
    ResetPasswordIn,
    TokenOut,
    UserOut,
)
from ..services.email_otp import (
    active_delivery_method,
    active_sender_email,
    create_gmail_authorization_url,
    email_delivery_configured,
    exchange_gmail_authorization_code,
    gmail_configured,
    gmail_unconfigured_message,
    issue_otp,
    missing_gmail_vars,
    verify_otp_code,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
oauth_router = APIRouter(tags=["gmail-oauth"])
_BOOT_GOOGLE_CLIENT_ID = GOOGLE_CLIENT_ID
QR_EXPIRY_SECONDS = 180


def _effective_google_client_id() -> str:
    if GOOGLE_CLIENT_ID != _BOOT_GOOGLE_CLIENT_ID:
        return (GOOGLE_CLIENT_ID or "").strip().strip('"').strip("'")
    return (os.getenv("GOOGLE_CLIENT_ID") or GOOGLE_CLIENT_ID or "").strip().strip('"').strip("'")


def _user_by_email(db: Session, email: str) -> User | None:
    clean = (email or "").strip().lower()
    if not clean:
        return None
    return db.query(User).filter(func.lower(User.email) == clean).first()


def _qr_secret_hash(session_id: str, qr_code: str) -> str:
    return hashlib.sha256(f"{session_id}:{qr_code}".encode("utf-8")).hexdigest()


def _frontend_login_url(request: Request, session_id: str, qr_code: str) -> str:
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if not origin:
        referer = (request.headers.get("referer") or "").strip()
        if referer:
            parsed = urlparse(referer)
            if parsed.scheme in {"http", "https"} and parsed.netloc:
                origin = f"{parsed.scheme}://{parsed.netloc}"
    if not origin:
        origin = FRONTEND_BASE_URL.split(",")[0].strip().rstrip("/") or str(request.base_url).rstrip("/")
    return f"{origin}/login/?qr_session={session_id}&qr_code={qr_code}"


def _otp_response(purpose: str, email: str, message: str) -> dict:
    return {
        "otp_required": True,
        "purpose": purpose,
        "email": email,
        "expires_in_seconds": OTP_EXPIRY_MINUTES * 60,
        "delivery": active_delivery_method() or "gmail_api",
        "message": message,
    }


@router.post("/register", status_code=202)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if _user_by_email(db, body.email):
        raise HTTPException(409, "Email already registered")
    clean_name = body.name.strip()
    issue_otp(
        db,
        body.email,
        "REGISTER",
        recipient_name=clean_name,
        payload={"name": clean_name, "password_hash": hash_password(body.password)},
        enforce_cooldown=False,
    )
    return _otp_response(
        "REGISTER",
        body.email,
        f"A 6-digit verification OTP has been sent to {body.email}. Enter it to finish creating your account.",
    )


@router.post("/register/verify-otp", status_code=201)
def verify_register_otp(body: RegisterOtpVerifyIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if _user_by_email(db, email):
        raise HTTPException(409, "Email already registered")
    row = verify_otp_code(db, email, "REGISTER", body.otp)
    try:
        payload = json.loads(row.payload_json or "{}")
    except (TypeError, json.JSONDecodeError):
        payload = {}
    name = str(payload.get("name") or "").strip()
    password_hash = str(payload.get("password_hash") or "")
    if not name or not password_hash:
        raise HTTPException(400, "Registration data missing or expired. Please register again.")
    first = db.query(User).count() == 0  # first account becomes admin
    user = User(name=name, email=email, password_hash=password_hash, role="admin" if first else "inspector")
    db.add(user)
    db.commit()
    db.refresh(user)
    return {
        "access_token": create_token(user),
        "token_type": "bearer",
        "user": UserOut.model_validate(user).model_dump(),
    }


@router.post("/login")
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    email = form.username.strip().lower()
    user = _user_by_email(db, email)
    if not user or not user.active or not verify_password(form.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    issue_otp(
        db,
        user.email,
        "LOGIN",
        recipient_name=user.name,
        enforce_cooldown=False,
    )
    return _otp_response(
        "LOGIN",
        user.email,
        f"A 6-digit sign-in OTP has been sent to {user.email}. Enter it to complete sign-in.",
    )


@router.post("/login/verify-otp", response_model=TokenOut)
def verify_login_otp(body: LoginOtpVerifyIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = _user_by_email(db, email)
    if not user or not user.active:
        raise HTTPException(401, "Account not found or disabled")
    verify_otp_code(db, user.email, "LOGIN", body.otp)
    return TokenOut(access_token=create_token(user))


@router.post("/otp/resend")
def resend_otp(body: OtpResendIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    purpose = body.purpose.upper()
    if purpose == "REGISTER":
        if _user_by_email(db, email):
            raise HTTPException(409, "Email already registered")
        prev = (
            db.query(EmailOTP)
            .filter(EmailOTP.email == email, EmailOTP.purpose == "REGISTER")
            .order_by(EmailOTP.id.desc())
            .first()
        )
        if not prev:
            raise HTTPException(400, "Start registration first before requesting a new OTP.")
        try:
            payload = json.loads(prev.payload_json or "{}")
        except (TypeError, json.JSONDecodeError):
            payload = {}
        issue_otp(
            db, email, "REGISTER", recipient_name=payload.get("name", ""), payload=payload, enforce_cooldown=True
        )
        return _otp_response("REGISTER", email, f"A new registration OTP has been sent to {email}.")

    user = _user_by_email(db, email)
    if user and not user.active:
        user = None
    if purpose == "LOGIN":
        if not user:
            raise HTTPException(401, "Account not found or disabled")
        issue_otp(db, user.email, "LOGIN", recipient_name=user.name, enforce_cooldown=True)
        return _otp_response("LOGIN", user.email, f"A new sign-in OTP has been sent to {user.email}.")

    if purpose == "PASSWORD_RESET":
        if not email_delivery_configured():
            raise HTTPException(503, gmail_unconfigured_message())
        if user:
            issue_otp(db, user.email, "PASSWORD_RESET", recipient_name=user.name, enforce_cooldown=True)
        return _otp_response(
            "PASSWORD_RESET",
            email,
            "If an active account uses that email, a new 6-digit OTP has been sent.",
        )

    raise HTTPException(400, "Use the authenticated change-password OTP endpoint.")


@router.get("/otp/config")
def otp_config():
    configured = email_delivery_configured()
    return {
        "smtp_configured": configured,
        "gmail_configured": gmail_configured(),
        "delivery": active_delivery_method(),
        "sender_email": active_sender_email() if configured else None,
        "missing_gmail_vars": missing_gmail_vars(),
    }


def _require_localhost(request: Request):
    host = (request.client.host if request.client else "") or ""
    req_host = (request.url.hostname or "").lower()
    if host not in {"127.0.0.1", "::1", "localhost"} and req_host not in {"127.0.0.1", "localhost"}:
        raise HTTPException(403, "Gmail OAuth setup can only be run from localhost.")


@oauth_router.get("/oauth/google/authorize")
def authorize_gmail_oauth(request: Request):
    _require_localhost(request)
    callback = f"{str(request.base_url).rstrip('/')}/oauth/google/callback"
    return RedirectResponse(create_gmail_authorization_url(redirect_uri=callback))


@oauth_router.get("/oauth/google/callback", response_class=HTMLResponse)
def gmail_oauth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    _require_localhost(request)
    if error:
        return HTMLResponse(
            f"<h2>Google Authorization Cancelled</h2><p>Google returned: {error}</p>",
            status_code=400,
        )
    if not code or not state:
        raise HTTPException(400, "Missing code or state parameter from Google OAuth callback.")
    callback = f"{str(request.base_url).rstrip('/')}/oauth/google/callback"
    result = exchange_gmail_authorization_code(code=code, state=state, redirect_uri=callback)
    env_note = "Saved <code>GMAIL_REFRESH_TOKEN</code> to your local <code>.env</code> file." if result["saved_to_env"] else "Refresh token received."
    return HTMLResponse(
        "<!doctype html><html><body style='font-family:sans-serif;max-width:560px;margin:48px auto;line-height:1.6'>"
        "<h2>VisionSort Gmail API Authorized</h2>"
        f"<p>{env_note}</p>"
        "<p>Restart your local backend if needed, then test OTP registration and login locally.</p>"
        "<p><a href='/login/'>Return to VisionSort Login</a></p>"
        "</body></html>"
    )


@router.get("/google/config")
def google_config():
    client_id = _effective_google_client_id()
    return {"enabled": bool(client_id), "client_id": client_id or None}


@router.post("/google", response_model=TokenOut)
async def google_login(body: GoogleCredentialIn, db: Session = Depends(get_db)):
    client_id = _effective_google_client_id()
    if not client_id:
        raise HTTPException(503, "Google sign-in is not configured. Set GOOGLE_CLIENT_ID on the backend.")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": body.credential})
        response.raise_for_status()
        claims = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(401, "Google could not verify this sign-in. Please try again.")
    if claims.get("aud") != client_id or claims.get("iss") not in {"accounts.google.com", "https://accounts.google.com"}:
        raise HTTPException(401, "Google credential was issued for a different application.")
    if claims.get("email_verified") not in (True, "true") or not claims.get("email") or not claims.get("sub"):
        raise HTTPException(401, "A verified Google email is required.")
    email = claims["email"].strip().lower()
    user = _user_by_email(db, email)
    if user and not user.active:
        raise HTTPException(403, "This VisionSort account is disabled.")
    if not user:
        first = db.query(User).count() == 0
        user = User(name=claims.get("name") or email.split("@", 1)[0], email=email,
                    password_hash=hash_password(secrets.token_urlsafe(48)),
                    role="admin" if first else "inspector")
        db.add(user)
        db.commit()
        db.refresh(user)
    return TokenOut(access_token=create_token(user))


@router.post("/qr/start")
def qr_start(request: Request, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    session_id = uuid.uuid4().hex
    qr_code = secrets.token_urlsafe(24)
    row = QRLoginSession(
        id=session_id,
        secret_hash=_qr_secret_hash(session_id, qr_code),
        status="PENDING",
        expires_at=now + timedelta(seconds=QR_EXPIRY_SECONDS),
        created_at=now,
    )
    db.add(row)
    db.commit()
    approval_url = _frontend_login_url(request, session_id, qr_code)
    return {
        "session_id": session_id,
        "qr_code": qr_code,
        "approval_url": approval_url,
        "qr_svg": render_qr_svg(approval_url),
        "expires_in_seconds": QR_EXPIRY_SECONDS,
    }


@router.get("/qr/status/{session_id}")
def qr_status(session_id: str, secret: str, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    row = db.get(QRLoginSession, session_id)
    if not row or not hmac.compare_digest(row.secret_hash, _qr_secret_hash(session_id, secret)):
        raise HTTPException(404, "QR sign-in session not found.")
    if row.status == "CONSUMED":
        return {"status": "consumed"}
    if row.expires_at <= now:
        if row.status != "EXPIRED":
            row.status = "EXPIRED"
            db.commit()
        return {"status": "expired"}
    if row.status == "APPROVED" and row.user_id is not None:
        user = db.get(User, row.user_id)
        if not user or not user.active:
            raise HTTPException(403, "This VisionSort account is disabled.")
        row.status = "CONSUMED"
        row.consumed_at = now
        db.commit()
        return {"status": "approved", "access_token": create_token(user), "token_type": "bearer"}
    return {"status": "pending"}


@router.post("/qr/approve")
def qr_approve(body: QrApproveIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    row = db.get(QRLoginSession, body.session_id)
    if not row or not hmac.compare_digest(row.secret_hash, _qr_secret_hash(body.session_id, body.qr_code)):
        raise HTTPException(404, "QR sign-in session is invalid or not found.")
    if row.expires_at <= now or row.status == "EXPIRED":
        row.status = "EXPIRED"
        db.commit()
        raise HTTPException(410, "This QR code has expired. Generate a new QR code on the login page.")
    if row.status in {"APPROVED", "CONSUMED"}:
        raise HTTPException(409, "This QR sign-in request has already been used.")
    row.user_id = user.id
    row.status = "APPROVED"
    row.approved_at = now
    db.commit()
    return {"status": "approved", "message": "QR sign-in approved. Returning to your computer…"}


@router.post("/forgot-password", status_code=202)
def forgot_password(body: ForgotPasswordIn, db: Session = Depends(get_db)):
    if not email_delivery_configured():
        raise HTTPException(503, gmail_unconfigured_message())
    email = body.email.strip().lower()
    user = _user_by_email(db, email)
    if user and not user.active:
        user = None
    if user:
        issue_otp(
            db,
            user.email,
            "PASSWORD_RESET",
            recipient_name=user.name,
            enforce_cooldown=False,
        )
    return _otp_response(
        "PASSWORD_RESET",
        email,
        "If an active account uses that email, a 6-digit verification OTP has been sent.",
    )


@router.post("/reset-password")
def reset_password(body: ResetPasswordIn, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if body.otp:
        if not body.email:
            raise HTTPException(422, "Email is required with OTP verification.")
        email = body.email.strip().lower()
        user = _user_by_email(db, email)
        if not user or not user.active:
            raise HTTPException(400, "Invalid email or verification OTP.")
        verify_otp_code(db, email, "PASSWORD_RESET", body.otp)
    elif body.token:
        token_hash = hashlib.sha256(body.token.encode()).hexdigest()
        row = db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == token_hash).first()
        if not row or row.used_at is not None or row.expires_at <= now:
            raise HTTPException(400, "This reset link is invalid or has expired. Request a new one.")
        user = db.get(User, row.user_id)
        if not user or not user.active:
            raise HTTPException(400, "This reset link is invalid or has expired. Request a new one.")
    else:
        raise HTTPException(422, "Provide the 6-digit verification OTP.")

    user.password_hash = hash_password(body.new_password)
    for active in db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.used_at.is_(None),
    ).all():
        active.used_at = now
    db.commit()
    return {"message": "Password updated. Sign in with your new password."}


@router.post("/change-password/request-otp", status_code=202)
def request_change_password_otp(db: Session = Depends(get_db), user: User = Depends(current_user)):
    issue_otp(
        db,
        user.email,
        "PASSWORD_CHANGE",
        recipient_name=user.name,
        enforce_cooldown=True,
    )
    return _otp_response(
        "PASSWORD_CHANGE",
        user.email,
        f"A 6-digit verification OTP has been sent to {user.email}.",
    )


@router.post("/change-password/verify-otp")
def verify_change_password_otp(
    body: ChangePasswordVerifyIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    verify_otp_code(db, user.email, "PASSWORD_CHANGE", body.otp)
    user.password_hash = hash_password(body.new_password)
    db.commit()
    return {"message": "Password updated successfully."}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.patch("/profile", response_model=UserOut)
def update_profile(body: ProfileUpdateIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    user.name = body.name.strip()
    if not user.name:
        raise HTTPException(422, "Name cannot be empty")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _remove_avatar_file(rel_path: str):
    if not rel_path:
        return
    base = STORAGE_DIR.resolve()
    target = (STORAGE_DIR / rel_path).resolve()
    if base in target.parents and target.is_file():
        target.unlink(missing_ok=True)


@router.post("/profile/photo", response_model=UserOut)
async def upload_profile_photo(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(415, "Only JPEG, PNG or WebP images are accepted")
    data = await file.read()
    if not data:
        raise HTTPException(422, "Uploaded file is empty")
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "Profile photo must be 5 MB or smaller")
    try:
        image = await run_in_threadpool(preprocess.load_image, data)
    except preprocess.ImageError as exc:
        raise HTTPException(422, str(exc))

    image = image.convert("RGB")
    image.thumbnail((512, 512))
    rel_path = Path("avatars") / f"user-{user.id}-{uuid.uuid4().hex[:10]}.jpg"
    abs_path = STORAGE_DIR / rel_path
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(abs_path, format="JPEG", quality=90)

    old_path = getattr(user, "avatar_path", "") or ""
    user.avatar_path = rel_path.as_posix()
    db.add(user)
    db.commit()
    db.refresh(user)
    if old_path and old_path != user.avatar_path:
        _remove_avatar_file(old_path)
    return user


@router.delete("/profile/photo", response_model=UserOut)
def delete_profile_photo(db: Session = Depends(get_db), user: User = Depends(current_user)):
    old_path = getattr(user, "avatar_path", "") or ""
    user.avatar_path = ""
    db.add(user)
    db.commit()
    db.refresh(user)
    _remove_avatar_file(old_path)
    return user
