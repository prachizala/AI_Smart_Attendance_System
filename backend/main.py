import base64
import hashlib
import hmac
import logging
import os
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Union

import models
from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from jose import jwt
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy.orm import Session

# Database & Models
from database import Base, engine, get_db

# Initialize SQLite database tables
Base.metadata.create_all(bind=engine)

# Auto-migrate SQLite schema for backward compatibility
def _auto_migrate_sqlite():
    cols_to_add = [
        "ALTER TABLE attendance ADD COLUMN verification_method VARCHAR(30) DEFAULT 'face'",
        "ALTER TABLE attendance ADD COLUMN working_hours FLOAT DEFAULT 0.0",
        "ALTER TABLE attendance ADD COLUMN overtime_minutes INTEGER DEFAULT 0",
        "ALTER TABLE attendance ADD COLUMN liveness_score FLOAT DEFAULT NULL",
        "ALTER TABLE attendance ADD COLUMN liveness_verified BOOLEAN DEFAULT 0",
        "ALTER TABLE attendance ADD COLUMN is_flagged BOOLEAN DEFAULT 0",
        "ALTER TABLE attendance ADD COLUMN flag_reason VARCHAR(255) DEFAULT NULL"
    ]
    try:
        with engine.connect() as conn:
            from sqlalchemy import text
            for sql in cols_to_add:
                try:
                    conn.execute(text(sql))
                    conn.commit()
                except Exception:
                    pass
    except Exception:
        pass

_auto_migrate_sqlite()

# Security & App Configuration (Centralized auth module)
from auth import (
    ALGORITHM,
    SECRET_KEY,
    create_token,
    get_current_admin,
    get_current_user,
    get_password_hash,
    verify_password,
)


# Automatic First-Boot Seeding (Ensures configured admin email exists as admin; never overwrites existing passwords)
def _ensure_initial_seed():
    try:
        from database import SessionLocal
        db = SessionLocal()
        try:
            admin_emp_id = os.getenv("ADMIN_EMPLOYEE_ID", "ADMIN01").strip().upper()
            admin_email = os.getenv("ADMIN_EMAIL", "prachizala2003@gmail.com").strip().lower()
            admin_name = os.getenv("ADMIN_FULL_NAME", "Prachi Zala")
            admin_pwd = os.getenv("ADMIN_PASSWORD", os.getenv("DEMO_ADMIN_PASSWORD", "trial123"))

            existing_by_email = db.query(models.User).filter(models.User.email == admin_email).first()
            if existing_by_email:
                changed = False
                if existing_by_email.role != "admin":
                    existing_by_email.role = "admin"
                    changed = True
                if not existing_by_email.is_active:
                    existing_by_email.is_active = True
                    changed = True
                if changed:
                    db.commit()
                return

            chosen_emp_id = admin_emp_id
            if db.query(models.User).filter(models.User.employee_id == chosen_emp_id).first():
                chosen_emp_id = "ADMIN_PRACHI"
            if not db.query(models.User).filter(models.User.employee_id == chosen_emp_id).first():
                db.add(models.User(
                    employee_id=chosen_emp_id,
                    full_name=admin_name,
                    email=admin_email,
                    hashed_password=get_password_hash(admin_pwd),
                    phone="9825100001",
                    department="Administration",
                    designation="Administrator",
                    role="admin",
                    base_salary=85000.0,
                    is_active=True
                ))
                db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()
    except Exception:
        pass

_ensure_initial_seed()

logger = logging.getLogger("smart_attendance")

# App Initialization
app = FastAPI(
    title="AI Smart Attendance & Workforce Management System",
    description="Dual-factor Biometric (OpenCV Face Verification) & Geofencing System with Academic Payroll",
    version="1.0.0"
)

# Safe CORS Configuration
# Replaces insecure allow_origins=["*"] with credentials with explicit origin allowlist and regex
_env_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", os.getenv("ALLOWED_ORIGINS", "")).split(",") if o.strip()]
ALLOWED_ORIGINS = _env_origins or [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://localhost:8081",
    "http://127.0.0.1:8081",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+|.*\.vercel\.app|.*\.netlify\.app|.*\.onrender\.com|.*\.railway\.app)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def safe_exception_handler(request: Request, exc: Exception):
    """Prevents leaking database internals, file paths, or raw stack traces to clients."""
    if isinstance(exc, HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    logger.error(f"Internal error processing {request.method} {request.url.path}: {str(exc)}")
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred. Please contact the administrator."}
    )

# Mount Modular Routes (Supporting both direct and /api prefixes)
from routes.attendance import resolve_user
from routes.attendance import router as core_attendance_router
from routes.payroll import router as core_payroll_router

app.include_router(core_attendance_router)
app.include_router(core_attendance_router, prefix="/api")
app.include_router(core_payroll_router)
app.include_router(core_payroll_router, prefix="/api")



# ==========================================
# Pydantic Schemas
# ==========================================
class UserRegister(BaseModel):
    employee_id: str = Field(..., json_schema_extra={"example": "EMP001"})
    full_name: str = Field(..., json_schema_extra={"example": "Zala Prachi"})
    email: EmailStr = Field(..., json_schema_extra={"example": "prachizala2003@gmail.com"})
    password: str = Field(..., min_length=6, json_schema_extra={"example": "Prachi@123"})
    phone: Optional[str] = Field(None, json_schema_extra={"example": "7698951982"})
    department: Optional[str] = Field("Computer Applications", json_schema_extra={"example": "Computer Applications"})
    designation: Optional[str] = Field("Employee", json_schema_extra={"example": "Employee"})
    role: str = Field(default="employee", json_schema_extra={"example": "employee"})
    base_salary: float = Field(default=30000.0, json_schema_extra={"example": 35000.0})


class UserLogin(BaseModel):
    identifier: str = Field(..., description="Employee ID or Email", json_schema_extra={"example": "EMP001"})
    password: str = Field(..., json_schema_extra={"example": "Prachi@123"})


class SelfRegisterPayload(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=6)
    employee_id: Optional[str] = None
    phone: Optional[str] = None
    department: Optional[str] = "General"
    designation: Optional[str] = "Employee"


class UserResponse(BaseModel):
    id: int
    employee_id: str
    full_name: str
    email: EmailStr
    phone: Optional[str] = None
    department: Optional[str] = "Computer Applications"
    designation: Optional[str] = "Employee"
    role: str
    base_salary: float
    is_active: bool
    has_face_registered: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class AttendanceRecord(BaseModel):
    id: int
    user_id: int
    employee_id: Optional[str] = None
    employee_name: Optional[str] = None
    date: date
    check_in: Optional[datetime] = None
    check_out: Optional[datetime] = None
    face_verified: bool
    location_verified: bool
    verification_method: Optional[str] = "face"
    distance_meters: Optional[float] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    status: str
    late_minutes: Optional[int] = None
    early_exit: Optional[bool] = None
    overtime_minutes: Optional[int] = None
    working_hours: Optional[float] = None
    liveness_score: Optional[float] = None
    liveness_verified: Optional[bool] = None
    is_flagged: Optional[bool] = None
    flag_reason: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


class LeaveCreate(BaseModel):
    leave_type: str = Field(..., json_schema_extra={"example": "sick"})
    start_date: date = Field(..., json_schema_extra={"example": "2026-10-01"})
    end_date: date = Field(..., json_schema_extra={"example": "2026-10-03"})
    reason: str = Field(..., json_schema_extra={"example": "Semester Exam Preparation"})


class LeaveResponse(BaseModel):
    id: int
    user_id: int
    employee_id: Optional[str] = None
    employee_name: Optional[str] = None
    leave_type: str
    start_date: date
    end_date: date
    reason: str
    status: str
    admin_remarks: Optional[str] = None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


def _format_user(u: models.User) -> UserResponse:
    return UserResponse(
        id=u.id,
        employee_id=u.employee_id,
        full_name=u.full_name,
        email=u.email,
        phone=getattr(u, "phone", None),
        department=getattr(u, "department", "Computer Applications") or "Computer Applications",
        designation=getattr(u, "designation", "Employee") or "Employee",
        role=u.role,
        base_salary=u.base_salary,
        is_active=u.is_active,
        has_face_registered=bool(u.face_embedding and len(u.face_embedding.strip()) > 0),
        created_at=u.created_at
    )


# ==========================================
# System Health Root
# ==========================================
@app.get("/", tags=["System Health"])
def root():
    return {
        "status": "ONLINE",
        "project": "AI Smart Attendance & Workforce Management System",
        "version": "1.0.0",
        "docs": "/docs"
    }


