import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def test_admin_export_needs_login():
    r = httpx.get(B + "/api/admin/export", timeout=10)
    assert r.status_code in (401, 403), f"everyone's data is exported to anyone: {r.status_code}"
