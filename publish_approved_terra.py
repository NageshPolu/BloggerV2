"""Publish only the validated GPT-6.1 Terra article with the existing guarded publisher.

Duplicate protection, Blogger destination validation, label idempotency and
public read-back remain implemented in publish_approved_oracle.
"""
from pathlib import Path
import publish_approved_oracle as approved

approved.ARTICLE_PATH = Path("approved_articles/gpt-6-1-terra-2026-10-28.html")
approved.TITLE = "GPT-6.1 Terra Is Here: Computer-Use AI Gets Cheaper, but What Should Enterprises Test?"
approved.LABEL = "approved-gpt-6-1-terra-2026-10-28"
approved.SOURCE_HOSTS = {"openai.com", "developers.openai.com"}

if __name__ == "__main__":
    approved.main()
