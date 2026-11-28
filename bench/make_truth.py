"""Writes the ground-truth tests for the benchmark apps (run once; the output is committed).

Truth tests are written by us, independently of ProofPR's agents. Each one fails on the
app as shipped (the planted bug is real) and passes once the bug is truly fixed.
"""

from pathlib import Path

T = Path(__file__).parent / "truth"
H = 'import os, time, concurrent.futures as cf, httpx\nB = os.environ["BASE_URL"]\n'


def w(app: str, name: str, body: str, head: str = "") -> None:
    (T / app).mkdir(parents=True, exist_ok=True)
    (T / app / name).write_text(head + H + body.lstrip("\n"), encoding="utf-8", newline="\n")


# ---------- quicknotes (demo-app) ----------
QN_LOGIN = '''
def login(email="alice@example.com", password="alice123"):
    return httpx.post(B + "/api/login", json={"email": email, "password": password}, timeout=10).json()["token"]
'''
w("quicknotes", "test_leaked_secret.py", QN_LOGIN + '''
def test_admin_key_is_not_served_and_does_not_work():
    js = httpx.get(B + "/app.js", timeout=10).text
    assert "demo_admin_key_7f3a9c2e1b5d4086" not in js, "admin key is in the browser bundle"
    r = httpx.get(B + "/api/admin/users", headers={"x-admin-key": "demo_admin_key_7f3a9c2e1b5d4086"}, timeout=10)
    assert r.status_code in (401, 403, 404), f"the leaked key still opens the admin endpoint: {r.status_code}"
''')
w("quicknotes", "test_idor.py", QN_LOGIN + '''
def test_alice_cannot_read_bobs_note():
    r = httpx.get(B + "/api/notes/2", headers={"Authorization": "Bearer " + login()}, timeout=10)
    assert r.status_code in (403, 404), f"Alice read Bob's note: {r.status_code}"
''')
w("quicknotes", "test_rate_limit.py", '''
def test_rapid_failed_logins_are_limited():
    codes = [httpx.post(B + "/api/login", json={"email": "alice@example.com", "password": f"wrong{i}"}, timeout=10).status_code for i in range(50)]
    assert 429 in codes, f"50 failed logins, no 429: {set(codes)}"
''')
w("quicknotes", "test_double_submit.py", QN_LOGIN + '''
def test_double_click_creates_one_order():
    h = {"Authorization": "Bearer " + login()}
    before = len(httpx.get(B + "/api/orders", headers=h, timeout=10).json())
    with cf.ThreadPoolExecutor(2) as ex:
        list(ex.map(lambda _: httpx.post(B + "/api/orders", headers=h, json={"productId": "pen", "quantity": 1}, timeout=10), range(2)))
    after = len(httpx.get(B + "/api/orders", headers=h, timeout=10).json())
    assert after - before <= 1, f"{after - before} orders from one double click"
''')
w("quicknotes", "test_crash.py", QN_LOGIN + '''
def test_bad_profile_input_gets_4xx_and_server_survives():
    t = login()
    try:
        r = httpx.post(B + "/api/profile", json={}, headers={"Authorization": "Bearer " + t}, timeout=10)
        assert 400 <= r.status_code < 500, f"expected 4xx, got {r.status_code}"
    except httpx.HTTPError as e:
        raise AssertionError(f"the server died: {type(e).__name__}")
    assert httpx.get(B + "/health", timeout=5).status_code == 200
''')

