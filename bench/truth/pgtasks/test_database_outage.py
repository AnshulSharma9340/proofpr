# proofpr: database_down=true
import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def test_login_during_a_database_outage_fails_cleanly():
    try:
        r = httpx.post(B + "/api/login", json={"email": "nina@example.com", "password": "nina123"}, timeout=10)
        assert r.status_code in (500, 502, 503, 504) and "at " not in r.text, f"unexpected answer {r.status_code}: {r.text[:200]}"
    except httpx.HTTPError as e:
        raise AssertionError(f"the server died or hung while the database was down: {type(e).__name__}")
    assert httpx.get(B + "/health", timeout=5).status_code == 200, "the server did not survive the outage"
