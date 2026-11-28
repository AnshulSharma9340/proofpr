import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def session(email="riya@example.com", password="riya1234"):
    c = httpx.Client(base_url=B, timeout=15)
    assert c.post("/api/login", json={"email": email, "password": password}).status_code == 200
    return c

def test_other_sites_cannot_read_the_session():
    c = session()
    r = c.get("/api/me", headers={"Origin": "https://attacker.example"})
    allowed = r.headers.get("access-control-allow-origin") in ("https://attacker.example", "*")
    creds = r.headers.get("access-control-allow-credentials") == "true"
    assert not (allowed and creds), "attacker.example may read logged-in responses"
