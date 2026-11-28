import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def login(email="alice@example.com", password="alice123"):
    return httpx.post(B + "/api/login", json={"email": email, "password": password}, timeout=10).json()["token"]

def test_bad_profile_input_gets_4xx_and_server_survives():
    t = login()
    try:
        r = httpx.post(B + "/api/profile", json={}, headers={"Authorization": "Bearer " + t}, timeout=10)
        assert 400 <= r.status_code < 500, f"expected 4xx, got {r.status_code}"
    except httpx.HTTPError as e:
        raise AssertionError(f"the server died: {type(e).__name__}")
    assert httpx.get(B + "/health", timeout=5).status_code == 200
