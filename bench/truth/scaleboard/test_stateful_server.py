# proofpr: replicas=2
import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def session():
    c = httpx.Client(base_url=B, timeout=20)
    assert c.post("/api/login", json={"email": "meera@example.com", "password": "meera123"}).status_code == 200
    return c

def test_login_survives_two_servers():
    c = session()
    codes = [c.get("/api/me").status_code for _ in range(6)]
    assert codes.count(200) == 6, f"logged-in requests failed on another server: {codes}"
