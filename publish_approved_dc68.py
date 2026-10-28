"""Publish only the validated DC68 SFTP host-key operational advisory.
Uses the existing Blogger publisher with source checks, duplicate protection,
label idempotency and public URL/title read-back. No generic research rerun.
"""
from pathlib import Path
import publish_approved_oracle as approved

approved.ARTICLE_PATH = Path("approved_articles/successfactors-dc68-sftp-host-key-2026-10-28.html")
approved.TITLE = "SAP SuccessFactors DC68 SFTP Host Key Change on 28 October 2026: What Integration Teams Must Check"
approved.LABEL = "approved-sf-dc68-sftp-2026-10-28"
approved.SOURCE_HOSTS = {"userapps.support.sap.com", "help.sap.com"}

if __name__ == "__main__":
    approved.main()
