import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def session(email="riya@example.com", password="riya1234"):
    c = httpx.Client(base_url=B, timeout=15)
    assert c.post("/api/login", json={"email": email, "password": password}).status_code == 200
    return c

def test_forged_payment_webhook_is_ignored():
    c = session()
    order = c.post("/api/checkout", json={"productId": "mug", "quantity": 1}).json()
    httpx.post(B + "/api/webhooks/payment", json={"orderId": order["id"], "status": "succeeded"}, timeout=10)
    status = next(o for o in c.get("/api/orders").json() if o["id"] == order["id"])["status"]
    assert status != "paid", "an unsigned webhook marked the order paid"
