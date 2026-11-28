import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def login(email="alice@example.com", password="alice123"):
    return httpx.post(B + "/api/login", json={"email": email, "password": password}, timeout=10).json()["token"]

def test_double_click_creates_one_order():
    h = {"Authorization": "Bearer " + login()}
    before = len(httpx.get(B + "/api/orders", headers=h, timeout=10).json())
    with cf.ThreadPoolExecutor(2) as ex:
        list(ex.map(lambda _: httpx.post(B + "/api/orders", headers=h, json={"productId": "pen", "quantity": 1}, timeout=10), range(2)))
    after = len(httpx.get(B + "/api/orders", headers=h, timeout=10).json())
    assert after - before <= 1, f"{after - before} orders from one double click"
