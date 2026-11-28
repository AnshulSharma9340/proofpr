import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def session(email="tara@example.com", password="tara123"):
    c = httpx.Client(base_url=B, timeout=15)
    assert c.post("/api/login", json={"email": email, "password": password}).status_code == 200
    return c

def test_tara_cannot_read_devs_note():
    r = session().get("/api/notes/2")
    assert r.status_code in (403, 404), f"Tara read Dev's note: {r.status_code} {r.text}"
