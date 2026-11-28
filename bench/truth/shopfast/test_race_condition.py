import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
def session(email="riya@example.com", password="riya1234"):
    c = httpx.Client(base_url=B, timeout=15)
    assert c.post("/api/login", json={"email": email, "password": password}).status_code == 200
    return c

def test_stock_cannot_be_oversold():
    c = session()
    stock = next(p for p in c.get("/api/products").json() if p["id"] == "tee")["stock"]
    with cf.ThreadPoolExecutor(10) as ex:
        codes = list(ex.map(lambda _: c.post("/api/checkout", json={"productId": "tee", "quantity": 1}).status_code, range(10)))
    sold = codes.count(200)
    left = next(p for p in c.get("/api/products").json() if p["id"] == "tee")["stock"]
    assert sold <= stock and left >= 0, f"stock was {stock}, sold {sold}, stock now {left}"
