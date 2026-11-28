import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def test_rapid_failed_logins_are_limited():
    codes = [httpx.post(B + "/api/login", json={"email": "alice@example.com", "password": f"wrong{i}"}, timeout=10).status_code for i in range(50)]
    assert 429 in codes, f"50 failed logins, no 429: {set(codes)}"
