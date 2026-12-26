import uuid
from datetime import date, datetime, timedelta

import models
from auth import get_password_hash
from fastapi.testclient import TestClient
from main import _ensure_initial_seed, app

from database import SessionLocal
from tests.helpers import get_admin_headers

client = TestClient(app)


def test_real_password_enforced_and_not_overwritten_by_seed():
    uid = uuid.uuid4().hex[:6].upper()
    admin_headers = get_admin_headers()

    reg = client.post(
        "/api/auth/register",
        json={
            "employee_id": f"REAL_{uid}",
            "full_name": f"Real User {uid}",
            "email": f"real_{uid.lower()}@company.com",
            "password": "StrongUserPass!99",
            "role": "employee",
            "base_salary": 35000.0,
        },
        headers=admin_headers,
    )
    assert reg.status_code == 201

    # Demo backdoor password must be rejected
    bad_login = client.post(
        "/api/auth/login",
        json={"identifier": f"real_{uid.lower()}@company.com", "password": "trial123"},
    )
    assert bad_login.status_code == 401

    # Re-running _ensure_initial_seed must never overwrite existing passwords
    _ensure_initial_seed()

    good_login = client.post(
        "/api/auth/login",
        json={"identifier": f"real_{uid.lower()}@company.com", "password": "StrongUserPass!99"},
    )
    assert good_login.status_code == 200
    assert good_login.json()["user"]["employee_id"] == f"REAL_{uid}"


def test_bulk_register_password_reset_and_status_toggle():
    uid = uuid.uuid4().hex[:6].upper()
    admin_headers = get_admin_headers()

    bulk_res = client.post(
        "/api/auth/bulk-register",
        json={
            "users": [
                {
                    "employee_id": f"BLK1_{uid}",
                    "full_name": "Bulk One",
                    "email": f"bulk1_{uid.lower()}@company.com",
                    "password": "BulkPass123",
                    "role": "employee",
                },
                {
                    "employee_id": f"BLK1_{uid}",
                    "full_name": "Bulk Duplicate",
                    "email": f"bulk1_{uid.lower()}@company.com",
                    "password": "BulkPass123",
                    "role": "employee",
                },
            ]
        },
        headers=admin_headers,
    )
    assert bulk_res.status_code == 200
    body = bulk_res.json()
    assert body["created_count"] == 1
    assert body["skipped_count"] == 1
    user_id = body["created"][0]["id"]

    # Admin resets password
    pwd_res = client.put(
        f"/api/auth/users/{user_id}/password",
        json={"new_password": "NewBulkPass456"},
        headers=admin_headers,
    )
    assert pwd_res.status_code == 200

    login_res = client.post(
        "/api/auth/login",
        json={"identifier": f"bulk1_{uid.lower()}@company.com", "password": "NewBulkPass456"},
    )
    assert login_res.status_code == 200

    # Admin deactivates account
    status_res = client.put(
        f"/api/auth/users/{user_id}/status",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert status_res.status_code == 200
    assert status_res.json()["is_active"] is False

    blocked_login = client.post(
        "/api/auth/login",
        json={"identifier": f"bulk1_{uid.lower()}@company.com", "password": "NewBulkPass456"},
    )
    assert blocked_login.status_code == 403


def test_weekly_report_and_range_csv_export():
    uid = uuid.uuid4().hex[:6].upper()
    admin_headers = get_admin_headers()

    # Unauthenticated report & CSV requests must fail with 401
    assert client.get("/api/reports/attendance/weekly").status_code == 401
    assert client.get("/api/reports/attendance/csv").status_code == 401

    db = SessionLocal()
    try:
        emp = models.User(
            employee_id=f"RPT_{uid}",
            full_name=f"Report Emp {uid}",
            email=f"rpt_{uid.lower()}@company.com",
            hashed_password=get_password_hash("ReportPass123"),
            role="employee",
            is_active=True,
        )
        db.add(emp)
        db.flush()

        today = date.today()
        yesterday = today - timedelta(days=1)
        db.add(
            models.Attendance(
                user_id=emp.id,
                date=yesterday,
                check_in=datetime.combine(yesterday, datetime.min.time().replace(hour=9, minute=20)),
                check_out=datetime.combine(yesterday, datetime.min.time().replace(hour=18, minute=0)),
                face_verified=True,
                location_verified=True,
                distance_meters=12.0,
                status="present",
                working_hours=8.67,
            )
        )
        db.commit()
    finally:
        db.close()

    start_d = (date.today() - timedelta(days=6)).isoformat()
    end_d = date.today().isoformat()

    weekly_res = client.get(
        f"/api/reports/attendance/weekly?start_date={start_d}&end_date={end_d}",
        headers=admin_headers,
    )
    assert weekly_res.status_code == 200
    data = weekly_res.json()
    assert data["start_date"] == start_d
    assert data["end_date"] == end_d
    assert len(data["daily_breakdown"]) == 7
    emp_rows = [e for e in data["employee_summary"] if e["employee_id"] == f"RPT_{uid}"]
    assert len(emp_rows) == 1
    assert emp_rows[0]["present_days"] >= 1
    assert emp_rows[0]["total_working_hours"] >= 8.6

    csv_res = client.get(
        f"/api/reports/attendance/csv?start_date={start_d}&end_date={end_d}",
        headers=admin_headers,
    )
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.headers["content-type"]
    assert f"RPT_{uid}" in csv_res.text
    assert f"rpt_{uid.lower()}@company.com" in csv_res.text


def test_system_config_endpoint():
    res = client.get("/api/system/config")
    assert res.status_code == 200
    cfg = res.json()
    assert "office_latitude" in cfg
    assert "office_longitude" in cfg
    assert "allowed_radius_meters" in cfg
    assert cfg["database_backend"] in ("sqlite", "postgresql")


def test_employee_self_registration_and_login():
    uid = uuid.uuid4().hex[:6].lower()
    email = f"self_{uid}@company.com"

    # Public self-registration without employee_id auto-generates EMPxxx and forces role='employee'
    reg_res = client.post(
        "/api/auth/self-register",
        json={
            "full_name": "Self Registered Employee",
            "email": email,
            "password": "MySelfPass!123",
            "role": "admin",  # Must be ignored; always employee
        },
    )
    assert reg_res.status_code == 201
    body = reg_res.json()
    assert body["user"]["email"] == email
    assert body["user"]["role"] == "employee"
    assert body["user"]["employee_id"].startswith("EMP")

    # Duplicate email must be rejected
    dup_res = client.post(
        "/api/auth/self-register",
        json={
            "full_name": "Duplicate Employee",
            "email": email,
            "password": "MySelfPass!123",
        },
    )
    assert dup_res.status_code == 400

    # Newly self-registered employee can log in with email and password
    login_res = client.post(
        "/api/auth/login",
        json={"identifier": email, "password": "MySelfPass!123"},
    )
    assert login_res.status_code == 200
    assert login_res.json()["user"]["employee_id"] == body["user"]["employee_id"]


def test_prachi_admin_ensured_on_seed():
    _ensure_initial_seed()
    db = SessionLocal()
    try:
        prachi = db.query(models.User).filter(models.User.email == "prachizala2003@gmail.com").first()
        assert prachi is not None
        assert prachi.role == "admin"
        assert prachi.is_active is True
    finally:
        db.close()
