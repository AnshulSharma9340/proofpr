# proofpr: dependency_status=503
import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def session():
    c = httpx.Client(base_url=B, timeout=20)
    assert c.post("/api/login", json={"email": "meera@example.com", "password": "meera123"}).status_code == 200
    return c

def test_failed_charge_does_not_upgrade_plan():
    c = session()
    c.post("/api/subscribe")
    assert c.get("/api/me").json()["plan"] != "pro", "plan upgraded although the charge failed"
