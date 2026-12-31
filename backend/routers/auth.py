"""Authentication endpoints: register, login, me, profile, password, and reset flow."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from auth import (
    auth_rate_limiter,
    create_access_token,
    get_client_ip,
    get_current_user,
    hash_password,
    hash_reset_token,
    verify_password,
)
from config import settings
from database import get_db
from models import PasswordResetToken, SKU, User
from schemas import (
    AuthResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    GuardrailUpdateRequest,
    LoginRequest,
    ProfileUpdateRequest,
    QrisUpdateRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SimpleMessageResponse,
    UserResponse,
)
from seed import DEMO_EMAIL

router = APIRouter(prefix="/api/auth", tags=["Auth"])

RESET_TOKEN_EXPIRE_MINUTES = 15


def _build_user_response(db: Session, user: User) -> UserResponse:
    sku_count = (
        db.query(func.count(SKU.id))
        .filter(SKU.user_id == user.id)
        .scalar()
        or 0
    )
    return UserResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        store_name=user.store_name,
        business_type=getattr(user, "business_type", None) or "Kopi & Minuman",
        min_margin_pct=float(user.min_margin_pct),
        deadstock_days=int(user.deadstock_days),
        qris_image_url=getattr(user, "qris_image_url", None),
        sku_count=int(sku_count),
    )


def _ensure_aware_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    """Register a new store owner account and issue a JWT token."""
    ip = get_client_ip(request)
    auth_rate_limiter.check(f"register:{ip}", max_requests=8, window_seconds=60)

    normalized_email = payload.email.strip().lower()
    existing = db.query(User).filter(User.email == normalized_email).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email sudah terdaftar. Silakan masuk.",
        )

    store_name = payload.store_name.strip()
    owner_name = (payload.name or f"Owner {store_name}").strip()

    user = User(
        name=owner_name,
        email=normalized_email,
        password_hash=hash_password(payload.password),
        store_name=store_name,
        business_type=(payload.business_type or "Kopi & Minuman").strip(),
        min_margin_pct=payload.min_margin_pct,
        deadstock_days=payload.deadstock_days,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user)
    return AuthResponse(
        access_token=token,
        user=_build_user_response(db, user),
    )


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    """Authenticate an existing user with email and password and issue a JWT token."""
    ip = get_client_ip(request)
    normalized_email = payload.email.strip().lower()
    auth_rate_limiter.check(f"login-ip:{ip}", max_requests=20, window_seconds=60)
    auth_rate_limiter.check(
        f"login:{ip}:{normalized_email}", max_requests=10, window_seconds=60
    )
    # Independent of the IP, which a caller can fake through X-Forwarded-For.
    account_key = f"login-account:{normalized_email}"
    auth_rate_limiter.check(account_key, max_requests=20, window_seconds=300)

    user = db.query(User).filter(User.email == normalized_email).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email atau password salah.",
        )
    auth_rate_limiter.forget(account_key)

    token = create_access_token(user)
    return AuthResponse(
        access_token=token,
        user=_build_user_response(db, user),
    )


@router.get("/me", response_model=UserResponse)
def read_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Return the authenticated store owner profile and SKU count."""
    return _build_user_response(db, current_user)


@router.patch("/guardrails", response_model=UserResponse)
def update_guardrails(
    payload: GuardrailUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Update store name, business type, min_margin_pct, and deadstock_days guardrails."""
    if payload.store_name is not None:
        current_user.store_name = payload.store_name.strip()
    if payload.business_type is not None:
        current_user.business_type = payload.business_type.strip()
    current_user.min_margin_pct = float(payload.min_margin_pct)
    current_user.deadstock_days = int(payload.deadstock_days)
    db.commit()
    db.refresh(current_user)
    return _build_user_response(db, current_user)


@router.patch("/qris", response_model=UserResponse)
def update_qris_image(
    payload: QrisUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Save or clear the merchant static QRIS image (data URL or HTTPS URL)."""
    if current_user.email.strip().lower() == DEMO_EMAIL:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="QRIS akun demo tidak dapat diubah. Daftar akun sendiri untuk memasang QRIS toko.",
        )
    raw = (payload.qris_image_url or "").strip()
    if raw and not (
        raw.startswith("data:image/png;base64,")
        or raw.startswith("data:image/jpeg;base64,")
        or raw.startswith("data:image/jpg;base64,")
        or raw.startswith("data:image/webp;base64,")
        or raw.startswith("https://")
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Format QRIS harus PNG/JPG/WEBP atau URL https:// yang valid.",
        )
    current_user.qris_image_url = raw or None
    db.commit()
    db.refresh(current_user)
    return _build_user_response(db, current_user)