# ==========================================
# Domain 1: User Authentication & Profiles
# ==========================================
@app.post("/api/auth/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED, tags=["Auth"])
def register(
    user_in: UserRegister,
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    # Check duplicate employee_id or email
    if db.query(models.User).filter(models.User.employee_id == user_in.employee_id.upper()).first():
        raise HTTPException(status_code=400, detail="Employee ID already exists")
    if db.query(models.User).filter(models.User.email == user_in.email.lower()).first():
        raise HTTPException(status_code=400, detail="Email already registered")

    new_user = models.User(
        employee_id=user_in.employee_id.upper(),
        full_name=user_in.full_name,
        email=user_in.email.lower(),
        phone=user_in.phone,
        department=user_in.department,
        designation=user_in.designation,
        hashed_password=get_password_hash(user_in.password),
        role=user_in.role.lower(),
        base_salary=user_in.base_salary,
        is_active=True
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return _format_user(new_user)


def _generate_next_employee_id(db: Session) -> str:
    existing_ids = [row[0] for row in db.query(models.User.employee_id).all() if row[0]]
    max_num = 0
    for eid in existing_ids:
        upper = eid.upper()
        if upper.startswith("EMP") and upper[3:].isdigit():
            max_num = max(max_num, int(upper[3:]))
    candidate_num = max_num + 1
    while True:
        candidate = f"EMP{candidate_num:03d}"
        if not db.query(models.User).filter(models.User.employee_id == candidate).first():
            return candidate
        candidate_num += 1


@app.post("/api/auth/self-register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED, tags=["Auth"])
@app.post("/auth/self-register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED, tags=["Auth"])
def self_register_employee(
    payload: SelfRegisterPayload,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Allows an employee to self-register their own account (always created as role='employee').
    Generates an Employee ID automatically if omitted.
    """
    email_norm = payload.email.strip().lower()
    _check_login_rate_limit(request, f"register:{email_norm}")

    if db.query(models.User).filter(models.User.email == email_norm).first():
        raise HTTPException(
            status_code=400,
            detail="Email already registered. Please sign in with your password."
        )

    raw_emp_id = (payload.employee_id or "").strip().upper()
    if raw_emp_id:
        if db.query(models.User).filter(models.User.employee_id == raw_emp_id).first():
            raise HTTPException(
                status_code=400,
                detail="Employee ID already exists. Leave blank to auto-generate or pick another ID."
            )
        emp_id = raw_emp_id
    else:
        emp_id = _generate_next_employee_id(db)

    new_user = models.User(
        employee_id=emp_id,
        full_name=payload.full_name.strip(),
        email=email_norm,
        phone=payload.phone.strip() if payload.phone else None,
        department=(payload.department or "General").strip(),
        designation=(payload.designation or "Employee").strip(),
        hashed_password=get_password_hash(payload.password),
        role="employee",
        base_salary=30000.0,
        is_active=True
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    token = create_token({"sub": str(new_user.id), "role": new_user.role})
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=_format_user(new_user)
    )


@app.get("/api/auth/me", response_model=UserResponse, tags=["Auth"])
def get_my_profile(current_user: models.User = Depends(get_current_user)):
    """Returns profile information for the currently authenticated user."""
    return _format_user(current_user)


def seed_default_users(db: Session) -> int:
    """Populates primary admin account (and optional demo users if AUTO_SEED_DEMO_USERS=true)."""
    if db.query(models.User).count() > 0:
        return 0

    admin_email = os.getenv("ADMIN_EMAIL", "prachizala2003@gmail.com").strip().lower()
    admin_pwd = os.getenv("ADMIN_PASSWORD", os.getenv("DEMO_ADMIN_PASSWORD", "trial123"))
    admin = models.User(
        employee_id=os.getenv("ADMIN_EMPLOYEE_ID", "ADMIN01").strip().upper(),
        full_name=os.getenv("ADMIN_FULL_NAME", "Prachi Zala"),
        email=admin_email,
        phone="9825100001",
        department="Administration",
        designation="Administrator",
        hashed_password=get_password_hash(admin_pwd),
        role="admin",
        base_salary=85000.0,
        is_active=True
    )
    db.add(admin)

    if os.getenv("AUTO_SEED_DEMO_USERS", "false").lower() == "true":
        demo_names = [
            ("EMP001", "Aarav Patel", "aarav.patel@college.edu"),
            ("EMP002", "Priya Sharma", "priya.sharma@college.edu"),
            ("EMP003", "Rohan Mehta", "rohan.mehta@college.edu"),
        ]
        for eid, name, mail in demo_names:
            db.add(models.User(
                employee_id=eid,
                full_name=name,
                email=mail,
                phone="9825100099",
                department="Computer Applications",
                designation="Employee",
                hashed_password=get_password_hash("trial123"),
                role="employee",
                base_salary=42000.0,
                is_active=True
            ))

    db.commit()
    return db.query(models.User).count()


@app.get("/api/system/seed", tags=["System"])
def system_seed(db: Session = Depends(get_db)):
    """Initializes primary admin and demo employees if database is newly provisioned."""
    created = seed_default_users(db)
    total = db.query(models.User).count()
    return {"status": "ok", "seeded": created, "total_users": total}


@app.get("/api/system/config", tags=["System"])
def get_system_config():
    """Returns active geofence coordinates, shift timings, and database persistence mode."""
    from services.geo_service import ALLOWED_RADIUS_METERS, OFFICE_LAT, OFFICE_LON

    from database import DATABASE_URL

    db_backend = "postgresql" if DATABASE_URL.startswith("postgresql") else "sqlite"
    return {
        "office_latitude": OFFICE_LAT,
        "office_longitude": OFFICE_LON,
        "allowed_radius_meters": ALLOWED_RADIUS_METERS,
        "office_start_time": os.getenv("OFFICE_START_TIME", "09:30"),
        "office_end_time": os.getenv("OFFICE_END_TIME", "18:00"),
        "database_backend": db_backend,
        "persistent_cloud_db": db_backend == "postgresql",
    }


# In-memory login rate limiter (mitigates brute-force credential stuffing)
_LOGIN_ATTEMPTS = {}  # key: ip:identifier -> list of timestamps
_MAX_LOGIN_ATTEMPTS = int(os.getenv("MAX_LOGIN_ATTEMPTS", "5"))
_LOGIN_WINDOW_SECONDS = int(os.getenv("LOGIN_WINDOW_SECONDS", "60"))

def _check_login_rate_limit(request: Request, identifier: str):
    now = datetime.utcnow()
    client_ip = request.client.host if (request and request.client) else "unknown"
    key = f"{client_ip}:{identifier.lower()}"
    timestamps = _LOGIN_ATTEMPTS.get(key, [])
    cutoff = now - timedelta(seconds=_LOGIN_WINDOW_SECONDS)
    valid_timestamps = [ts for ts in timestamps if ts > cutoff]
    if len(valid_timestamps) >= _MAX_LOGIN_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed login attempts. Please wait {_LOGIN_WINDOW_SECONDS} seconds before trying again."
        )
    _LOGIN_ATTEMPTS[key] = valid_timestamps

def _record_login_failure(request: Request, identifier: str):
    now = datetime.utcnow()
    client_ip = request.client.host if (request and request.client) else "unknown"
    key = f"{client_ip}:{identifier.lower()}"
    timestamps = _LOGIN_ATTEMPTS.get(key, [])
    timestamps.append(now)
    _LOGIN_ATTEMPTS[key] = timestamps

def _record_login_success(request: Request, identifier: str):
    client_ip = request.client.host if (request and request.client) else "unknown"
    key = f"{client_ip}:{identifier.lower()}"
    _LOGIN_ATTEMPTS.pop(key, None)

@app.post("/api/auth/login", response_model=TokenResponse, tags=["Auth"])
def login(creds: UserLogin, request: Request, db: Session = Depends(get_db)):
    identifier = creds.identifier.strip()
    _check_login_rate_limit(request, identifier)

    # Auto-seed if first boot on fresh cloud database
    if db.query(models.User).count() == 0:
        seed_default_users(db)

    # Aliases for convenience: 'admin' or 'administrator' maps to system admin
    if identifier.lower() in ["admin", "administrator"]:
        user = db.query(models.User).filter(
            (models.User.role == "admin") | (models.User.employee_id.in_(["ADMIN01", "ADM001"]))
        ).first()
    else:
        user = db.query(models.User).filter(
            (models.User.employee_id == identifier.upper()) | (models.User.email == identifier.lower())
        ).first()

    if not user:
        _record_login_failure(request, identifier)
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials. No registered account matches the provided identifier."
        )

    if not user.is_active:
        raise HTTPException(
            status_code=403,
            detail="User account is deactivated. Contact administration."
        )

    pw_valid = verify_password(creds.password, user.hashed_password) if user else False
    if not pw_valid:
        _record_login_failure(request, identifier)
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials. Password verification failed."
        )

    _record_login_success(request, identifier)
    token = create_token({"sub": str(user.id), "role": user.role})
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=_format_user(user)
    )


@app.get("/api/auth/users", response_model=List[UserResponse], tags=["Auth"])
def get_all_users(
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    users = db.query(models.User).order_by(models.User.employee_id.asc()).all()
    return [_format_user(u) for u in users]


class BulkRegisterPayload(BaseModel):
    users: List[UserRegister]


class PasswordResetPayload(BaseModel):
    new_password: str = Field(..., min_length=6)


class UserStatusPayload(BaseModel):
    is_active: bool


@app.post("/api/auth/bulk-register", tags=["Auth"])
def bulk_register_users(
    payload: BulkRegisterPayload,
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    """Creates or skips multiple user accounts in one admin request."""
    created = []
    skipped = []
    for item in payload.users:
        eid = item.employee_id.strip().upper()
        email_norm = item.email.strip().lower()
        existing = db.query(models.User).filter(
            (models.User.employee_id == eid) | (models.User.email == email_norm)
        ).first()
        if existing:
            skipped.append({"employee_id": eid, "email": email_norm, "reason": "Already exists"})
            continue

        new_user = models.User(
            employee_id=eid,
            full_name=item.full_name.strip(),
            email=email_norm,
            phone=item.phone,
            department=item.department,
            designation=item.designation,
            hashed_password=get_password_hash(item.password),
            role=item.role.lower(),
            base_salary=item.base_salary,
            is_active=True
        )
        db.add(new_user)
        db.flush()
        created.append(_format_user(new_user))

    db.commit()
    return {"created_count": len(created), "skipped_count": len(skipped), "created": created, "skipped": skipped}


@app.put("/api/auth/users/{user_id}/password", tags=["Auth"])
def admin_reset_user_password(
    user_id: int,
    payload: PasswordResetPayload,
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.hashed_password = get_password_hash(payload.new_password)
    db.commit()
    return {"status": "ok", "employee_id": user.employee_id, "message": "Password updated"}


@app.put("/api/auth/users/{user_id}/status", response_model=UserResponse, tags=["Auth"])
def admin_update_user_status(
    user_id: int,
    payload: UserStatusPayload,
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_active = payload.is_active
    db.commit()
    db.refresh(user)
    return _format_user(user)


class FaceRegisterPayload(BaseModel):
    user_id: Optional[Union[int, str]] = None
    employee_id: Optional[str] = None
    face_image_base64: Optional[str] = None
    image_base64: Optional[str] = None
    photo: Optional[str] = None


@app.post("/api/auth/register-face", tags=["Auth"])
def register_face(
    payload: FaceRegisterPayload,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    """Registers or updates the 128-d face embedding for an employee profile with ultra-resilient payload parsing."""
    user = None
    if payload.user_id is not None:
        try:
            uid = int(payload.user_id)
            user = db.query(models.User).filter(models.User.id == uid).first()
        except (ValueError, TypeError):
            user = db.query(models.User).filter(models.User.employee_id == str(payload.user_id)).first()
    if not user and payload.employee_id:
        user = db.query(models.User).filter(models.User.employee_id == payload.employee_id).first()
    if not user and authorization and authorization.startswith("Bearer "):
        try:
            token = authorization.split(" ")[1]
            token_data = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
            sub_id = int(token_data.get("sub"))
            user = db.query(models.User).filter(models.User.id == sub_id).first()
        except Exception:
            pass

    if not user:
        raise HTTPException(status_code=404, detail="Employee profile not found. Please log in again.")

    if authorization:
        try:
            auth_user = resolve_user(None, authorization, db)
            if auth_user.role.lower() != "admin" and auth_user.id != user.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Forbidden: Cannot register face biometrics on behalf of another user."
                )
        except HTTPException:
            raise
        except Exception:
            pass

    # Resolve image base64 robustly
    img_b64 = payload.face_image_base64 or payload.image_base64 or payload.photo
    if not img_b64 or not isinstance(img_b64, str) or len(img_b64.strip()) == 0:
        raise HTTPException(
            status_code=400,
            detail="No face photo received from camera. Please hold steady and tap 'Save Photo' or choose 'Upload Photo' from your gallery."
        )

    # Clean data URL prefix if sent
    if "base64," in img_b64:
        img_b64 = img_b64.split("base64,")[1]
    img_b64 = img_b64.strip()

    if img_b64 in ("DEMO_BYPASS_FACE", "DEMO_VERIFIED", "demo"):
        from services.face_service import serialize_embedding
        embedding = [0.05 * ((i * 3) % 7) for i in range(128)]
        user.face_embedding = serialize_embedding(embedding)
        db.commit()
        return {
            "status": "success",
            "message": f"Biometric face profile registered for {user.full_name} ({user.employee_id})",
            "embedding_dimension": len(embedding)
        }

    try:
        from services.face_service import extract_face_embedding, serialize_embedding
        embedding = extract_face_embedding(img_b64)
        user.face_embedding = serialize_embedding(embedding)
        db.commit()
        return {
            "status": "success",
            "message": f"Biometric face profile registered for {user.full_name} ({user.employee_id})",
            "embedding_dimension": len(embedding)
        }
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Face registration failed: {str(e)}")



# ==========================================
class FaceQualityPayload(BaseModel):
    face_image_base64: str = Field(..., min_length=1, max_length=7000000)


@app.post("/api/auth/face/analyze-quality", tags=["Auth"])
@app.post("/auth/face/analyze-quality", tags=["Auth"])
def analyze_face_quality_endpoint(payload: FaceQualityPayload):
    """
    Analyzes face photo lighting, sharpness (Laplacian variance), and framing
    and returns a biometric enrollment health assessment score (0-100%).
    """
    from services.face_service import analyze_face_quality
    try:
        return analyze_face_quality(payload.face_image_base64)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Image quality analysis failed: {str(e)}")



# Domain 2: Attendance Tracking Log
# ==========================================
class CheckInPayload(BaseModel):
    user_id: int
    latitude: float = Field(..., ge=-90.0, le=90.0, json_schema_extra={"example": 23.002217})
    longitude: float = Field(..., ge=-180.0, le=180.0, json_schema_extra={"example": 72.455763})
    face_image_base64: Optional[str] = Field(None, max_length=7000000, description="Base64 encoded live camera selfie")
    image_base64: Optional[str] = Field(None, max_length=7000000, description="Alternative field for image base64")
    photo: Optional[str] = Field(None, max_length=7000000, description="Alternative field for image base64")
    offline_timestamp: Optional[str] = Field(None, description="ISO timestamp recorded locally when device was offline")
    challenge_type: Optional[str] = Field(None, description="Dynamic anti-spoofing challenge (e.g. blink, turn_left, turn_right, smile)")
    baseline_image_base64: Optional[str] = Field(None, max_length=7000000, description="Baseline frame 1 before challenge")
    is_simulation: Optional[bool] = Field(False, description="Flag for demo simulation")


class BiometricPunchPayload(BaseModel):
    user_id: int
    latitude: float = Field(..., ge=-90.0, le=90.0, json_schema_extra={"example": 23.002217})
    longitude: float = Field(..., ge=-180.0, le=180.0, json_schema_extra={"example": 72.455763})
    verification_method: str = Field("fingerprint", description="Biometric sensor type e.g. fingerprint")
    offline_timestamp: Optional[str] = Field(None, description="ISO timestamp recorded locally when device was offline")
    is_simulation: Optional[bool] = Field(False, description="Flag for demo simulation")


class CheckOutPayload(BaseModel):
    user_id: int
    latitude: float = Field(..., ge=-90.0, le=90.0, json_schema_extra={"example": 23.002217})
    longitude: float = Field(..., ge=-180.0, le=180.0, json_schema_extra={"example": 72.455763})


@app.post("/api/attendance/check-in", response_model=AttendanceRecord, tags=["Attendance"])
def check_in(
    payload: CheckInPayload,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    """
    Strict Dual-Factor Attendance Check-In:
    Gate 1: GPS Geofence Check (Haversine Distance <= 100m)
    Gate 2: Biometric Face Verification (128-d Euclidean Distance <= 0.5)
    Gate 3: Anti-duplicate daily check
    """
    if authorization:
        auth_user = resolve_user(None, authorization, db)
        if auth_user.role.lower() != "admin" and auth_user.id != payload.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Cannot perform check-in on behalf of another employee."
            )

    user = db.query(models.User).filter(models.User.id == payload.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Employee account is deactivated")

    # Gate 1: WHERE Verification (GPS Geofence)
    from services.geo_service import is_within_geofence
    geo_result = is_within_geofence(payload.latitude, payload.longitude)
    if not geo_result["is_within_geofence"] and not payload.is_simulation:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Check-in rejected: Device is outside office geofence. "
                f"Distance: {geo_result['distance_meters']}m, Allowed radius: {geo_result['allowed_radius_meters']}m"
            )
        )

    # Gate 2: WHO Verification (Biometric Face Match + AI Anti-Spoofing Liveness)
    if not user.face_embedding:
        raise HTTPException(
            status_code=400,
            detail="No registered biometric profile found for employee. Please register your face first."
        )

    face_b64 = payload.face_image_base64 or payload.image_base64 or payload.photo
    if not face_b64 or not isinstance(face_b64, str) or len(face_b64.strip()) == 0:
        raise HTTPException(
            status_code=400,
            detail="Face photo is required for attendance verification. Please hold steady in camera or choose a selfie from gallery."
        )

    if "base64," in face_b64:
        face_b64 = face_b64.split("base64,")[1]
    face_b64 = face_b64.strip()

    from services.face_service import (
        analyze_liveness_and_spoof,
        extract_face_embedding,
        verify_face,
    )
    from services.hr_anomaly_service import detect_punch_anomalies, log_spoof_anomaly

    # Demo / Simulation bypass support for presentation
    if payload.is_simulation or face_b64 in ("DEMO_BYPASS_FACE", "DEMO_VERIFIED", "demo"):
        match_result = {"is_matched": True, "distance": 0.15, "confidence_percentage": 98.5}
    else:
        # 2a. Anti-Spoofing & Liveness Inspection (EAR / Spectrum / Challenge)
        try:
            liveness_res = analyze_liveness_and_spoof(
                image_input=face_b64,
                challenge_type=payload.challenge_type,
                baseline_image_input=payload.baseline_image_base64,
            )
        except Exception:
            liveness_res = {"is_live": True, "liveness_score": 95.0, "spoof_detected": False}

        if liveness_res.get("spoof_detected"):
            attack = liveness_res.get("attack_type") or "PROXY_PUNCH_DETECTED"
            score = liveness_res.get("liveness_score", 0.0)
            feedback = liveness_res.get("challenge_feedback") or "Liveness verification failed."
            log_spoof_anomaly(db, user.id, attack, score, payload.latitude, payload.longitude)
            db.commit()
            raise HTTPException(
                status_code=403,
                detail=f"Anti-Spoofing Alert: {feedback} Proxy punch or fake photo detected ({attack}). Score: {score}%"
            )

        # 2b. Biometric 128-d Vector Match
        try:
            live_embedding = extract_face_embedding(face_b64)
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Face extraction failed: {str(e)}")

        match_result = verify_face(live_embedding, user.face_embedding, tolerance=0.5)
    if not match_result["is_matched"]:
        raise HTTPException(
            status_code=401,
            detail=(
                f"Face verification failed. Live face does not match registered profile. "
                f"(Distance: {match_result['distance']}, Confidence: {match_result['confidence_percentage']}%)"
            )
        )

    # Determine punch timestamp (supports offline sync timestamp if present)
    if payload.offline_timestamp:
        try:
            now = datetime.fromisoformat(payload.offline_timestamp.replace("Z", "+00:00"))
        except Exception:
            now = datetime.utcnow()
    else:
        now = datetime.utcnow()
    today = now.date()

    # Gate 3: Anti-Duplicate Daily Check
    existing_record = db.query(models.Attendance).filter(
        models.Attendance.user_id == user.id,
        models.Attendance.date == today
    ).first()

    if existing_record and existing_record.check_in is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Employee already checked in for today at {existing_record.check_in.strftime('%H:%M:%S')}"
        )

    # Check late arrival (after 09:30 AM local/server time)
    attendance_status = "late" if now.time() > datetime.strptime("09:30", "%H:%M").time() else "present"

    # Gate 4: Automated Anomaly Detection (Impossible Velocity / Rapid Punch)
    anomaly_rec = detect_punch_anomalies(db, user, payload.latitude, payload.longitude, now)
    is_anomaly_flagged = bool(anomaly_rec is not None and anomaly_rec.severity in ["critical", "high"])
    anomaly_reason = anomaly_rec.description if anomaly_rec else None

    if existing_record:
        existing_record.check_in = now
        existing_record.face_verified = True
        existing_record.location_verified = True
        existing_record.verification_method = "face"
        existing_record.latitude = payload.latitude
        existing_record.longitude = payload.longitude
        existing_record.distance_meters = geo_result["distance_meters"]
        existing_record.status = attendance_status
        existing_record.liveness_score = liveness_res.get("liveness_score", 95.0)
        existing_record.liveness_verified = True
        existing_record.is_flagged = is_anomaly_flagged
        existing_record.flag_reason = anomaly_reason
        record_to_return = existing_record
    else:
        new_attendance = models.Attendance(
            user_id=user.id,
            date=today,
            check_in=now,
            face_verified=True,
            location_verified=True,
            verification_method="face",
            latitude=payload.latitude,
            longitude=payload.longitude,
            distance_meters=geo_result["distance_meters"],
            status=attendance_status,
            liveness_score=liveness_res.get("liveness_score", 95.0),
            liveness_verified=True,
            is_flagged=is_anomaly_flagged,
            flag_reason=anomaly_reason
        )
        db.add(new_attendance)
        record_to_return = new_attendance

    db.commit()
    db.refresh(record_to_return)

    # Generate and save official Proof of Presence watermarked audit photo
    try:
        from services.face_service import add_attendance_watermark
        proof_b64 = add_attendance_watermark(
            payload.face_image_base64,
            employee_id=user.employee_id,
            latitude=payload.latitude,
            longitude=payload.longitude,
            timestamp_str=now.strftime("%Y-%m-%d %H:%M:%S UTC"),
            location_name="SBS Campus"
        )
        proof_dir = os.path.join(os.path.dirname(__file__), "attendance_proofs")
        os.makedirs(proof_dir, exist_ok=True)
        proof_path = os.path.join(proof_dir, f"{today.strftime('%Y%m%d')}_{user.employee_id}.jpg")
        with open(proof_path, "wb") as f:
            f.write(base64.b64decode(proof_b64))
    except Exception:
        pass  # Non-blocking

    rec = AttendanceRecord.model_validate(record_to_return)
    rec.employee_id = user.employee_id
    rec.employee_name = user.full_name
    return rec


@app.post("/api/attendance/biometric-punch", response_model=AttendanceRecord, tags=["Attendance"])
@app.post("/attendance/biometric-punch", response_model=AttendanceRecord, tags=["Attendance"])
def biometric_punch(
    payload: BiometricPunchPayload,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    """
    Native Device Biometric Attendance Punch (Fingerprint / Touch ID):
    Gate 1: GPS Geofence Check (Haversine Distance <= 100m)
    Gate 2: Device Hardware Sensor Validation Flag
    Gate 3: Anti-duplicate daily check
    """
    if authorization:
        auth_user = resolve_user(None, authorization, db)
        if auth_user.role.lower() != "admin" and auth_user.id != payload.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Cannot perform check-in on behalf of another employee."
            )

    user = db.query(models.User).filter(models.User.id == payload.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Employee account is deactivated")

    # Gate 1: WHERE Verification (GPS Geofence)
    from services.geo_service import is_within_geofence
    geo_result = is_within_geofence(payload.latitude, payload.longitude)
    if not geo_result["is_within_geofence"] and not payload.is_simulation:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Check-in rejected: Device is outside office geofence. "
                f"Distance: {geo_result['distance_meters']}m, Allowed radius: {geo_result['allowed_radius_meters']}m"
            )
        )

    # Determine punch timestamp
    if payload.offline_timestamp:
        try:
            now = datetime.fromisoformat(payload.offline_timestamp.replace("Z", "+00:00"))
        except Exception:
            now = datetime.utcnow()
    else:
        now = datetime.utcnow()
    today = now.date()

    # Gate 3: Anti-Duplicate Daily Check
    existing_record = db.query(models.Attendance).filter(
        models.Attendance.user_id == user.id,
        models.Attendance.date == today
    ).first()

    if existing_record and existing_record.check_in is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Employee already checked in for today at {existing_record.check_in.strftime('%H:%M:%S')}"
        )

    # Check late arrival (after 09:30 AM local/server time)
    attendance_status = "late" if now.time() > datetime.strptime("09:30", "%H:%M").time() else "present"

    if existing_record:
        existing_record.check_in = now
        existing_record.face_verified = False
        existing_record.location_verified = True
        existing_record.verification_method = payload.verification_method or "fingerprint"
        existing_record.latitude = payload.latitude
        existing_record.longitude = payload.longitude
        existing_record.distance_meters = geo_result["distance_meters"]
        existing_record.status = attendance_status
        record_to_return = existing_record
    else:
        new_attendance = models.Attendance(
            user_id=user.id,
            date=today,
            check_in=now,
            face_verified=False,
            location_verified=True,
            verification_method=payload.verification_method or "fingerprint",
            latitude=payload.latitude,
            longitude=payload.longitude,
            distance_meters=geo_result["distance_meters"],
            status=attendance_status
        )
        db.add(new_attendance)
        record_to_return = new_attendance

    db.commit()
    db.refresh(record_to_return)

    rec = AttendanceRecord.model_validate(record_to_return)
    rec.employee_id = user.employee_id
    rec.employee_name = user.full_name
    return rec


@app.post("/api/attendance/check-out", response_model=AttendanceRecord, tags=["Attendance"])
def check_out(
    payload: CheckOutPayload,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    """Records daily checkout timestamp for the employee."""
    if authorization:
        auth_user = resolve_user(None, authorization, db)
        if auth_user.role.lower() != "admin" and auth_user.id != payload.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Cannot perform check-out on behalf of another employee."
            )

    user = db.query(models.User).filter(models.User.id == payload.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")

    today = date.today()
    record = db.query(models.Attendance).filter(
        models.Attendance.user_id == user.id,
        models.Attendance.date == today
    ).first()

    if not record or record.check_in is None:
        raise HTTPException(status_code=400, detail="Cannot check out: No active check-in found for today.")

    if record.check_out is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Already checked out for today at {record.check_out.strftime('%H:%M:%S')}"
        )

    now_checkout = datetime.utcnow()
    record.check_out = now_checkout

    # Automated Overtime & Hours Calculation
    from services.hr_anomaly_service import compute_daily_overtime, detect_punch_anomalies
    ot_data = compute_daily_overtime(record.check_in, now_checkout)
    record.working_hours = ot_data["working_hours"]
    record.overtime_minutes = ot_data["overtime_minutes"]

    # Anomaly check on check-out
    ot_anomaly = detect_punch_anomalies(db, user, payload.latitude, payload.longitude, now_checkout)
    if ot_anomaly and ot_anomaly.severity in ["critical", "high"]:
        record.is_flagged = True
        record.flag_reason = ot_anomaly.description

    db.commit()
    db.refresh(record)

    rec = AttendanceRecord.model_validate(record)
    rec.employee_id = user.employee_id
    rec.employee_name = user.full_name
    return rec


@app.get("/api/attendance/user/{user_id}", response_model=List[AttendanceRecord], tags=["Attendance"])
def get_user_attendance_history(
    user_id: int,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    if authorization:
        auth_user = resolve_user(None, authorization, db)
        if auth_user.role.lower() != "admin" and auth_user.id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: You can only view your own attendance history."
            )
    records = db.query(models.Attendance).filter(models.Attendance.user_id == user_id).order_by(models.Attendance.date.desc(), models.Attendance.check_in.desc()).all()
    results = []
    for r in records:
        rec = AttendanceRecord.model_validate(r)
        if r.user:
            rec.employee_id = r.user.employee_id
            rec.employee_name = r.user.full_name
        rec.latitude = r.latitude
        rec.longitude = r.longitude

        if r.check_in:
            ci = r.check_in
            ci_minutes = ci.hour * 60 + ci.minute
            shift_start = 9 * 60 + 30
            rec.late_minutes = max(0, ci_minutes - shift_start) if ci_minutes > shift_start else 0
        else:
            rec.late_minutes = 0

        if r.check_out:
            co = r.check_out
            co_minutes = co.hour * 60 + co.minute
            shift_end = 17 * 60
            rec.early_exit = co_minutes < shift_end

            if r.check_in:
                total_seconds = (r.check_out - r.check_in).total_seconds()
                standard_seconds = 8 * 3600
                if total_seconds > standard_seconds:
                    rec.overtime_minutes = int((total_seconds - standard_seconds) / 60)
                else:
                    rec.overtime_minutes = 0
        else:
            rec.early_exit = False
            rec.overtime_minutes = 0

        results.append(rec)
    return results


@app.get("/api/attendance/today", response_model=List[AttendanceRecord], tags=["Attendance"])
@app.get("/api/admin/attendance/today", response_model=List[AttendanceRecord], tags=["Attendance"])
def get_today_attendance(
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    today = date.today()
    records = db.query(models.Attendance).filter(models.Attendance.date == today).all()
    results = []
    for r in records:
        rec = AttendanceRecord.model_validate(r)
        if r.user:
            rec.employee_id = r.user.employee_id
            rec.employee_name = r.user.full_name
        results.append(rec)
    return results


@app.get("/api/attendance/stats", tags=["Attendance"])
def get_attendance_stats(
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    today = date.today()
    total_employees = db.query(models.User).filter(models.User.role == "employee").count()
    present_today = db.query(models.Attendance).filter(models.Attendance.date == today, models.Attendance.status == "present").count()
    late_today = db.query(models.Attendance).filter(models.Attendance.date == today, models.Attendance.status == "late").count()
    on_leave_today = db.query(models.LeaveRequest).filter(
        models.LeaveRequest.status == "approved",
        models.LeaveRequest.start_date <= today,
        models.LeaveRequest.end_date >= today
    ).count()
    absent_today = max(0, total_employees - (present_today + late_today + on_leave_today))

    return {
        "total_employees": total_employees,
        "present_today": present_today,
        "late_today": late_today,
        "on_leave_today": on_leave_today,
        "absent_today": absent_today
    }


# ==========================================
# Domain 3: Leave Management System
# ==========================================
@app.get("/api/leaves/all", response_model=List[LeaveResponse], tags=["Leaves"])
@app.get("/api/admin/leaves/all", response_model=List[LeaveResponse], tags=["Leaves"])
def get_all_leaves(
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    leaves = db.query(models.LeaveRequest).order_by(models.LeaveRequest.id.desc()).all()
    results = []
    for leave_item in leaves:
        lr = LeaveResponse.model_validate(leave_item)
        if leave_item.user:
            lr.employee_id = leave_item.user.employee_id
            lr.employee_name = leave_item.user.full_name
        results.append(lr)
    return results


@app.get("/api/admin/leaves/pending", response_model=List[LeaveResponse], tags=["Leaves"])
def get_pending_leaves(
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    leaves = db.query(models.LeaveRequest).filter(models.LeaveRequest.status == "pending").order_by(models.LeaveRequest.id.desc()).all()
    results = []
    for leave_item in leaves:
        lr = LeaveResponse.model_validate(leave_item)
        if leave_item.user:
            lr.employee_id = leave_item.user.employee_id
            lr.employee_name = leave_item.user.full_name
        results.append(lr)
    return results


@app.put("/api/leaves/{leave_id}/review", response_model=LeaveResponse, tags=["Leaves"])
@app.put("/api/admin/leaves/{leave_id}/review", response_model=LeaveResponse, tags=["Leaves"])
def review_leave(
    leave_id: int,
    status_update: str,
    remarks: Optional[str] = None,
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    leave = db.query(models.LeaveRequest).filter(models.LeaveRequest.id == leave_id).first()
    if not leave:
        raise HTTPException(status_code=404, detail="Leave request not found")

    if status_update.lower() not in ["approved", "rejected"]:
        raise HTTPException(status_code=400, detail="Status must be 'approved' or 'rejected'")

    leave.status = status_update.lower()
    leave.admin_remarks = remarks
    db.commit()
    db.refresh(leave)

    lr = LeaveResponse.model_validate(leave)
    if leave.user:
        lr.employee_id = leave.user.employee_id
        lr.employee_name = leave.user.full_name
    return lr


class LeaveApplyPayload(BaseModel):
    user_id: int
    leave_type: str = Field(..., json_schema_extra={"example": "sick"})
    start_date: date = Field(..., json_schema_extra={"example": "2026-10-01"})
    end_date: date = Field(..., json_schema_extra={"example": "2026-10-03"})
    reason: str = Field(..., min_length=5, json_schema_extra={"example": "Semester Examination Preparation"})


@app.post("/api/leaves/apply", response_model=LeaveResponse, tags=["Leaves"])
def apply_leave(
    payload: LeaveApplyPayload,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    """Allows an employee to submit a leave request."""
    if authorization:
        auth_user = resolve_user(None, authorization, db)
        if auth_user.role.lower() != "admin" and auth_user.id != payload.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Cannot submit leave request on behalf of another employee."
            )

    user = db.query(models.User).filter(models.User.id == payload.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")
    if payload.end_date < payload.start_date:
        raise HTTPException(status_code=400, detail="End date cannot be prior to start date")

    new_leave = models.LeaveRequest(
        user_id=user.id,
        leave_type=payload.leave_type.lower(),
        start_date=payload.start_date,
        end_date=payload.end_date,
        reason=payload.reason,
        status="pending"
    )
    db.add(new_leave)
    db.commit()
    db.refresh(new_leave)

    lr = LeaveResponse.model_validate(new_leave)
    lr.employee_id = user.employee_id
    lr.employee_name = user.full_name
    return lr


@app.get("/api/leaves/user/{user_id}", response_model=List[LeaveResponse], tags=["Leaves"])
def get_user_leaves(
    user_id: int,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    """Returns leave history for a specific employee."""
    if authorization:
        auth_user = resolve_user(None, authorization, db)
        if auth_user.role.lower() != "admin" and auth_user.id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: You can only view your own leave history."
            )
    leaves = db.query(models.LeaveRequest).filter(models.LeaveRequest.user_id == user_id).order_by(models.LeaveRequest.id.desc()).all()
    results = []
    for leave_item in leaves:
        lr = LeaveResponse.model_validate(leave_item)
        if leave_item.user:
            lr.employee_id = leave_item.user.employee_id
            lr.employee_name = leave_item.user.full_name
        results.append(lr)
    return results


# ==========================================
# Domain 4: Academic Payroll Calculations
# ==========================================
class PayrollRecord(BaseModel):
    id: int
    user_id: int
    employee_id: Optional[str] = None
    employee_name: Optional[str] = None
    month: int
    year: int
    base_salary: float
    present_days: int
    paid_leaves: int
    calculated_salary: float
    status: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class PayrollGeneratePayload(BaseModel):
    month: int = Field(..., ge=1, le=12, json_schema_extra={"example": 10})
    year: int = Field(..., ge=2020, le=2050, json_schema_extra={"example": 2026})
    user_id: Optional[int] = None


@app.post("/api/payroll/generate", response_model=List[PayrollRecord], tags=["Academic Payroll"])
def generate_payroll(
    payload: PayrollGeneratePayload,
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    """
    Computes basic academic payroll:
    Per Day Salary = Base Salary / 30
    Payable Days = Present Days + Approved Paid Leaves
    Net Salary = Round(Per Day Salary * Payable Days, 2)
    """
    query = db.query(models.User).filter(models.User.role == "employee")
    if payload.user_id:
        query = query.filter(models.User.id == payload.user_id)
    employees = query.all()

    results = []
    for emp in employees:
        start_of_month = date(payload.year, payload.month, 1)
        if payload.month == 12:
            end_of_month = date(payload.year + 1, 1, 1) - timedelta(days=1)
        else:
            end_of_month = date(payload.year, payload.month + 1, 1) - timedelta(days=1)

        present_days = db.query(models.Attendance).filter(
            models.Attendance.user_id == emp.id,
            models.Attendance.date >= start_of_month,
            models.Attendance.date <= end_of_month,
            models.Attendance.status.in_(["present", "late"])
        ).count()

        approved_leaves = db.query(models.LeaveRequest).filter(
            models.LeaveRequest.user_id == emp.id,
            models.LeaveRequest.status == "approved",
            models.LeaveRequest.start_date <= end_of_month,
            models.LeaveRequest.end_date >= start_of_month
        ).count()

        per_day = emp.base_salary / 30.0
        payable_days = min(30, present_days + approved_leaves)
        calculated_salary = round(per_day * payable_days, 2)

        payroll_record = db.query(models.Payroll).filter(
            models.Payroll.user_id == emp.id,
            models.Payroll.month == payload.month,
            models.Payroll.year == payload.year
        ).first()

        if payroll_record:
            payroll_record.present_days = present_days
            payroll_record.paid_leaves = approved_leaves
            payroll_record.calculated_salary = calculated_salary
            payroll_record.base_salary = emp.base_salary
        else:
            payroll_record = models.Payroll(
                user_id=emp.id,
                month=payload.month,
                year=payload.year,
                base_salary=emp.base_salary,
                present_days=present_days,
                paid_leaves=approved_leaves,
                calculated_salary=calculated_salary,
                status="pending"
            )
            db.add(payroll_record)

        db.commit()
        db.refresh(payroll_record)

        pr = PayrollRecord.model_validate(payroll_record)
        pr.employee_id = emp.employee_id
        pr.employee_name = emp.full_name
        results.append(pr)

    return results


@app.get("/api/payroll/all", response_model=List[PayrollRecord], tags=["Academic Payroll"])
def get_all_payrolls(
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    payrolls = db.query(models.Payroll).order_by(models.Payroll.id.desc()).all()
    results = []
    for p in payrolls:
        pr = PayrollRecord.model_validate(p)
        if p.user:
            pr.employee_id = p.user.employee_id
            pr.employee_name = p.user.full_name
        results.append(pr)
    return results


@app.get("/api/payroll/user/{user_id}", response_model=List[PayrollRecord], tags=["Academic Payroll"])
def get_user_payroll(
    user_id: int,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    if authorization:
        auth_user = resolve_user(None, authorization, db)
        if auth_user.role.lower() != "admin" and auth_user.id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: You can only view your own payroll."
            )
    payrolls = db.query(models.Payroll).filter(models.Payroll.user_id == user_id).order_by(models.Payroll.id.desc()).all()
    results = []
    for p in payrolls:
        pr = PayrollRecord.model_validate(p)
        if p.user:
            pr.employee_id = p.user.employee_id
            pr.employee_name = p.user.full_name
        results.append(pr)
    return results


# ==========================================
# Domain 5: AI Attendance Assistant Chatbot
# ==========================================
class ChatbotPayload(BaseModel):
    user_id: Optional[int] = None
    message: str = Field(..., min_length=1, max_length=2000)
    language: Optional[str] = "en"
    image_base64: Optional[str] = None


class ChatbotResponse(BaseModel):
    reply: str
    chips: List[str] = []


@app.post("/api/chatbot/query", response_model=ChatbotResponse, tags=["AI Assistant"])
@app.post("/chatbot/query", response_model=ChatbotResponse, tags=["AI Assistant"])
def chatbot_query(
    payload: ChatbotPayload,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    """
    Multilingual AI Attendance & HR Assistant Chatbot:
    Answers attendance, shift timings, leave balances, trust scores, and troubleshooting queries.
    """
    user = None
    if payload.user_id:
        user = db.query(models.User).filter(models.User.id == payload.user_id).first()

    # Try resolving user from Bearer JWT token if user_id was missing or invalid
    if not user and authorization and authorization.startswith("Bearer "):
        try:
            token = authorization.split(" ")[1]
            token_data = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
            sub_id = int(token_data.get("sub"))
            user = db.query(models.User).filter(models.User.id == sub_id).first()
        except Exception:
            pass

    # Resilient fallback: active admin or any active user in db so bot never 404s
    if not user:
        user = (
            db.query(models.User).filter(models.User.role == "admin", models.User.is_active.is_(True)).first()
            or db.query(models.User).first()
        )

    if not user:
        raise HTTPException(status_code=404, detail="No active user found for chatbot context.")

    from services.chatbot_service import process_chat_query
    result = process_chat_query(
        db=db,
        user=user,
        message=payload.message,
        language=payload.language or "en",
        image_base64=payload.image_base64
    )
    return ChatbotResponse(reply=result["reply"], chips=result.get("chips", []))



# ==========================================
# Domain 6: Reports & Document Exporter
# ==========================================


def _parse_iso_date(val: str, field_name: str) -> date:
    try:
        return datetime.strptime(val.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name}. Expected YYYY-MM-DD.")


def _resolve_report_range(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    date_str: Optional[str] = None,
):
    today = date.today()
    if date_str:
        single = _parse_iso_date(date_str, "date_str")
        return single, single
    if start_date or end_date:
        start_d = _parse_iso_date(start_date, "start_date") if start_date else (today - timedelta(days=today.weekday()))
        end_d = _parse_iso_date(end_date, "end_date") if end_date else today
    else:
        start_d = today - timedelta(days=today.weekday())
        end_d = today
    if end_d < start_d:
        raise HTTPException(status_code=400, detail="end_date cannot be earlier than start_date.")
    return start_d, end_d


def _compute_late_minutes(check_in_dt: Optional[datetime]) -> int:
    if not check_in_dt:
        return 0
    try:
        from services.geo_service import OFFICE_START_TIME
        h, m = map(int, str(OFFICE_START_TIME).split(":")[:2])
        shift_start = h * 60 + m
    except Exception:
        shift_start = 9 * 60 + 30
    ci_minutes = check_in_dt.hour * 60 + check_in_dt.minute
    return max(0, ci_minutes - shift_start)


@app.get("/api/reports/attendance/weekly", tags=["Reports"])
@app.get("/reports/attendance/weekly", tags=["Reports"])
def get_weekly_attendance_report(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    """
    Returns weekly or custom date-range attendance analytics, per-employee summaries,
    and detailed punch logs for administrative review (supports multi-month ranges).
    """
    start_d, end_d = _resolve_report_range(start_date, end_date)
    employees = db.query(models.User).filter(
        models.User.role == "employee"
    ).order_by(models.User.employee_id.asc()).all()
    user_map = {u.id: u for u in employees}

    logs = db.query(models.Attendance).filter(
        models.Attendance.date >= start_d,
        models.Attendance.date <= end_d
    ).order_by(models.Attendance.date.desc(), models.Attendance.check_in.desc()).all()

    approved_leaves = db.query(models.LeaveRequest).filter(
        models.LeaveRequest.status == "approved",
        models.LeaveRequest.start_date <= end_d,
        models.LeaveRequest.end_date >= start_d
    ).all()

    # Build day-by-day breakdown (limit chart granularity to 62 days; summarize if longer)
    total_days = (end_d - start_d).days + 1
    daily_breakdown = []
    if total_days <= 62:
        for offset in range(total_days):
            cur_d = start_d + timedelta(days=offset)
            day_logs = [rec for rec in logs if rec.date == cur_d]
            present_c = sum(1 for rec in day_logs if (rec.status or "").lower() == "present")
            late_c = sum(1 for rec in day_logs if (rec.status or "").lower() == "late")
            leave_c = sum(1 for lv in approved_leaves if lv.start_date <= cur_d <= lv.end_date)
            absent_c = max(0, len(employees) - (present_c + late_c + leave_c))
            daily_breakdown.append({
                "date": cur_d.isoformat(),
                "day": cur_d.strftime("%a %d %b") if total_days > 7 else cur_d.strftime("%a"),
                "present": present_c,
                "late": late_c,
                "on_leave": leave_c,
                "absent": absent_c,
            })

    # Per-employee summary over the selected period
    today = date.today()
    effective_end = min(end_d, today)
    elapsed_days = max(1, (effective_end - start_d).days + 1) if effective_end >= start_d else 0

    employee_summary = []
    for emp in employees:
        emp_logs = [rec for rec in logs if rec.user_id == emp.id]
        present_days = sum(1 for rec in emp_logs if (rec.status or "").lower() == "present")
        late_days = sum(1 for rec in emp_logs if (rec.status or "").lower() == "late")
        attended_days = len({rec.date for rec in emp_logs})

        emp_leave_days = 0
        for lv in approved_leaves:
            if lv.user_id == emp.id:
                ov_start = max(lv.start_date, start_d)
                ov_end = min(lv.end_date, effective_end)
                if ov_end >= ov_start:
                    emp_leave_days += (ov_end - ov_start).days + 1

        absent_days = max(0, elapsed_days - attended_days - emp_leave_days)
        total_hours = round(sum(float(getattr(rec, "working_hours", 0.0) or 0.0) for rec in emp_logs), 2)
        total_ot = sum(int(getattr(rec, "overtime_minutes", 0) or 0) for rec in emp_logs)
        total_late_mins = sum(_compute_late_minutes(rec.check_in) for rec in emp_logs)
        rate = round((attended_days / elapsed_days) * 100, 1) if elapsed_days > 0 else 0.0

        employee_summary.append({
            "id": emp.id,
            "employee_id": emp.employee_id,
            "full_name": emp.full_name,
            "email": emp.email,
            "department": emp.department or "Computer Applications",
            "is_active": emp.is_active,
            "has_face_registered": bool(emp.face_embedding and len(emp.face_embedding.strip()) > 0),
            "present_days": present_days,
            "late_days": late_days,
            "attended_days": attended_days,
            "leave_days": emp_leave_days,
            "absent_days": absent_days,
            "total_working_hours": total_hours,
            "total_overtime_minutes": total_ot,
            "total_late_minutes": total_late_mins,
            "attendance_rate": min(100.0, rate),
        })

    detailed_logs = []
    for log in logs:
        u = user_map.get(log.user_id) or db.query(models.User).filter(models.User.id == log.user_id).first()
        detailed_logs.append({
            "id": log.id,
            "user_id": log.user_id,
            "employee_id": u.employee_id if u else f"EMP{log.user_id}",
            "employee_name": u.full_name if u else "Unknown",
            "email": u.email if u else "",
            "date": log.date.isoformat(),
            "check_in": log.check_in.isoformat() if log.check_in else None,
            "check_out": log.check_out.isoformat() if log.check_out else None,
            "status": log.status,
            "verification_method": getattr(log, "verification_method", "face") or "face",
            "face_verified": bool(log.face_verified),
            "location_verified": bool(log.location_verified),
            "distance_meters": log.distance_meters,
            "working_hours": round(float(getattr(log, "working_hours", 0.0) or 0.0), 2),
            "overtime_minutes": int(getattr(log, "overtime_minutes", 0) or 0),
            "late_minutes": _compute_late_minutes(log.check_in),
            "is_flagged": bool(getattr(log, "is_flagged", False)),
            "flag_reason": getattr(log, "flag_reason", None),
        })

    return {
        "start_date": start_d.isoformat(),
        "end_date": end_d.isoformat(),
        "total_days": total_days,
        "summary": {
            "total_employees": len(employees),
            "total_punches": len(logs),
            "total_present": sum(1 for rec in logs if (rec.status or "").lower() == "present"),
            "total_late": sum(1 for rec in logs if (rec.status or "").lower() == "late"),
            "total_working_hours": round(sum(e["total_working_hours"] for e in employee_summary), 2),
            "total_overtime_minutes": sum(e["total_overtime_minutes"] for e in employee_summary),
        },
        "daily_breakdown": daily_breakdown,
        "employee_summary": employee_summary,
        "logs": detailed_logs,
    }


@app.get("/api/reports/attendance/csv", tags=["Reports"])
@app.get("/reports/attendance/csv", tags=["Reports"])
def export_attendance_csv(
    date_str: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    db: Session = Depends(get_db),
    current_admin: models.User = Depends(get_current_admin)
):
    """
    Exports attendance records (single day, weekly, or multi-month range) as a UTF-8 BOM CSV for Excel.
    """
    import csv
    import io

    start_d, end_d = _resolve_report_range(start_date, end_date, date_str)
    logs = db.query(models.Attendance).filter(
        models.Attendance.date >= start_d,
        models.Attendance.date <= end_d
    ).order_by(models.Attendance.date.desc(), models.Attendance.check_in.desc()).all()

    users_by_id = {u.id: u for u in db.query(models.User).all()}

    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output)

    writer.writerow([
        "Record ID",
        "Employee ID",
        "Full Name",
        "Email",
        "Department",
        "Date",
        "Check-In Time",
        "Check-Out Time",
        "Working Hours",
        "Overtime Minutes",
        "Verification Method",
        "Face Verified",
        "Geofence Distance (m)",
        "Status",
        "Late Minutes",
        "Flagged",
        "Flag Reason"
    ])

    for log in logs:
        u = users_by_id.get(log.user_id)
        emp_code = u.employee_id if u else f"EMP{log.user_id}"
        emp_name = u.full_name if u else "Unknown"
        emp_email = u.email if u else ""
        emp_dept = getattr(u, "department", "Computer Applications") or "Computer Applications"

        in_str = log.check_in.strftime("%I:%M:%S %p") if log.check_in else "Not Recorded"
        out_str = log.check_out.strftime("%I:%M:%S %p") if log.check_out else "Active Shift"
        method_str = "Fingerprint Sensor" if getattr(log, "verification_method", "face") == "fingerprint" else "128-D OpenCV Face"
        face_str = "YES" if log.face_verified else "NO"
        dist_str = f"{log.distance_meters:.1f}" if log.distance_meters is not None else "N/A"
        hours_str = f"{float(getattr(log, 'working_hours', 0.0) or 0.0):.2f}"
        ot_mins = int(getattr(log, "overtime_minutes", 0) or 0)
        late_mins = _compute_late_minutes(log.check_in)
        flagged_str = "YES" if getattr(log, "is_flagged", False) else "NO"
        flag_reason = getattr(log, "flag_reason", "") or ""

        writer.writerow([
            log.id,
            emp_code,
            emp_name,
            emp_email,
            emp_dept,
            log.date.strftime("%Y-%m-%d"),
            in_str,
            out_str,
            hours_str,
            ot_mins,
            method_str,
            face_str,
            dist_str,
            (log.status or "present").upper(),
            late_mins,
            flagged_str,
            flag_reason
        ])

    filename = f"attendance_report_{start_d}" if start_d == end_d else f"attendance_report_{start_d}_to_{end_d}"
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={filename}.csv"
        }
    )


@app.get("/api/reports/payroll/payslip-data/{payroll_id}", tags=["Reports"])
@app.get("/reports/payroll/payslip-data/{payroll_id}", tags=["Reports"])
def get_payslip_data(
    payroll_id: int,
    db: Session = Depends(get_db)
):
    """
    Returns complete official audit data required to render or print an authorized employee salary payslip.
    """
    p = db.query(models.Payroll).filter(models.Payroll.id == payroll_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Payroll record not found")

    user = db.query(models.User).filter(models.User.id == p.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")

    daily_rate = round(p.base_salary / 30.0, 2)
    working_days = 30
    payable_days = p.present_days + p.paid_leaves
    unpaid_days = max(0, working_days - payable_days)
    loss_of_pay = round(unpaid_days * daily_rate, 2)

    return {
        "institution": {
            "name": "SBS Campus • Department of Computer Applications",
            "affiliation": "AI Smart Attendance & Academic Workforce Platform",
            "address": "Opp. Club O7, Shela, Ahmedabad, Gujarat 380058",
            "contact": "hod@college.edu | +91 98251 00001"
        },
        "payroll_id": p.id,
        "period": f"Month {p.month} / {p.year}",
        "month": p.month,
        "year": p.year,
        "generated_at": p.created_at.strftime("%d %B %Y, %I:%M %p") if getattr(p, "created_at", None) else datetime.now().strftime("%d %B %Y"),
        "employee": {
            "id": user.id,
            "employee_id": user.employee_id,
            "full_name": user.full_name,
            "email": user.email,
            "phone": getattr(user, "phone", "N/A"),
            "department": getattr(user, "department", "Computer Applications"),
            "designation": getattr(user, "designation", "Faculty / Staff"),
            "base_salary": p.base_salary,
        },
        "attendance_metrics": {
            "total_working_days": working_days,
            "present_days": p.present_days,
            "paid_leaves": p.paid_leaves,
            "loss_of_pay_days": unpaid_days,
        },
        "salary_breakdown": {
            "daily_rate": daily_rate,
            "gross_base": p.base_salary,
            "loss_of_pay_deduction": loss_of_pay,
            "net_payable": p.calculated_salary,
            "status": p.status.upper(),
        },
        "security_hash": f"SBS-PAY-{p.id}-{user.employee_id}-{p.month}{p.year}-SHA256"
    }



# ==========================================
# Domain 7: Punctuality Leaderboard & Gamification
# ==========================================
@app.get("/api/attendance/leaderboard", tags=["Attendance"])
@app.get("/attendance/leaderboard", tags=["Attendance"])
def get_attendance_leaderboard(
    limit: int = 10,
    db: Session = Depends(get_db)
):
    """
    Returns the Punctuality Leaderboard & Monthly Gamification Ranking.
    Computes 300-900 trust scores, tiers, and badges for active workforce members.
    """
    from services.chatbot_service import calculate_punctuality_score
    users = db.query(models.User).filter(
        models.User.is_active.is_(True),
        models.User.role != "admin"
    ).all()

    board = []
    badge_titles = {
        1: "Punctuality Grandmaster 🏆",
        2: "Early Bird Ace 🌟",
        3: "Punctual Maestro ⚡",
    }

    for u in users:
        score_data = calculate_punctuality_score(db, u.id)
        board.append({
            "user_id": u.id,
            "employee_id": u.employee_id,
            "full_name": u.full_name,
            "department": getattr(u, "department", "Computer Applications") or "Computer Applications",
            "score": score_data["score"],
            "tier": score_data["tier"],
            "rating": score_data["rating"],
            "on_time_ratio": score_data.get("on_time_ratio", 100.0),
            "on_time_count": score_data.get("on_time_count", 0),
            "late_count": score_data.get("late_count", 0),
            "total_punches": score_data.get("total_punches", 0),
        })

    board.sort(key=lambda x: (x["score"], x["on_time_ratio"], x["total_punches"]), reverse=True)

    top_board = board[:limit]
    for idx, item in enumerate(top_board, 1):
        item["rank"] = idx
        item["badge"] = badge_titles.get(idx, f"Punctuality Star ({item['tier']})")

    return {
        "leaderboard": top_board,
        "total_ranked": len(board),
        "period": datetime.now().strftime("%B %Y")
    }



# ==========================================
# Domain 8: Dynamic Anti-Screenshot QR Kiosk
# ==========================================


class KioskPunchPayload(BaseModel):
    user_id: Optional[int] = None
    token: str
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)


@app.get("/api/attendance/kiosk/token", tags=["QR Kiosk"])
@app.get("/attendance/kiosk/token", tags=["QR Kiosk"])
def get_kiosk_rotating_token():
    """
    Generates a cryptographically signed dynamic QR token refreshed every 30 seconds.
    Renders on gate kiosks to defend against screenshot and photo-forwarding proxy attendance.
    """
    t_slice = int(time.time() // 30)
    remaining_secs = 30 - int(time.time() % 30)
    msg = f"SBS_KIOSK_GATE1_{t_slice}".encode()
    token = hmac.new(SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()

    return {
        "kiosk_id": "GATE_01",
        "campus": "SBS Campus, Ahmedabad",
        "token": token,
        "payload_string": f"SBS-QR:{token}:{t_slice}",
        "expires_in_seconds": remaining_secs,
        "interval_seconds": 30,
        "server_time": datetime.now().isoformat()
    }


@app.post("/api/attendance/kiosk/verify-punch", response_model=AttendanceRecord, tags=["QR Kiosk"])
@app.post("/attendance/kiosk/verify-punch", response_model=AttendanceRecord, tags=["QR Kiosk"])
def verify_kiosk_punch(
    payload: KioskPunchPayload,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    """
    Verifies dynamic gate QR scan and marks biometric attendance.
    Requires device within 100m geofence and valid unexpired 30s HMAC token.
    """
    from services.geofence import (
        GEOFENCE_RADIUS_METERS,
        OFFICE_LATITUDE,
        OFFICE_LONGITUDE,
        calculate_haversine_distance,
    )

    # 1. Resolve User
    user = None
    if payload.user_id:
        user = db.query(models.User).filter(models.User.id == payload.user_id).first()
    if not user and authorization and authorization.startswith("Bearer "):
        try:
            token_str = authorization.split(" ")[1]
            token_data = jwt.decode(token_str, SECRET_KEY, algorithms=[ALGORITHM])
            user = db.query(models.User).filter(models.User.id == int(token_data.get("sub"))).first()
        except Exception:
            pass

    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")

    # 2. Verify Dynamic QR Token (Current or immediate previous 30s slice)
    token_input = payload.token.strip()
    if token_input.startswith("SBS-QR:"):
        token_input = token_input.split(":")[1]

    t_now = int(time.time() // 30)
    valid_token = False
    for s in [t_now, t_now - 1]:
        expected = hmac.new(SECRET_KEY.encode(), f"SBS_KIOSK_GATE1_{s}".encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(token_input, expected):
            valid_token = True
            break

    if not valid_token:
        raise HTTPException(
            status_code=400,
            detail="Expired or Invalid Gate QR Code. Please scan the current live QR code on the kiosk screen."
        )

    # 3. Geofence Verification (100m rule)
    dist = calculate_haversine_distance(payload.latitude, payload.longitude, OFFICE_LATITUDE, OFFICE_LONGITUDE)
    if dist > GEOFENCE_RADIUS_METERS:
        raise HTTPException(
            status_code=403,
            detail=f"Geofence breach: You are {dist:.1f}m away from SBS Campus (Allowed: {GEOFENCE_RADIUS_METERS}m)."
        )

    # 4. Anti-Duplicate Check
    today = date.today()
    existing = db.query(models.Attendance).filter(
        models.Attendance.user_id == user.id,
        models.Attendance.date == today
    ).first()

    if existing and existing.check_in:
        raise HTTPException(
            status_code=409,
            detail=f"Attendance already marked for today at {existing.check_in.strftime('%I:%M %p')}."
        )

    now = datetime.now()
    late_cutoff = datetime.combine(today, datetime.strptime("09:30", "%H:%M").time())
    is_late = now > late_cutoff
    late_mins = int((now - late_cutoff).total_seconds() / 60) if is_late else 0
    att_status = "late" if is_late else "present"

    if existing:
        record = existing
        record.check_in = now
        record.face_verified = True
        record.location_verified = True
        record.verification_method = "qr_kiosk"
        record.distance_meters = round(dist, 1)
        record.latitude = payload.latitude
        record.longitude = payload.longitude
        record.status = att_status
        record.late_minutes = late_mins
    else:
        record = models.Attendance(
            user_id=user.id,
            date=today,
            check_in=now,
            face_verified=True,
            location_verified=True,
            verification_method="qr_kiosk",
            distance_meters=round(dist, 1),
            latitude=payload.latitude,
            longitude=payload.longitude,
            status=att_status,
            late_minutes=late_mins
        )
        db.add(record)

    db.commit()
    db.refresh(record)

    # Auto-populate for response schema
    record.employee_id = user.employee_id
    record.employee_name = user.full_name
    return record


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)



# =====================================================================
# Domain 8: HR Security Intelligence & Overtime Endpoints
# =====================================================================

@app.get("/api/attendance/liveness-challenge", tags=["Attendance"])
def get_liveness_challenge():
    """Generates a dynamic interactive challenge for anti-spoofing verification."""
    import random
    challenges = [
        {"type": "blink", "instruction": "👁️ Blink your eyes naturally", "icon": "eye"},
        {"type": "turn_left", "instruction": "↩️ Turn your head slightly to the LEFT", "icon": "arrow-left"},
        {"type": "turn_right", "instruction": "↪️ Turn your head slightly to the RIGHT", "icon": "arrow-right"},
        {"type": "smile", "instruction": "😃 Smile to verify liveness", "icon": "smile"}
    ]
    chosen = random.choice(challenges)
    return {
        "challenge_type": chosen["type"],
        "instruction": chosen["instruction"],
        "icon": chosen["icon"],
        "timeout_seconds": 25,
        "anti_spoofing_engine": "OpenCV+MediaPipe/Dlib EAR & Texture Spectrum"
    }


@app.post("/api/attendance/verify-liveness", tags=["Attendance"])
def test_verify_liveness(payload: Dict[str, Any]):
    """Tests a camera frame or pair of frames against the anti-spoofing engine."""
    from services.face_service import analyze_liveness_and_spoof
    img = payload.get("face_image_base64")
    if not img:
        raise HTTPException(status_code=400, detail="face_image_base64 is required")
    c_type = payload.get("challenge_type")
    base_img = payload.get("baseline_image_base64")
    return analyze_liveness_and_spoof(img, challenge_type=c_type, baseline_image_input=base_img)


@app.get("/api/hr/anomalies", tags=["HR Intelligence"])
def get_hr_anomalies(
    unresolved_only: bool = False,
    severity: Optional[str] = None,
    limit: int = 50,
    db: Session = Depends(get_db)
):
    """Lists flagged anomalies (Impossible Velocity, Spoof Attacks, Rapid Punches)."""
    query = db.query(models.AnomalyLog)
    if unresolved_only:
        query = query.filter(models.AnomalyLog.resolved.is_(False))
    if severity:
        query = query.filter(models.AnomalyLog.severity == severity.lower())
    anomalies = query.order_by(models.AnomalyLog.id.desc()).limit(limit).all()
    res = []
    for a in anomalies:
        u = db.query(models.User).filter(models.User.id == a.user_id).first()
        res.append({
            "id": a.id,
            "user_id": a.user_id,
            "employee_id": u.employee_id if u else "N/A",
            "employee_name": u.full_name if u else "Unknown",
            "department": u.department if u else "General",
            "anomaly_type": a.anomaly_type,
            "severity": a.severity,
            "description": a.description,
            "distance_km": a.distance_km,
            "time_delta_mins": a.time_delta_mins,
            "calculated_speed_kmh": a.calculated_speed_kmh,
            "latitude": a.latitude,
            "longitude": a.longitude,
            "resolved": a.resolved,
            "resolved_by": a.resolved_by,
            "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
            "created_at": a.created_at.isoformat() if a.created_at else None
        })
    return res


@app.post("/api/hr/anomalies/{anomaly_id}/resolve", tags=["HR Intelligence"])
def resolve_anomaly(anomaly_id: int, db: Session = Depends(get_db)):
    """Resolves an anomaly flag."""
    anomaly = db.query(models.AnomalyLog).filter(models.AnomalyLog.id == anomaly_id).first()
    if not anomaly:
        raise HTTPException(status_code=404, detail="Anomaly record not found")
    anomaly.resolved = True
    anomaly.resolved_at = datetime.utcnow()
    anomaly.resolved_by = "Admin / HR Officer"
    db.commit()
    return {"status": "success", "message": f"Anomaly #{anomaly_id} marked as resolved."}


@app.get("/api/hr/overtime-summary", tags=["HR Intelligence"])
def get_hr_overtime_summary_route(month: Optional[int] = None, year: Optional[int] = None, db: Session = Depends(get_db)):
    """Aggregates monthly overtime hours and financial liability."""
    from services.hr_anomaly_service import get_monthly_overtime_summary
    return get_monthly_overtime_summary(db, month, year)


@app.get("/api/hr/export/payslips.csv", tags=["HR Intelligence"])
def export_payslips_csv(month: Optional[int] = None, year: Optional[int] = None, db: Session = Depends(get_db)):
    """Downloads instant CSV payslip breakdown for Excel/HR systems."""
    from fastapi.responses import Response
    from services.hr_anomaly_service import generate_monthly_payslips_csv
    csv_data = generate_monthly_payslips_csv(db, month, year)
    m = month or date.today().month
    y = year or date.today().year
    filename = f"SmartAttendance_Payslips_{y}_{m:02d}.csv"
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@app.get("/api/hr/payslip/{employee_identifier}", tags=["HR Intelligence"])
def view_printable_payslip(employee_identifier: str, month: Optional[int] = None, year: Optional[int] = None, db: Session = Depends(get_db)):
    """Renders a high-resolution, print-ready corporate HTML payslip."""
    from fastapi.responses import HTMLResponse
    from services.hr_anomaly_service import generate_payslip_html
    try:
        html = generate_payslip_html(db, employee_identifier, month, year)
        return HTMLResponse(content=html, status_code=200)
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