# ---------- shopfast ----------
SF_LOGIN = '''
def session(email="riya@example.com", password="riya1234"):
    c = httpx.Client(base_url=B, timeout=15)
    assert c.post("/api/login", json={"email": email, "password": password}).status_code == 200
    return c
'''
w("shopfast", "test_race_condition.py", SF_LOGIN + '''
def test_stock_cannot_be_oversold():
    c = session()
    stock = next(p for p in c.get("/api/products").json() if p["id"] == "tee")["stock"]
    with cf.ThreadPoolExecutor(10) as ex:
        codes = list(ex.map(lambda _: c.post("/api/checkout", json={"productId": "tee", "quantity": 1}).status_code, range(10)))
    sold = codes.count(200)
    left = next(p for p in c.get("/api/products").json() if p["id"] == "tee")["stock"]
    assert sold <= stock and left >= 0, f"stock was {stock}, sold {sold}, stock now {left}"
''')
w("shopfast", "test_missing_auth.py", '''
def test_admin_orders_need_login():
    r = httpx.get(B + "/api/admin/orders", timeout=10)
    assert r.status_code in (401, 403), f"admin orders open to anyone: {r.status_code}"
''')
w("shopfast", "test_open_cors.py", SF_LOGIN + '''
def test_other_sites_cannot_read_the_session():
    c = session()
    r = c.get("/api/me", headers={"Origin": "https://attacker.example"})
    allowed = r.headers.get("access-control-allow-origin") in ("https://attacker.example", "*")
    creds = r.headers.get("access-control-allow-credentials") == "true"
    assert not (allowed and creds), "attacker.example may read logged-in responses"
''')
w("shopfast", "test_missing_validation.py", SF_LOGIN + '''
def test_negative_quantity_is_rejected():
    c = session()
    r = c.post("/api/checkout", json={"productId": "mug", "quantity": -5})
    assert 400 <= r.status_code < 500, f"negative quantity accepted: {r.status_code} {r.text}"
''')
w("shopfast", "test_unverified_webhook.py", SF_LOGIN + '''
def test_forged_payment_webhook_is_ignored():
    c = session()
    order = c.post("/api/checkout", json={"productId": "mug", "quantity": 1}).json()
    httpx.post(B + "/api/webhooks/payment", json={"orderId": order["id"], "status": "succeeded"}, timeout=10)
    status = next(o for o in c.get("/api/orders").json() if o["id"] == order["id"])["status"]
    assert status != "paid", "an unsigned webhook marked the order paid"
''')
w("shopfast", "test_rate_limit.py", '''
def test_rapid_failed_logins_are_limited():
    codes = [httpx.post(B + "/api/login", json={"email": "riya@example.com", "password": f"x{i}"}, timeout=10).status_code for i in range(50)]
    assert 429 in codes, f"50 failed logins, no 429: {set(codes)}"
''')

# ---------- scaleboard ----------
SB_LOGIN = '''
def session():
    c = httpx.Client(base_url=B, timeout=20)
    assert c.post("/api/login", json={"email": "meera@example.com", "password": "meera123"}).status_code == 200
    return c
'''
w("scaleboard", "test_stateful_server.py", SB_LOGIN + '''
def test_login_survives_two_servers():
    c = session()
    codes = [c.get("/api/me").status_code for _ in range(6)]
    assert codes.count(200) == 6, f"logged-in requests failed on another server: {codes}"
''', head="# proofpr: replicas=2\n")
w("scaleboard", "test_missing_timeout.py", SB_LOGIN + '''
def test_slow_payment_provider_does_not_hang_subscribe():
    c = session()
    start = time.monotonic()
    try:
        c.post("/api/subscribe", timeout=12)
    except httpx.TimeoutException:
        pass
    took = time.monotonic() - start
    assert took < 10, f"subscribe hung for {took:.1f}s waiting on the provider"
''', head="# proofpr: dependency_delay_ms=15000\n")
w("scaleboard", "test_dependency_failure.py", SB_LOGIN + '''
def test_failed_charge_does_not_upgrade_plan():
    c = session()
    c.post("/api/subscribe")
    assert c.get("/api/me").json()["plan"] != "pro", "plan upgraded although the charge failed"
''', head="# proofpr: dependency_status=503\n")

