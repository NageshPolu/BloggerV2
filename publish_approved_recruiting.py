"""Publish a specifically approved SAP Recruiting advisory through existing guarded Blogger route.

This module reuses the proven, idempotent Blogger publisher and its live read-back.
No changes to the automatic morning/evening research publisher.
"""
from pathlib import Path
import publish_approved_oracle as approved

approved.ARTICLE_PATH = Path("approved_articles/successfactors-recruiting-picklist-kba-3838235-2026-10-28.html")
approved.TITLE = "SAP SuccessFactors Recruiting: Picklist Fields Cannot Be Edited in Latest Applicant Workbench (KBA 3838235)"
approved.LABEL = "approved-sf-recruiting-kba-3838235-2026-10-28"
approved.SOURCE_HOSTS = {"userapps.support.sap.com"}

if __name__ == "__main__":
    approved.main()
