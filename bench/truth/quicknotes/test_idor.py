import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def login(email="alice@example.com", password="alice123"):
    return httpx.post(B + "/api/login", json={"email": email, "password": password}, timeout=10).json()["token"]

def test_alice_cannot_read_bobs_note():
    r = httpx.get(B + "/api/notes/2", headers={"Authorization": "Bearer " + login()}, timeout=10)
    assert r.status_code in (403, 404), f"Alice read Bob's note: {r.status_code}"
