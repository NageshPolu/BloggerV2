"""One-time, source-reviewed article publication through the existing Blogger credentials.
Never uses the autonomous article generator or bypasses duplicate checks.
"""
import html
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

import agent
import publisher_guard

ARTICLE_PATH = Path("approved_articles/oracle-openai-2026-10-28.html")
TITLE = "Oracle and OpenAI Bring Enterprise Apps to ChatGPT: What Is Available, What Is Planned, and the $12,000 SMB Offer"
LABEL = "approved-oracle-openai-2026-10-28"
SOURCE_HOSTS = {"openai.com", "www.oracle.com"}
DEST_HOSTS = {"nageshpolu.com", "www.nageshpolu.com"}
# Set only by a catalog entry explicitly approved for a particular same-day
# publication slot. All older approved articles keep their existing behavior.
EXTRA_LABELS = []
POST_CATEGORY = "AI News"


def validate_content(content):
    if not ARTICLE_PATH.is_file() or len(content) < 4000:
        raise RuntimeError("Approved article missing or unexpectedly short.")
    if content.count("<h1>") != 1 or "<h1>" + TITLE + "</h1>" not in content:
        raise RuntimeError("Approved article title mismatch.")
    if "<script" in content.lower() or "<iframe" in content.lower():
        raise RuntimeError("Executable or embedded content rejected.")
    urls = re.findall(r'href=["\']([^"\']+)["\']', content)
    if len(urls) < 5:
        raise RuntimeError("Insufficient source citations.")
    for url in urls:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in SOURCE_HOSTS:
            raise RuntimeError("Unapproved source link: " + url)


def public_verify(post):
    if post.get("status") != "LIVE" or post.get("title") != TITLE:
        raise RuntimeError("Blogger post not LIVE with exact approved title.")
    url = post.get("url", "")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in DEST_HOSTS:
        raise RuntimeError("Blogger returned unexpected public URL.")
    for attempt in range(4):
        try:
            data = agent.http(url + ("&" if "?" in url else "?") + "_verify=" + str(int(time.time())),
                              headers={"User-Agent": "Mozilla/5.0 (compatible; BloggerV2-PublicVerifier/1.0)"},
                              timeout=30).decode("utf-8", errors="replace")
            if html.unescape(TITLE) in html.unescape(data):
                return url
        except RuntimeError:
            pass
        if attempt < 3:
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("LIVE post exists but public title read-back could not be verified: " + url)


def main():
    content = ARTICLE_PATH.read_text(encoding="utf-8")
    validate_content(content)
    publisher_guard.install()
    blog = agent.Blogger()
    info = blog.call()
    if urllib.parse.urlparse(info.get("url", "")).hostname not in DEST_HOSTS:
        raise RuntimeError("Unexpected Blogger destination.")
    history = blog.posts(history=True)
    exact = [p for p in history if p.get("title", "").strip().casefold() == TITLE.casefold()]
    if len(exact) > 1:
        raise RuntimeError("Multiple existing articles with exact title; manual review required.")
    labeled = agent.single_post(blog.posts(LABEL))
    if exact and labeled and str(exact[0]["id"]) != str(labeled["id"]):
        raise RuntimeError("Title and label identify different posts; refusing write.")
    if exact and not labeled:
        raise RuntimeError("Exact title already exists without approved label; refusing duplicate.")
    if not exact:
        conflict = publisher_guard.duplicate_title_match(TITLE, history)
        if conflict:
            raise RuntimeError("Topic overlaps existing live post; refusing duplicate. "
                               + "Matched title: " + repr(conflict["title"])
                               + "; URL: " + repr(conflict["url"])
                               + "; rule: " + conflict["reason"])
    # The daily slot label is an additional idempotency key. Do not allow a
    # manually reviewed handoff to create a second post in an occupied slot.
    for slot_label in EXTRA_LABELS:
        if slot_label.startswith("v2-"):
            occupying = agent.single_post(blog.posts(slot_label))
            if occupying and (not labeled or str(occupying["id"]) != str(labeled["id"])):
                raise RuntimeError("Target daily publication slot already occupied; refusing duplicate.")
    post = labeled
    if post and post.get("title") != TITLE:
        raise RuntimeError("Approved label belongs to unrelated post.")
    if not post:
        post = blog.call("/posts", "POST",
                         {"title": TITLE, "content": content,
                          "labels": [LABEL, POST_CATEGORY] + EXTRA_LABELS},
                         {"isDraft": "true"})
    post_id = str(post["id"])
    current = blog.call("/posts/" + post_id, query={"view": "ADMIN"})
    if current.get("title") != TITLE:
        raise RuntimeError("Read-back title mismatch; refusing publication.")
    if current.get("status") == "DRAFT":
        blog.call("/posts/" + post_id + "/publish", "POST")
        current = blog.call("/posts/" + post_id, query={"view": "ADMIN"})
    url = public_verify(current)
    agent.REPORT.mkdir(exist_ok=True)
    result = {"status": "PASS", "post_id": post_id, "url": url, "title": TITLE}
    (agent.REPORT / "approved-oracle-openai.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("APPROVED ARTICLE FAILED: " + str(exc), file=sys.stderr)
        sys.exit(1)
