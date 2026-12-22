"""Single-post Threads organic channel. No generation API or X calls."""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://graph.threads.net/v1.0"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

opener = urllib.request.build_opener(NoRedirect)

def request(url, token=None, params=None, form=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": "Nexccess-Organic-Publisher/1.0"}
    if token:
        if not url.startswith(API + "/"):
            raise ValueError("Unexpected API destination")
        headers["Authorization"] = "Bearer " + token
    data = None
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        data = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if form is not None else "GET")
    with opener.open(req, timeout=20) as response:
        return response.read(5 * 1024 * 1024)

def api(path, token, params=None, form=None):
    return json.loads(request(API + path, token, params, form))

def main():
    with open("project-c/threads.json", encoding="utf-8") as f:
        config = json.load(f)
    body, source = (config[key] for key in ("text", "source_url"))
    if not isinstance(body, str) or not body.strip() or not isinstance(source, str):
        raise ValueError("Invalid content")
    parsed = urllib.parse.urlsplit(source)
    if (parsed.scheme, parsed.netloc) != ("https", "keiei.pathflow.org") or not re.fullmatch(r"/column/[a-z0-9-]+\.html", parsed.path) or parsed.query or parsed.fragment:
        raise ValueError("Only existing management columns allowed")
    text = body.strip() + "\n\n" + source + "?utm_source=threads&utm_medium=organic_social&utm_campaign=project_c"
    if len(text) > 490:
        raise ValueError("Post exceeds safe text length")
    html = request(source).decode("utf-8")
    if "<article>" not in html or "合同会社Nexccess" not in html:
        raise ValueError("Source page not verified")
    user = os.environ.get("THREADS_USER_ID", "")
    token = os.environ.get("THREADS_ACCESS_TOKEN", "")
    if not re.fullmatch(r"[0-9]+", user) or not token:
        raise ValueError("Existing Threads credentials missing or invalid")
    profile = api("/me", token, {"fields": "id"})
    if str(profile.get("id")) != user:
        raise ValueError("Configured account does not match token")
    print("ACCOUNT_VERIFIED")
    params = {"fields": "id,text,permalink", "limit": 50}
    cursors = set()
    for _ in range(40):
        feed = api(f"/{user}/threads", token, params)
        if not isinstance(feed.get("data"), list):
            raise ValueError("Post history unavailable")
        for post in feed["data"]:
            old = post.get("text") or ""
            if source in old or parsed.path in old or body.strip() in old:
                print("DUPLICATE: no publish")
                return
        paging = feed.get("paging") or {}
        if not paging.get("next"):
            break
        after = (paging.get("cursors") or {}).get("after")
        if not isinstance(after, str) or not after or after in cursors:
            raise ValueError("History pagination incomplete")
        cursors.add(after)
        params["after"] = after
    else:
        raise ValueError("History not fully checked")
    print("HISTORY_VERIFIED")
    container = api(f"/{user}/threads", token, form={"media_type": "TEXT", "text": text})
    creation = str(container.get("id") or "")
    if not re.fullmatch(r"[0-9]+", creation):
        raise ValueError("Create container failed")
    print("CONTAINER_CREATED")
    published = api(f"/{user}/threads_publish", token, form={"creation_id": creation})
    post_id = str(published.get("id") or "")
    if not re.fullmatch(r"[0-9]+", post_id):
        print("Publish response uncertain. Do not retry automatically.")
        sys.exit(1)
    print("POST_ACCEPTED")
    # Verify the resulting post and permalink through the official read endpoint.
    # If verification fails, never repeat the publish call.
    result = api(f"/{post_id}", token, {"fields": "id,text,permalink"})
    permalink = result.get("permalink") or ""
    u = urllib.parse.urlsplit(permalink)
    if str(result.get("id")) != post_id or parsed.path not in (result.get("text") or "") or u.scheme != "https" or u.netloc not in ("www.threads.net", "threads.net", "www.threads.com", "threads.com"):
        print("PUBLISHED_BUT_UNVERIFIED")
        sys.exit(1)
    print("PUBLISHED_URL:", permalink)
    print("POST_API_VERIFIED")

if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as error:
        # Print only non-sensitive error code information; never raw request URLs or bodies.
        try:
            details = json.loads(error.read(10000)).get("error", {})
            code = details.get("code")
            subcode = details.get("error_subcode")
        except Exception:
            code = subcode = None
        print("Stopped: HTTP", error.code, "API code", code if isinstance(code, int) else "unknown", "subcode", subcode if isinstance(subcode, int) else "unknown", "- no automatic retry")
        sys.exit(1)
    except Exception as error:
        print("Stopped:", type(error).__name__, "- no automatic retry")
        sys.exit(1)
