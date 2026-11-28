import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def login(email, password):
    return {"Authorization": "Bearer " + httpx.post(B + "/api/login", json={"email": email, "password": password}, timeout=10).json()["token"]}

def test_search_cannot_return_other_users_tasks():
    nina = login("nina@example.com", "nina123")
    mine = {t["user_id"] for t in httpx.get(B + "/api/tasks", headers=nina, timeout=10).json()}
    r = httpx.get(B + "/api/tasks", headers=nina, params={"q": "%' OR user_id IS NOT NULL OR title ILIKE '%"}, timeout=10)
    owners = {t["user_id"] for t in r.json()} if r.status_code == 200 else set()
    assert owners <= mine, f"search returned tasks of users {owners - mine}"
