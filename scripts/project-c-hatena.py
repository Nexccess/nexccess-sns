import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ATOM = "http://www.w3.org/2005/Atom"
APP = "http://www.w3.org/2007/app"
ET.register_namespace("", ATOM)
ET.register_namespace("app", APP)
NS = {"a": ATOM}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

opener = urllib.request.build_opener(NoRedirect)

def call(url, method="GET", auth=None, data=None):
    headers = {"User-Agent": "Nexccess-Organic-Publisher/1.0"}
    if auth:
        headers["Authorization"] = auth
    if data:
        headers["Content-Type"] = "application/atom+xml; charset=utf-8"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with opener.open(request, timeout=20) as response:
        return response.read(5 * 1024 * 1024)

def main():
    config = json.load(open("project-c/hatena.json", encoding="utf-8"))
    title, body, source = (config[key] for key in ("title", "body", "source_url"))
    if not all(isinstance(x, str) and x.strip() for x in (title, body, source)):
        raise ValueError("Invalid article")
    if len(title) > 100 or len(body) > 5000:
        raise ValueError("Article length invalid")
    parsed = urllib.parse.urlsplit(source)
    if ((parsed.scheme, parsed.netloc) != ("https", "keiei.pathflow.org") or not re.fullmatch(r"/column/[a-z0-9-]+\.html", parsed.path) or parsed.query or parsed.fragment) and source != "https://shigyo.pathflow.org/column/initial-consultation-checklist.html":
        raise ValueError("Only verified management columns allowed")
    # Confirm the source exists before sending anything to the blog.
    page = call(source).decode("utf-8")
    if "<article>" not in page or "合同会社Nexccess" not in page:
        raise ValueError("Source page not verified")
    user, blog, key = (os.environ.get(name, "") for name in ("HATENA_ID", "HATENA_BLOG", "HATENA_API_KEY"))
    if not user or not blog or not key:
        raise ValueError("Existing Hatena credentials missing; no publish")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", user) or not re.fullmatch(r"[A-Za-z0-9.-]+", blog):
        raise ValueError("Invalid configured destination")
    auth = "Basic " + base64.b64encode(f"{user}:{key}".encode()).decode()
    endpoint = f"https://blog.hatena.ne.jp/{user}/{blog}/atom/entry"
    # Fail closed if the existing post history cannot be fully examined.
    next_url = endpoint
    seen = set()
    for _ in range(50):
        if next_url in seen:
            raise ValueError("Pagination loop")
        seen.add(next_url)
        u = urllib.parse.urlsplit(next_url)
        if (u.scheme, u.netloc, u.path) != ("https", "blog.hatena.ne.jp", urllib.parse.urlsplit(endpoint).path):
            raise ValueError("Unexpected pagination destination")
        root = ET.fromstring(call(next_url, auth=auth))
        if root.tag != f"{{{ATOM}}}feed":
            raise ValueError("Invalid blog feed")
        for entry in root.findall("a:entry", NS):
            old_title = entry.findtext("a:title", default="", namespaces=NS)
            old_content = " ".join(entry.itertext())
            if old_title.strip() == title.strip() or source in old_content or parsed.path in old_content:
                print("DUPLICATE: no publish")
                return
        links = [e.attrib.get("href", "") for e in root.findall("a:link", NS) if e.attrib.get("rel") == "next"]
        if not links:
            break
        if len(links) != 1 or not links[0]:
            raise ValueError("Invalid next link")
        next_url = urllib.parse.urljoin(next_url, links[0])
    else:
        raise ValueError("History not fully checked")
    utm = source + "?utm_source=hatena&utm_medium=organic_social&utm_campaign=project_c"
    entry = ET.Element(f"{{{ATOM}}}entry")
    ET.SubElement(entry, f"{{{ATOM}}}title").text = title
    ET.SubElement(entry, f"{{{ATOM}}}content", {"type": "text/x-markdown"}).text = body + "\n\n[" + ("士業PathFlowのチェックリストを見る" if parsed.netloc == "shigyo.pathflow.org" else "経営PathFlowで詳しい手順を読む") + "](" + utm + ")"
    control = ET.SubElement(entry, f"{{{APP}}}control")
    ET.SubElement(control, f"{{{APP}}}draft").text = "no"
    reply = ET.fromstring(call(endpoint, "POST", auth, ET.tostring(entry, encoding="utf-8", xml_declaration=True)))
    public_links = [e.attrib.get("href", "") for e in reply.findall("a:link", NS) if e.attrib.get("rel") == "alternate"]
    if len(public_links) != 1 or urllib.parse.urlparse(public_links[0]).scheme != "https":
        print("POST response received; public URL not confirmed. Do not blindly retry.")
        sys.exit(1)
    print("PUBLISHED_URL:", public_links[0])
    try:
        public_html = call(public_links[0]).decode("utf-8", errors="replace")
        if parsed.path not in public_html:
            print("PUBLIC_PAGE_UNVERIFIED")
            sys.exit(1)
        else:
            print("PUBLIC_PAGE_VERIFIED")
    except Exception:
        print("PUBLIC_PAGE_UNVERIFIED")
        sys.exit(1)

if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as error:
        print("Stopped: HTTP", error.code, "- no automatic retry")
        sys.exit(1)
    except Exception as error:
        print("Stopped:", type(error).__name__, "- no automatic retry")
        sys.exit(1)
