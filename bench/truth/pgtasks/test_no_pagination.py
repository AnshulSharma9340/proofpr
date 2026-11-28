import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def login(email, password):
    return {"Authorization": "Bearer " + httpx.post(B + "/api/login", json={"email": email, "password": password}, timeout=10).json()["token"]}

def test_task_list_is_paginated():
    nina = login("nina@example.com", "nina123")
    for i in range(120):
        httpx.post(B + "/api/tasks", headers=nina, json={"title": f"bulk {i}"}, timeout=10)
    everything = httpx.get(B + "/api/tasks", headers=nina, timeout=10).json()
    limited = httpx.get(B + "/api/tasks", headers=nina, params={"limit": 10}, timeout=10).json()
    assert len(everything) <= 100 or len(limited) <= 10, f"one request returned all {len(everything)} tasks"
