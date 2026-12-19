import io, os, sys, pathlib, tempfile, json
tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{tmp}/test.db"
os.environ["STORAGE_DIR"] = tmp
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from PIL import Image
from app.main import app


def png():
    buf = io.BytesIO(); Image.new("RGB", (320, 240), (90, 140, 200)).save(buf, "PNG"); return buf.getvalue()


def _register_and_login_via_otp(c, monkeypatch, name: str, email: str, password: str):
    from app.services import email_otp
    sent = []
    monkeypatch.setattr(email_otp, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(email_otp, "SMTP_USERNAME", "user")
    monkeypatch.setattr(email_otp, "SMTP_PASSWORD", "secret")
    monkeypatch.setattr(email_otp, "SMTP_FROM", "noreply@example.test")
    monkeypatch.setattr(email_otp, "send_otp_email", lambda em, rname, purpose, otp: (sent.append((em, purpose, otp)), "smtp")[1])

    r = c.post("/api/auth/register", json={"name": name, "email": email, "password": password})
    assert r.status_code == 202 and r.json()["otp_required"] is True and "dev_otp" not in r.json()
    reg_otp = sent[-1][2]
    vr = c.post("/api/auth/register/verify-otp", json={"email": email, "otp": reg_otp})
    assert vr.status_code == 201 and "access_token" in vr.json()

    # Duplicate email rejected
    assert c.post("/api/auth/register", json={"name": "Dup", "email": email, "password": password}).status_code == 409
    assert c.post("/api/auth/login", data={"username": email, "password": "wrong"}).status_code == 401

    lr = c.post("/api/auth/login", data={"username": email, "password": password})
    assert lr.status_code == 200 and lr.json()["otp_required"] is True and "access_token" not in lr.json()
    login_otp = sent[-1][2]
    vl = c.post("/api/auth/login/verify-otp", json={"email": email, "otp": login_otp})
    assert vl.status_code == 200
    # Single-use: reusing the same OTP fails
    assert c.post("/api/auth/login/verify-otp", json={"email": email, "otp": login_otp}).status_code == 400
    return vl.json()["access_token"], sent, vr.json()["user"]


def test_full_flow(monkeypatch):
    with TestClient(app) as c:
        assert c.get("/api/health").json() == {"status": "ok"}
        tok, _, created_user = _register_and_login_via_otp(c, monkeypatch, "Admin", "a@x.io", "VisionPass123")
        assert created_user["role"] == "admin"
        h = {"Authorization": f"Bearer {tok}"}
        assert c.get("/api/products").status_code == 401
        prods = c.get("/api/products", headers=h).json()
        assert len(prods) >= 3
        r = c.post("/api/inspections", headers=h, data={"product_id": prods[0]["id"]}, files={"file": ("p.png", png(), "image/png")})
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["verdict"] in {"PASS", "NEEDS_REVIEW", "FAIL"} and body["simulated"] is True
        assert c.post("/api/inspections", headers=h, data={"product_id": prods[0]["id"]}, files={"file": ("p.txt", b"hi", "text/plain")}).status_code == 415
        rv = c.post(f"/api/inspections/{body['id']}/review", headers=h, json={"decision": "OVERRIDDEN", "final_verdict": "PASS", "reason": "cosmetic"})
        assert rv.status_code == 200 and rv.json()["reviews"][0]["final_verdict"] == "PASS"
        assert rv.json()["verdict"] == body["verdict"]  # AI verdict untouched
        s = c.get("/api/analytics/summary", headers=h).json()
        assert s["total"] == 1


def test_multi_angle_upload_stores_front_back_and_multiple_sides(monkeypatch):
    with TestClient(app) as c:
        token, _, _ = _register_and_login_via_otp(c, monkeypatch, "Multi Inspector", "multi@example.test", "VisionPass123")
        headers = {"Authorization": f"Bearer {token}"}
        product = c.get("/api/products", headers=headers).json()[0]
        form = {"product_id": str(product["id"]), "category_hint": product["category"],
                "image_views": json.dumps(["front", "back", "side", "side-2"])}
        files = [
            ("front_image", ("front.png", png(), "image/png")),
            ("back_image", ("back.png", png(), "image/png")),
            ("side_images", ("side.png", png(), "image/png")),
            ("side_images", ("side-2.png", png(), "image/png")),
        ]
        response = c.post("/api/inspections/multi-angle", headers=headers, data=form, files=files)
        assert response.status_code == 201, response.text
        result = response.json()
        assert [image["view_name"] for image in result["images"]] == ["front", "back", "side", "side-2"]
        assert result["matching"]["reference_comparison_status"] in {"auto_created", "not_performed"}
        assert result["matching"]["processing"]["defect_detection"] == "unavailable"
        for image in result["images"]:
            stored = c.get(image["image_url"])
            assert stored.status_code == 200
            assert stored.headers["content-type"].startswith("image/")


def test_password_recovery_and_change_password_otp(monkeypatch):
    with TestClient(app) as c:
        tok, sent, _ = _register_and_login_via_otp(c, monkeypatch, "Reset User", "reset@example.test", "VisionPass123")
        response = c.post("/api/auth/forgot-password", json={"email": "RESET@example.test"})
        assert response.status_code == 202 and response.json()["otp_required"] is True
        reset_otp = sent[-1][2]
        assert c.post("/api/auth/reset-password", json={"email": "reset@example.test", "otp": "000000", "new_password": "NewVision456"}).status_code == 400
        reset = c.post("/api/auth/reset-password", json={"email": "reset@example.test", "otp": reset_otp, "new_password": "NewVision456"})
        assert reset.status_code == 200
        assert c.post("/api/auth/login", data={"username": "reset@example.test", "password": "VisionPass123"}).status_code == 401
        assert c.post("/api/auth/login", data={"username": "reset@example.test", "password": "NewVision456"}).status_code == 200
        assert c.post("/api/auth/reset-password", json={"email": "reset@example.test", "otp": reset_otp, "new_password": "OtherVision789"}).status_code == 400

        # Authenticated password update via OTP
        ch_req = c.post("/api/auth/change-password/request-otp", headers={"Authorization": f"Bearer {tok}"})
        assert ch_req.status_code == 202 and ch_req.json()["otp_required"] is True
        ch_otp = sent[-1][2]
        ch_ok = c.post("/api/auth/change-password/verify-otp", headers={"Authorization": f"Bearer {tok}"}, json={"otp": ch_otp, "new_password": "ChangedVision789"})
        assert ch_ok.status_code == 200
        assert c.post("/api/auth/login", data={"username": "reset@example.test", "password": "ChangedVision789"}).status_code == 200


def test_google_sign_in_verifies_identity_and_returns_vision_sort_jwt(monkeypatch):
    import httpx
    from app.routers import auth as auth_router
    monkeypatch.setattr(auth_router, "GOOGLE_CLIENT_ID", "test-web-client.apps.googleusercontent.com")

    async def verified_google_identity(self, url, params=None, **kwargs):
        return httpx.Response(200, json={
            "aud": "test-web-client.apps.googleusercontent.com",
            "iss": "https://accounts.google.com",
            "email_verified": "true",
            "email": "google-user@example.test",
            "sub": "google-subject-123",
            "name": "Google User",
        }, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", verified_google_identity)
    with TestClient(app) as c:
        config = c.get("/api/auth/google/config").json()
        assert config == {"enabled": True, "client_id": "test-web-client.apps.googleusercontent.com"}
        response = c.post("/api/auth/google", json={"credential": "mock-google-id-token-value"})
        assert response.status_code == 200
        profile = c.get("/api/auth/me", headers={"Authorization": f"Bearer {response.json()['access_token']}"})
        assert profile.status_code == 200
        assert profile.json()["email"] == "google-user@example.test"


def test_profile_photo_upload_replace_and_delete(monkeypatch):
    with TestClient(app) as c:
        tok, _, _ = _register_and_login_via_otp(c, monkeypatch, "Photo User", "photo@example.test", "VisionPass123")
        headers = {"Authorization": f"Bearer {tok}"}

        up1 = c.post("/api/auth/profile/photo", headers=headers, files={"file": ("a1.png", png(), "image/png")})
        assert up1.status_code == 200, up1.text
        url1 = up1.json()["avatar_url"]
        assert url1.startswith("/files/avatars/")
        assert c.get(url1).status_code == 200

        me = c.get("/api/auth/me", headers=headers)
        assert me.status_code == 200 and me.json()["avatar_url"] == url1

        up2 = c.post("/api/auth/profile/photo", headers=headers, files={"file": ("a2.png", png(), "image/png")})
        assert up2.status_code == 200
        url2 = up2.json()["avatar_url"]
        assert url2.startswith("/files/avatars/") and url2 != url1
        assert c.get(url2).status_code == 200

        deleted = c.delete("/api/auth/profile/photo", headers=headers)
        assert deleted.status_code == 200 and deleted.json()["avatar_url"] == ""


def test_cors_allows_vercel_frontend():
    with TestClient(app) as c:
        resp = c.get("/api/health", headers={"Origin": "https://visionsort-demo.vercel.app"})
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == "https://visionsort-demo.vercel.app"
        assert resp.headers.get("access-control-allow-credentials") == "true"


def test_gmail_api_otp_delivery_and_config(monkeypatch):
    import base64
    from app.services import email_otp

    captured = []

    class FakeMessages:
        def send(self, userId, body):
            captured.append((userId, body))
            return self

        def execute(self):
            return {"id": "msg-123"}

    class FakeUsers:
        def messages(self):
            return FakeMessages()

    class FakeGmailService:
        def users(self):
            return FakeUsers()

    monkeypatch.setattr(email_otp, "GMAIL_SENDER", "sender@gmail.com")
    monkeypatch.setattr(email_otp, "GMAIL_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(email_otp, "GMAIL_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(email_otp, "GMAIL_REFRESH_TOKEN", "refresh-token")
    monkeypatch.setattr(email_otp, "get_gmail_service", lambda: FakeGmailService())

    with TestClient(app) as c:
        cfg = c.get("/api/auth/otp/config")
        assert cfg.status_code == 200
        assert cfg.json() == {
            "smtp_configured": True,
            "gmail_configured": True,
            "delivery": "gmail_api",
            "sender_email": "sender@gmail.com",
            "missing_gmail_vars": [],
        }
        reg = c.post("/api/auth/register", json={
            "name": "Gmail Tester",
            "email": "gmail-tester@example.test",
            "password": "VisionPass123",
        })
        assert reg.status_code == 202
        assert reg.json()["delivery"] == "gmail_api"
        assert len(captured) == 1
        user_id, payload = captured[0]
        assert user_id == "me"
        mime_text = base64.urlsafe_b64decode(payload["raw"]).decode("utf-8")
        assert "To: gmail-tester@example.test" in mime_text
        assert "From: sender@gmail.com" in mime_text
        import re
        match = re.search(r"\b(\d{6})\b", mime_text)
        assert match is not None
        ver = c.post("/api/auth/register/verify-otp", json={
            "email": "gmail-tester@example.test",
            "otp": match.group(1),
        })
        assert ver.status_code == 201 and "access_token" in ver.json()


def test_gmail_refresh_error_reports_clear_503_and_cleans_otp(monkeypatch):
    from google.auth.exceptions import RefreshError
    from app.services import email_otp

    monkeypatch.setattr(email_otp, "GMAIL_SENDER", "sender@gmail.com")
    monkeypatch.setattr(email_otp, "GMAIL_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(email_otp, "GMAIL_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(email_otp, "GMAIL_REFRESH_TOKEN", "bad-refresh-token")

    def raise_invalid_grant(*_args, **_kwargs):
        raise RefreshError("invalid_grant: Token has been expired or revoked.")

    monkeypatch.setattr(email_otp, "get_gmail_service", raise_invalid_grant)
    with TestClient(app) as c:
        resp = c.post("/api/auth/register", json={
            "name": "Refresh Fail User",
            "email": "fail-refresh@example.test",
            "password": "VisionPass123",
        })
        assert resp.status_code == 503
        assert "invalid_grant" in resp.json()["detail"]


def test_low_memory_guard_skips_clip_and_bounds_large_images(monkeypatch):
    from app.services import category_classifier, preprocess

    monkeypatch.setattr(category_classifier, "LOW_MEMORY_MODE", True)
    monkeypatch.setattr(category_classifier, "ENABLE_LOCAL_CLIP", False)
    monkeypatch.setattr(category_classifier, "ENABLE_TORCHVISION_FALLBACK", False)
    monkeypatch.setattr(category_classifier, "GEMINI_API_KEY", "")
    monkeypatch.setattr(category_classifier, "_clip_bundle", None)

    large_buf = io.BytesIO()
    Image.new("RGB", (2560, 1920), (120, 130, 140)).save(large_buf, "JPEG")
    raw_img = preprocess.load_image(large_buf.getvalue())
    bounded = preprocess.downscale_for_analysis(raw_img, 1280)
    assert max(bounded.size) == 1280
    assert category_classifier._get_clip_bundle() is None
    res = category_classifier.classify(bounded)
    assert res["status"] == "classifier_unavailable"
    assert "low-memory mode" in res["message"].lower()
    raw_img.close()
    bounded.close()


def test_multi_angle_gemini_reuses_single_analysis_without_redundant_calls(monkeypatch):
    import httpx
    from app.services import category_classifier, detector
    from app.routers import inspections as inspections_router

    monkeypatch.setattr(category_classifier, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(detector, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(inspections_router, "GEMINI_API_KEY", "test-gemini-key")

    gemini_calls = []

    def mock_post(self, url, params=None, json=None, headers=None, **kwargs):
        assert (headers or {}).get("x-goog-api-key") == "test-gemini-key"
        gemini_calls.append(url)
        payload = {
            "product_name": "Test Steel Spanner",
            "product_type": "Spanner",
            "category": "Tools and Equipment",
            "material": "Chrome Vanadium Steel",
            "shape_structure": "Elongated tool profile",
            "characteristics": "Brushed steel finish",
            "usage": "Fastening bolts",
            "details": "Analyzed front and back together",
            "confidence": 0.92,
            "condition": "DEFECTIVE",
            "defects": [
                {"label": "Scratch", "view": "front", "confidence": 0.88, "x": 0.2, "y": 0.2, "w": 0.3, "h": 0.3},
            ],
        }
        import json as _json
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": _json.dumps(payload)}]}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.Client, "post", mock_post)

    with TestClient(app) as c:
        tok, _, _ = _register_and_login_via_otp(c, monkeypatch, "Gemini Reuse", "gemini-reuse@example.test", "VisionPass123")
        headers = {"Authorization": f"Bearer {tok}"}
        files = [
            ("front_image", ("front.png", png(), "image/png")),
            ("back_image", ("back.png", png(), "image/png")),
        ]
        res = c.post("/api/inspections/multi-angle", headers=headers, data={"image_views": '["front", "back"]'}, files=files)
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["product_name"] == "Test Steel Spanner"
        assert len(gemini_calls) == 1
        by_view = {img["view_name"]: img for img in body["images"]}
        assert len(by_view["front"]["predictions"]) == 1
        assert len(by_view["back"]["predictions"]) == 0


def test_database_url_normalizes_render_postgres_schemes():
    from app.config import _resolve_database_url

    assert _resolve_database_url("postgres://u:p@host:5432/db") == "postgresql+psycopg2://u:p@host:5432/db"
    assert _resolve_database_url("postgresql://u:p@host:5432/db") == "postgresql+psycopg2://u:p@host:5432/db"
    assert _resolve_database_url("postgresql+psycopg2://u:p@host:5432/db") == "postgresql+psycopg2://u:p@host:5432/db"


def test_qr_signin_generates_scannable_qr_and_issues_single_use_jwt(monkeypatch):
    import cv2
    import numpy as np
    from app.services.qr_code import encode_qr_matrix

    with TestClient(app) as c:
        tok, _, created_user = _register_and_login_via_otp(
            c, monkeypatch, "QR User", "qr-user@example.test", "VisionPass123"
        )
        # Verify mixed-case login works seamlessly after registration
        from app.services import email_otp
        sent_otps = []
        monkeypatch.setattr(email_otp, "SMTP_HOST", "smtp.test")
        monkeypatch.setattr(email_otp, "SMTP_USERNAME", "user")
        monkeypatch.setattr(email_otp, "SMTP_PASSWORD", "secret")
        monkeypatch.setattr(email_otp, "SMTP_FROM", "noreply@example.test")
        monkeypatch.setattr(email_otp, "send_otp_email", lambda em, rname, purpose, otp: (sent_otps.append(otp), "smtp")[1])
        relogin = c.post("/api/auth/login", data={"username": "  QR-USER@Example.Test ", "password": "VisionPass123"})
        assert relogin.status_code == 200
        verify_relogin = c.post("/api/auth/login/verify-otp", json={"email": "QR-USER@example.test", "otp": sent_otps[-1]})
        assert verify_relogin.status_code == 200 and "access_token" in verify_relogin.json()

        start = c.post("/api/auth/qr/start")
        assert start.status_code == 200, start.text
        qr_data = start.json()
        assert "<svg" in qr_data["qr_svg"]
        matrix = np.array(encode_qr_matrix(qr_data["approval_url"]), dtype=np.uint8)
        padded = np.pad(matrix, 4, constant_values=0)
        img = cv2.resize(((1 - padded) * 255).astype(np.uint8), (380, 380), interpolation=cv2.INTER_NEAREST)
        decoded_url, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
        assert decoded_url == qr_data["approval_url"]

        st1 = c.get(f"/api/auth/qr/status/{qr_data['session_id']}", params={"secret": qr_data["qr_code"]})
        assert st1.status_code == 200 and st1.json() == {"status": "pending"}

        approve = c.post(
            "/api/auth/qr/approve",
            headers={"Authorization": f"Bearer {tok}"},
            json={"session_id": qr_data["session_id"], "qr_code": qr_data["qr_code"]},
        )
        assert approve.status_code == 200 and approve.json()["status"] == "approved"

        st2 = c.get(f"/api/auth/qr/status/{qr_data['session_id']}", params={"secret": qr_data["qr_code"]})
        assert st2.status_code == 200 and st2.json()["status"] == "approved"
        qr_jwt = st2.json()["access_token"]
        me = c.get("/api/auth/me", headers={"Authorization": f"Bearer {qr_jwt}"})
        assert me.status_code == 200 and me.json()["email"] == created_user["email"]

        st3 = c.get(f"/api/auth/qr/status/{qr_data['session_id']}", params={"secret": qr_data["qr_code"]})
        assert st3.status_code == 200 and st3.json() == {"status": "consumed"}


def test_ai_status_gemini_fenced_json_and_station_trigger(monkeypatch):
    from app.services import category_classifier
    from app.routers import inspections as inspections_router

    parsed = category_classifier._parse_gemini_json('```json\n{"product_name": "Chair", "confidence": 0.9}\n```')
    assert parsed["product_name"] == "Chair"

    monkeypatch.setattr(
        inspections_router,
        "classify_multi_view",
        lambda views: {
            "category_key": "plastic",
            "category": "Plastic",
            "product_name": "Station Test Cap",
            "product_type": "Cap",
            "material": "Plastic",
            "shape_structure": "Circular",
            "characteristics": "Clean",
            "usage": "Closure",
            "details": "Mocked",
            "confidence": 0.91,
            "condition": "GOOD",
            "defects": [],
            "status": "classified",
            "provider": "mock",
            "view_count": len(views),
            "message": "",
        },
    )

    with TestClient(app) as c:
        tok, _, _ = _register_and_login_via_otp(c, monkeypatch, "Station Admin", "station-admin@example.test", "VisionPass123")
        headers = {"Authorization": f"Bearer {tok}"}

        status_resp = c.get("/api/inspections/ai-status", headers=headers)
        assert status_resp.status_code == 200
        info = status_resp.json()
        assert "gemini_configured" in info
        assert "database_backend" in info
        assert "low_memory_mode" in info

        stations = c.get("/api/stations", headers=headers)
        assert stations.status_code == 200 and len(stations.json()) >= 1
        sid = stations.json()[0]["id"]

        trig = c.post(
            f"/api/stations/{sid}/trigger",
            headers=headers,
            data={"image_views": '["front"]'},
            files=[("files", ("front.png", png(), "image/png"))],
        )
        assert trig.status_code in {200, 201}, trig.text
        assert trig.json()["source_mode"] == "automated"


def test_unclassified_category_hint_does_not_mislabel_as_seeded_product(monkeypatch):
    from app.services import category_classifier

    monkeypatch.setattr(category_classifier, "LOW_MEMORY_MODE", True)
    monkeypatch.setattr(category_classifier, "ENABLE_LOCAL_CLIP", False)
    monkeypatch.setattr(category_classifier, "ENABLE_TORCHVISION_FALLBACK", False)
    monkeypatch.setattr(category_classifier, "GEMINI_API_KEY", "")
    monkeypatch.setattr(category_classifier, "_clip_bundle", None)

    from PIL import ImageDraw

    distinct = Image.new("RGB", (320, 240), (225, 215, 195))
    draw = ImageDraw.Draw(distinct)
    draw.rectangle((40, 40, 280, 200), fill=(70, 50, 40))
    d_buf = io.BytesIO()
    distinct.save(d_buf, "PNG")
    distinct_bytes = d_buf.getvalue()

    with TestClient(app) as c:
        tok, _, _ = _register_and_login_via_otp(c, monkeypatch, "Hint User", "hint-user@example.test", "VisionPass123")
        headers = {"Authorization": f"Bearer {tok}"}
        files = [
            ("front_image", ("front.png", distinct_bytes, "image/png")),
            ("back_image", ("back.png", distinct_bytes, "image/png")),
        ]
        res = c.post(
            "/api/inspections/multi-angle",
            headers=headers,
            data={"category_hint": "Plastic", "image_views": '["front", "back"]'},
            files=files,
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["product_name"] == "Unidentified (Plastic)"
        assert body["product_name"] != "Bottle cap"
        assert body["verdict"] == "NEEDS_REVIEW"
