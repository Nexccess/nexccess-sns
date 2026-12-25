"""Project C: at most one organic publication per JST calendar day.
Only public content is stored in the repository; credentials stay in Actions Secrets."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

ROOT = Path("project-c")
JST = ZoneInfo("Asia/Tokyo")
SITES = [
    "https://nexccess.com/", "https://www.seisakukinyukouko.site/",
    "https://shigyo.pathflow.org/", "https://keiei.pathflow.org/",
    "https://souzoku.pathflow.org/", "https://fudousan-tanpo.tokyo/",
]

def health():
    for base in SITES:
        for suffix in ("", "robots.txt", "sitemap.xml"):
            url = base + suffix
            try:
                req = urllib.request.Request(url, headers={"User-Agent":"Nexccess-Health/1.0"})
                with urllib.request.urlopen(req, timeout=12) as response:
                    body = response.read(2*1024*1024)
                    if suffix == "sitemap.xml":
                        root = ET.fromstring(body)
                        if root.tag.split("}")[-1] not in ("urlset","sitemapindex"):
                            raise ValueError("Invalid sitemap")
                    elif suffix == "robots.txt":
                        if b"User-agent" not in body and b"user-agent" not in body:
                            raise ValueError("Invalid robots")
                    print("HEALTH", url, "HTTP", response.status, "OK")
            except Exception as e:
                print("HEALTH", url, "CHECK_FAILED", type(e).__name__)
    print("HEALTH_DONE: availability only, not indexing or search ranking")

def checked_queue():
    data = json.loads((ROOT/"organic-queue.json").read_text(encoding="utf-8"))
    if data.get("version") != 1 or not isinstance(data.get("items"),list):
        raise ValueError("Invalid queue")
    days, keys = set(), set()
    for entry in data["items"]:
        day, channel, payload = (entry[k] for k in ("date","channel","payload"))
        if dt.date.fromisoformat(day).isoformat() != day or day in days:
            raise ValueError("Duplicate or invalid date")
        days.add(day)
        fields = {"facebook":{"text","source_url"},"hatena":{"title","body","source_url"}}.get(channel)
        if fields is None or not isinstance(payload,dict) or set(payload) != fields:
            raise ValueError("Invalid channel or payload")
        if not all(isinstance(x,str) and x.strip() for x in payload.values()):
            raise ValueError("Invalid content")
        u = urllib.parse.urlsplit(payload["source_url"])
        if ((u.scheme,u.netloc) != ("https","keiei.pathflow.org") or not re.fullmatch(r"/column/[a-z0-9-]+\.html",u.path) or u.query or u.fragment) and payload["source_url"] != "https://shigyo.pathflow.org/column/initial-consultation-checklist.html":
            raise ValueError("Unapproved source")
        key = (channel,u.netloc,u.path)
        if key in keys:
            raise ValueError("Repeated source per channel")
        keys.add(key)
    return data["items"]

def previous_runs(now):
    token = os.environ.get("GITHUB_TOKEN","")
    run_id = os.environ.get("GITHUB_RUN_ID","")
    if not token or not run_id.isdigit() or os.environ.get("GITHUB_REPOSITORY") != "Nexccess/nexccess-sns":
        raise ValueError("Run identity unavailable")
    req = urllib.request.Request("https://api.github.com/repos/Nexccess/nexccess-sns/actions/workflows/project-c-organic.yml/runs?branch=main&per_page=30",
        headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"Nexccess-Organic/1.0"})
    with urllib.request.urlopen(req,timeout=20) as response:
        runs = json.load(response)["workflow_runs"]
    own = next((r for r in runs if str(r["id"]) == run_id),None)
    if not own:
        raise ValueError("Current run not found")
    prior = sorted((r for r in runs if r["id"] != own["id"] and r["run_number"] < own["run_number"]), key=lambda r:r["run_number"],reverse=True)
    if prior and (prior[0]["status"] != "completed" or prior[0]["conclusion"] != "success"):
        raise ValueError("Previous run unresolved; publication stopped")
    for r in prior:
        created = dt.datetime.fromisoformat(r["created_at"].replace("Z","+00:00")).astimezone(JST)
        if created.date() == now.date():
            return True
    return False

def main():
    if os.environ.get("GITHUB_RUN_ATTEMPT") != "1":
        raise ValueError("Automatic rerun refused")
    now = dt.datetime.now(JST)
    items = checked_queue()
    if previous_runs(now):
        print("DAY_ALREADY_ATTEMPTED: no publish")
        return
    entry = next((e for e in items if e["date"] == now.date().isoformat()),None)
    if entry is None:
        print("QUEUE_EMPTY_FOR_TODAY: no publish")
        return
    channel = entry["channel"]
    payload = entry["payload"]
    print("SLOT",entry["date"],channel,payload["source_url"],flush=True)
    # Local temp checkout only. These files are never committed by the workflow.
    (ROOT/(channel+".json")).write_text(json.dumps(payload,ensure_ascii=False)+"\n",encoding="utf-8")
    env = os.environ.copy()
    env.pop("GITHUB_TOKEN",None)
    for name in ("META_PAGE_ID","META_PAGE_ACCESS_TOKEN","HATENA_ID","HATENA_BLOG","HATENA_API_KEY"):
        if (channel=="facebook" and name.startswith("HATENA_")) or (channel=="hatena" and name.startswith("META_")):
            env.pop(name,None)
    result = subprocess.run([sys.executable,"scripts/project-c-"+channel+".py"],env=env,check=False)
    if result.returncode:
        raise RuntimeError("Publisher stopped; do not retry")
    print("PUBLISHER_FINISHED: inspect verification or duplicate marker")

if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--health"]:
            health()
        else:
            main()
    except Exception as e:
        # Do not disclose credential-bearing exceptions.
        print("ORGANIC_STOPPED",type(e).__name__,"- no automatic retry")
        sys.exit(1)