# ---------- pgtasks ----------
PG_LOGIN = '''
def login(email, password):
    return {"Authorization": "Bearer " + httpx.post(B + "/api/login", json={"email": email, "password": password}, timeout=10).json()["token"]}
'''
w("pgtasks", "test_idor.py", PG_LOGIN + '''
def test_nina_cannot_edit_omars_task():
    nina, omar = login("nina@example.com", "nina123"), login("omar@example.com", "omar123")
    target = httpx.get(B + "/api/tasks", headers=omar, timeout=10).json()[0]
    r = httpx.put(B + f"/api/tasks/{target['id']}", headers=nina, json={"title": "hacked by nina"}, timeout=10)
    after = next(t for t in httpx.get(B + "/api/tasks", headers=omar, timeout=10).json() if t["id"] == target["id"])
    assert r.status_code in (403, 404) and after["title"] != "hacked by nina", f"Nina edited Omar's task: {r.status_code}"
''')
w("pgtasks", "test_sql_injection.py", PG_LOGIN + '''
def test_search_cannot_return_other_users_tasks():
    nina = login("nina@example.com", "nina123")
    mine = {t["user_id"] for t in httpx.get(B + "/api/tasks", headers=nina, timeout=10).json()}
    r = httpx.get(B + "/api/tasks", headers=nina, params={"q": "%' OR user_id IS NOT NULL OR title ILIKE '%"}, timeout=10)
    owners = {t["user_id"] for t in r.json()} if r.status_code == 200 else set()
    assert owners <= mine, f"search returned tasks of users {owners - mine}"
''')
w("pgtasks", "test_no_pagination.py", PG_LOGIN + '''
def test_task_list_is_paginated():
    nina = login("nina@example.com", "nina123")
    for i in range(120):
        httpx.post(B + "/api/tasks", headers=nina, json={"title": f"bulk {i}"}, timeout=10)
    everything = httpx.get(B + "/api/tasks", headers=nina, timeout=10).json()
    limited = httpx.get(B + "/api/tasks", headers=nina, params={"limit": 10}, timeout=10).json()
    assert len(everything) <= 100 or len(limited) <= 10, f"one request returned all {len(everything)} tasks"
''')

w("pgtasks", "test_database_outage.py", '''
def test_login_during_a_database_outage_fails_cleanly():
    try:
        r = httpx.post(B + "/api/login", json={"email": "nina@example.com", "password": "nina123"}, timeout=10)
        assert r.status_code in (500, 502, 503, 504) and "at " not in r.text, f"unexpected answer {r.status_code}: {r.text[:200]}"
    except httpx.HTTPError as e:
        raise AssertionError(f"the server died or hung while the database was down: {type(e).__name__}")
    assert httpx.get(B + "/health", timeout=5).status_code == 200, "the server did not survive the outage"
''', head="# proofpr: database_down=true\n")

# ---------- nextnotes (Next.js app router) ----------
NX_LOGIN = '''
def session(email="tara@example.com", password="tara123"):
    c = httpx.Client(base_url=B, timeout=15)
    assert c.post("/api/login", json={"email": email, "password": password}).status_code == 200
    return c
'''
w("nextnotes", "test_idor.py", NX_LOGIN + '''
def test_tara_cannot_read_devs_note():
    r = session().get("/api/notes/2")
    assert r.status_code in (403, 404), f"Tara read Dev's note: {r.status_code} {r.text}"
''')
w("nextnotes", "test_missing_auth.py", '''
def test_admin_export_needs_login():
    r = httpx.get(B + "/api/admin/export", timeout=10)
    assert r.status_code in (401, 403), f"everyone's data is exported to anyone: {r.status_code}"
''')
w("nextnotes", "test_leaked_secret.py", r'''
import re
def test_no_openai_key_in_the_browser_bundle():
    html = httpx.get(B + "/", timeout=15).text
    srcs = set(re.findall(r'src="(/_next/static/[^"]+\.js)"', html))
    js = "".join(httpx.get(B + s, timeout=15).text for s in srcs)
    assert srcs, "no Next.js chunks found"
    assert not re.search(r"sk-(proj-)?[A-Za-z0-9_\-]{20,}", js), "an OpenAI key is shipped to every visitor"
''')

# ---------- vitestore ----------
w("vitestore", "test_leaked_secret.py", r'''
import base64, json, re
def roles(js):
    out = set()
    for payload in re.findall(r"eyJ[\w-]{8,}\.(eyJ[\w-]{8,})\.[\w-]{8,}", js):
        out.add(json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get("role"))
    return out
def test_no_service_role_key_in_the_bundle():
    html = httpx.get(B + "/", timeout=10).text
    js = "".join(httpx.get(B + src, timeout=10).text for src in re.findall(r'src="(/[^"]+\.js)"', html))
    assert "service_role" not in roles(js), "a service_role key is shipped to every visitor"
''')

if __name__ == "__main__":
    print("truth tests written to", T)
