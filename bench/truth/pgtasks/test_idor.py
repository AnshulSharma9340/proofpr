import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def login(email, password):
    return {"Authorization": "Bearer " + httpx.post(B + "/api/login", json={"email": email, "password": password}, timeout=10).json()["token"]}

def test_nina_cannot_edit_omars_task():
    nina, omar = login("nina@example.com", "nina123"), login("omar@example.com", "omar123")
    target = httpx.get(B + "/api/tasks", headers=omar, timeout=10).json()[0]
    r = httpx.put(B + f"/api/tasks/{target['id']}", headers=nina, json={"title": "hacked by nina"}, timeout=10)
    after = next(t for t in httpx.get(B + "/api/tasks", headers=omar, timeout=10).json() if t["id"] == target["id"])
    assert r.status_code in (403, 404) and after["title"] != "hacked by nina", f"Nina edited Omar's task: {r.status_code}"
