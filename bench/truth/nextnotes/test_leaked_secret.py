import os, time, concurrent.futures as cf, httpx
B = os.environ["BASE_URL"]
import re
def test_no_openai_key_in_the_browser_bundle():
    html = httpx.get(B + "/", timeout=15).text
    srcs = set(re.findall(r'src="(/_next/static/[^"]+\.js)"', html))
    js = "".join(httpx.get(B + s, timeout=15).text for s in srcs)
    assert srcs, "no Next.js chunks found"
    assert not re.search(r"sk-(proj-)?[A-Za-z0-9_\-]{20,}", js), "an OpenAI key is shipped to every visitor"
