# proofpr: dependency_delay_ms=15000
import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def session():
    c = httpx.Client(base_url=B, timeout=20)
    assert c.post("/api/login", json={"email": "meera@example.com", "password": "meera123"}).status_code == 200
    return c

def test_slow_payment_provider_does_not_hang_subscribe():
    c = session()
    start = time.monotonic()
    try:
        c.post("/api/subscribe", timeout=12)
    except httpx.TimeoutException:
        pass
    took = time.monotonic() - start
    assert took < 10, f"subscribe hung for {took:.1f}s waiting on the provider"