@router.patch("/profile", response_model=AuthResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthResponse:
    """Update owner profile, email, store info, and guardrails; reissue JWT."""
    if payload.email is not None:
        new_email = payload.email.strip().lower()
        if new_email != current_user.email:
            if current_user.email.strip().lower() == DEMO_EMAIL:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Email akun demo tidak dapat diubah.",
                )
            conflict = (
                db.query(User)
                .filter(User.email == new_email, User.id != current_user.id)
                .first()
            )
            if conflict is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Email tersebut sudah dipakai akun lain.",
                )
            current_user.email = new_email

    if payload.name is not None:
        current_user.name = payload.name.strip()
    if payload.store_name is not None:
        current_user.store_name = payload.store_name.strip()
    if payload.business_type is not None:
        current_user.business_type = payload.business_type.strip()
    if payload.min_margin_pct is not None:
        current_user.min_margin_pct = float(payload.min_margin_pct)
    if payload.deadstock_days is not None:
        current_user.deadstock_days = int(payload.deadstock_days)

    db.commit()
    db.refresh(current_user)
    token = create_access_token(current_user)
    return AuthResponse(
        access_token=token,
        user=_build_user_response(db, current_user),
    )


@router.post("/change-password", response_model=SimpleMessageResponse)
def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SimpleMessageResponse:
    """Change password for the currently signed-in account."""
    if current_user.email.strip().lower() == DEMO_EMAIL:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password akun demo tidak dapat diubah.",
        )

    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password saat ini tidak sesuai.",
        )

    if verify_password(payload.new_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password baru harus berbeda dari password lama.",
        )

    current_user.password_hash = hash_password(payload.new_password)
    db.commit()
    return SimpleMessageResponse(message="Password berhasil diperbarui.")


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> ForgotPasswordResponse:
    """Create a one-time password reset code (hashed at rest)."""
    ip = get_client_ip(request)
    auth_rate_limiter.check(f"forgot:{ip}", max_requests=5, window_seconds=60)

    normalized_email = payload.email.strip().lower()
    if normalized_email == DEMO_EMAIL:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akun demo tidak mendukung reset password. Gunakan demo123.",
        )

    if not settings.allow_dev_reset_token:
        # No email delivery exists yet, so a code could only reach the person asking,
        # who may not own the account. Same answer for every email.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reset password lewat email belum tersedia. Hubungi pengelola babari.",
        )

    user = db.query(User).filter(User.email == normalized_email).first()
    generic_msg = (
        "Jika email terdaftar, kode reset password telah dibuat dan berlaku 15 menit."
    )

    if user is None:
        return ForgotPasswordResponse(
            message=generic_msg,
            expires_in_minutes=RESET_TOKEN_EXPIRE_MINUTES,
            dev_reset_code=None,
        )

    # Invalidate any previously issued unused codes for this user
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.used.is_(False),
    ).update({"used": True})

    raw_code = secrets.token_hex(4).upper()  # 8-char readable hex code
    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=RESET_TOKEN_EXPIRE_MINUTES
    )
    record = PasswordResetToken(
        user_id=user.id,
        token_hash=hash_reset_token(raw_code),
        expires_at=expires_at,
        used=False,
    )
    db.add(record)
    db.commit()

    return ForgotPasswordResponse(
        message=(
            "Kode reset password siap digunakan (mode lokal). "
            "Masukkan kode di bawah bersama password baru."
        ),
        expires_in_minutes=RESET_TOKEN_EXPIRE_MINUTES,
        dev_reset_code=raw_code,
    )


@router.post("/reset-password", response_model=SimpleMessageResponse)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> SimpleMessageResponse:
    """Verify one-time reset code and update user password."""
    ip = get_client_ip(request)
    auth_rate_limiter.check(f"reset:{ip}", max_requests=8, window_seconds=60)

    normalized_email = payload.email.strip().lower()
    if normalized_email == DEMO_EMAIL:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password akun demo tidak dapat direset.",
        )

    user = db.query(User).filter(User.email == normalized_email).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kode reset tidak valid atau sudah kadaluarsa.",
        )

    token_hash = hash_reset_token(payload.reset_code)
    token_row = (
        db.query(PasswordResetToken)
        .filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.token_hash == token_hash,
            PasswordResetToken.used.is_(False),
        )
        .order_by(PasswordResetToken.id.desc())
        .first()
    )
    if token_row is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kode reset tidak valid atau sudah digunakan.",
        )

    if _ensure_aware_utc(token_row.expires_at) < datetime.now(timezone.utc):
        token_row.used = True
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kode reset sudah kadaluarsa. Minta kode baru.",
        )

    user.password_hash = hash_password(payload.new_password)
    token_row.used = True
    db.commit()

    return SimpleMessageResponse(
        message="Password berhasil direset. Silakan masuk dengan password baru."
    )
