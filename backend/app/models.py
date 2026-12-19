from datetime import datetime, timezone
from sqlalchemy import String, Integer, Float, ForeignKey, DateTime, Boolean, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


def utcnow_naive() -> datetime:
    """Return current UTC timestamp without tzinfo for naive SQLAlchemy DateTime columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(20), default="inspector")  # admin | supervisor | inspector
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    avatar_path: Mapped[str] = mapped_column(String(400), default="")

    @property
    def avatar_url(self) -> str:
        return f"/files/{self.avatar_path}" if getattr(self, "avatar_path", "") else ""


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class EmailOTP(Base):
    """Single-use hashed 6-digit email OTP for registration, sign-in, and password updates."""
    __tablename__ = "email_otps"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), index=True)
    purpose: Mapped[str] = mapped_column(String(30), index=True)  # REGISTER | LOGIN | PASSWORD_RESET | PASSWORD_CHANGE
    otp_hash: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    product_code: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(60))
    defect_labels: Mapped[str] = mapped_column(Text, default="")  # comma separated
    conf_threshold: Mapped[float] = mapped_column(Float, default=0.6)
    fail_count: Mapped[int] = mapped_column(Integer, default=2)
    critical_labels: Mapped[str] = mapped_column(Text, default="")  # any of these => FAIL
    subcategory: Mapped[str] = mapped_column(String(80), default="")
    product_type: Mapped[str] = mapped_column(String(80), default="")
    manufacturer: Mapped[str] = mapped_column(String(120), default="")
    model_number: Mapped[str] = mapped_column(String(120), default="")
    material: Mapped[str] = mapped_column(String(80), default="")
    parent_product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    parent = relationship("Product", remote_side="Product.id", back_populates="components")
    components = relationship("Product", back_populates="parent")
    reference_images = relationship("ReferenceImage", cascade="all, delete-orphan", order_by="ReferenceImage.id")


class ReferenceImage(Base):
    __tablename__ = "reference_images"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    view_name: Mapped[str] = mapped_column(String(60), default="front")
    image_scope: Mapped[str] = mapped_column(String(20), default="external")
    component_name: Mapped[str] = mapped_column(String(120), default="")
    visual_hash: Mapped[str] = mapped_column(String(16), default="")
    image_path: Mapped[str] = mapped_column(String(400))
    verified: Mapped[bool] = mapped_column(Boolean, default=True)
    auto_generated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)


class Inspection(Base):
    __tablename__ = "inspections"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    image_path: Mapped[str] = mapped_column(String(300))
    annotated_path: Mapped[str] = mapped_column(String(300), default="")
    verdict: Mapped[str] = mapped_column(String(20))  # PASS | NEEDS_REVIEW | FAIL
    model_version: Mapped[str] = mapped_column(String(60), default="")
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    user = relationship("User")
    product = relationship("Product")
    predictions = relationship("Prediction", cascade="all, delete-orphan")
    reviews = relationship("Review", cascade="all, delete-orphan")
    images = relationship("InspectionImage", cascade="all, delete-orphan", order_by="InspectionImage.id")
    run = relationship("InspectionRun", cascade="all, delete-orphan", uselist=False)


class InspectionImage(Base):
    """One independently inspected view belonging to an inspection."""
    __tablename__ = "inspection_images"
    id: Mapped[int] = mapped_column(primary_key=True)
    inspection_id: Mapped[int] = mapped_column(ForeignKey("inspections.id"), index=True)
    view_name: Mapped[str] = mapped_column(String(60), default="front")
    image_path: Mapped[str] = mapped_column(String(400))
    annotated_path: Mapped[str] = mapped_column(String(400), default="")
    verdict: Mapped[str] = mapped_column(String(20), default="NEEDS_REVIEW")
    model_version: Mapped[str] = mapped_column(String(100), default="")
    simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    predictions_json: Mapped[str] = mapped_column(Text, default="[]")
    detection_error: Mapped[str] = mapped_column(Text, default="")


class InspectionRun(Base):
    __tablename__ = "inspection_runs"
    inspection_id: Mapped[int] = mapped_column(ForeignKey("inspections.id"), primary_key=True)
    detected_category: Mapped[str] = mapped_column(String(80), default="UNKNOWN")
    category_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    product_name: Mapped[str] = mapped_column(String(120), default="")
    product_type: Mapped[str] = mapped_column(String(80), default="")
    material: Mapped[str] = mapped_column(String(120), default="")
    characteristics: Mapped[str] = mapped_column(Text, default="")
    condition: Mapped[str] = mapped_column(String(20), default="UNCERTAIN")  # GOOD | DEFECTIVE | UNCERTAIN
    source_mode: Mapped[str] = mapped_column(String(20), default="manual")
    station_id: Mapped[str] = mapped_column(String(80), default="")
    classifications_json: Mapped[str] = mapped_column(Text, default="[]")
    matching_json: Mapped[str] = mapped_column(Text, default="{}")


class Prediction(Base):
    __tablename__ = "predictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    inspection_id: Mapped[int] = mapped_column(ForeignKey("inspections.id"))
    label: Mapped[str] = mapped_column(String(60))
    confidence: Mapped[float] = mapped_column(Float)
    x: Mapped[float] = mapped_column(Float)  # normalised 0..1
    y: Mapped[float] = mapped_column(Float)
    w: Mapped[float] = mapped_column(Float)
    h: Mapped[float] = mapped_column(Float)


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    inspection_id: Mapped[int] = mapped_column(ForeignKey("inspections.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(20))  # CONFIRMED | OVERRIDDEN
    final_verdict: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)


class UploadedImage(Base):
    """Persistent backend record for every uploaded image before and after AI analysis."""
    __tablename__ = "uploaded_images"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    inspection_id: Mapped[int | None] = mapped_column(ForeignKey("inspections.id", ondelete="SET NULL"), nullable=True, index=True)
    view_name: Mapped[str] = mapped_column(String(60), default="front")
    original_filename: Mapped[str] = mapped_column(String(255))
    stored_filename: Mapped[str] = mapped_column(String(255))
    image_path: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(String(100), default="image/jpeg")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    main_object: Mapped[str] = mapped_column(String(255), default="")
    product_category: Mapped[str] = mapped_column(String(255), default="")
    product_name: Mapped[str] = mapped_column(String(255), default="")
    material: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    analysis_status: Mapped[str] = mapped_column(String(30), default="PENDING")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)


class QRLoginSession(Base):
    """Short-lived QR sign-in session approved from an authenticated mobile/secondary session."""
    __tablename__ = "qr_login_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    secret_hash: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)  # PENDING | APPROVED | CONSUMED | EXPIRED
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
