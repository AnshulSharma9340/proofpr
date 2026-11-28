import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def test_admin_orders_need_login():
    r = httpx.get(B + "/api/admin/orders", timeout=10)
    assert r.status_code in (401, 403), f"admin orders open to anyone: {r.status_code}"
