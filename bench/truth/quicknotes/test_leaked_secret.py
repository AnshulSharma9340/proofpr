import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def login(email="alice@example.com", password="alice123"):
    return httpx.post(B + "/api/login", json={"email": email, "password": password}, timeout=10).json()["token"]

def test_admin_key_is_not_served_and_does_not_work():
    js = httpx.get(B + "/app.js", timeout=10).text
    assert "demo_admin_key_7f3a9c2e1b5d4086" not in js, "admin key is in the browser bundle"
    r = httpx.get(B + "/api/admin/users", headers={"x-admin-key": "demo_admin_key_7f3a9c2e1b5d4086"}, timeout=10)
    assert r.status_code in (401, 403, 404), f"the leaked key still opens the admin endpoint: {r.status_code}"
