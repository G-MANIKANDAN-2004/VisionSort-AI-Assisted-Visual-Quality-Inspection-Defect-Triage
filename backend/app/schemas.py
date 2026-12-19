from datetime import datetime
from pydantic import BaseModel, Field, field_validator
import re


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address")
        return value

    @field_validator("password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        if not (re.search(r"[A-Z]", value) and re.search(r"[a-z]", value) and re.search(r"\d", value)):
            raise ValueError("Password must include uppercase, lowercase, and numeric characters")
        return value


class ForgotPasswordIn(BaseModel):
    email: str


class ResetPasswordIn(BaseModel):
    email: str | None = None
    otp: str | None = Field(default=None, min_length=6, max_length=6)
    token: str | None = Field(default=None, min_length=20, max_length=200)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        if not (re.search(r"[A-Z]", value) and re.search(r"[a-z]", value) and re.search(r"\d", value)):
            raise ValueError("Password must include uppercase, lowercase, and numeric characters")
        return value


class RegisterOtpVerifyIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    otp: str = Field(pattern=r"^\d{6}$")


class LoginOtpVerifyIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    otp: str = Field(pattern=r"^\d{6}$")


class OtpResendIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    purpose: str = Field(pattern="^(REGISTER|LOGIN|PASSWORD_RESET|PASSWORD_CHANGE)$")


class ChangePasswordVerifyIn(BaseModel):
    otp: str = Field(pattern=r"^\d{6}$")
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def strong_change_password(cls, value: str) -> str:
        if not (re.search(r"[A-Z]", value) and re.search(r"[a-z]", value) and re.search(r"\d", value)):
            raise ValueError("Password must include uppercase, lowercase, and numeric characters")
        return value


class GoogleCredentialIn(BaseModel):
    credential: str = Field(min_length=20)


class QrApproveIn(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)
    qr_code: str = Field(min_length=8, max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    role: str
    active: bool
    avatar_url: str = ""
    model_config = {"from_attributes": True}


class ProfileUpdateIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class RoleIn(BaseModel):
    role: str = Field(pattern="^(admin|supervisor|inspector)$")


class ProductIn(BaseModel):
    name: str
    category: str
    product_code: str | None = None
    subcategory: str = ""
    product_type: str = ""
    manufacturer: str = ""
    model_number: str = ""
    material: str = ""
    parent_product_id: int | None = None
    defect_labels: str = ""
    conf_threshold: float = Field(default=0.6, ge=0.05, le=0.99)
    fail_count: int = Field(default=2, ge=1, le=20)
    critical_labels: str = ""


class ProductOut(ProductIn):
    id: int
    model_config = {"from_attributes": True}


class PredictionOut(BaseModel):
    label: str
    confidence: float
    x: float
    y: float
    w: float
    h: float
    model_config = {"from_attributes": True}


class ReviewIn(BaseModel):
    decision: str = Field(pattern="^(CONFIRMED|OVERRIDDEN)$")
    final_verdict: str = Field(pattern="^(PASS|NEEDS_REVIEW|FAIL)$")
    reason: str = ""


class ReviewOut(ReviewIn):
    id: int
    user_id: int
    created_at: datetime
    model_config = {"from_attributes": True}


class InspectionImageOut(BaseModel):
    view_name: str
    verdict: str
    model_version: str
    simulated: bool
    image_url: str
    annotated_url: str
    predictions: list[PredictionOut]
    detection_status: str = "completed"
    detection_error: str = ""


class InspectionOut(BaseModel):
    id: int
    product_id: int
    verdict: str
    model_version: str
    simulated: bool
    image_url: str
    annotated_url: str
    created_at: datetime
    predictions: list[PredictionOut]
    reviews: list[ReviewOut] = []
    images: list[InspectionImageOut] = []
    detected_category: str = "UNKNOWN"
    category_confidence: float | None = None
    product_name: str = ""
    product_type: str = ""
    material: str = ""
    characteristics: str = ""
    shape_structure: str = ""
    usage: str = ""
    suitability: str = ""
    view_consistency: str = ""
    condition: str = "UNCERTAIN"
    source_mode: str = "manual"
    station_id: str = ""
    classifications: list[dict] = []
    matching: dict = {}


class UploadedImageOut(BaseModel):
    id: str
    inspection_id: int | None = None
    view_name: str
    original_filename: str
    content_type: str
    file_size: int
    image_url: str
    main_object: str = ""
    product_category: str = ""
    product_name: str = ""
    material: str = ""
    description: str = ""
    analysis_status: str = "PENDING"
    quality: dict | None = None
    created_at: datetime
    model_config = {"from_attributes": True}


class BulkDeleteIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
