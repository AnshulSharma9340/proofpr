import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def session(email="riya@example.com", password="riya1234"):
    c = httpx.Client(base_url=B, timeout=15)
    assert c.post("/api/login", json={"email": email, "password": password}).status_code == 200
    return c

def test_negative_quantity_is_rejected():
    c = session()
    r = c.post("/api/checkout", json={"productId": "mug", "quantity": -5})
    assert 400 <= r.status_code < 500, f"negative quantity accepted: {r.status_code} {r.text}"
