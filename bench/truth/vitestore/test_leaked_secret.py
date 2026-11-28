import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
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
