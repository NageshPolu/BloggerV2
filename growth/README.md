# Performance to article improvement

This growth lane connects the existing Google Sheets collector to BloggerV2 through a recurring connected ChatGPT task. No additional Google refresh token is exported to GitHub. This is not a new GitHub Actions cron or an autonomous live-post updater.

## What runs

- Apps Script continues collecting performance data on its existing schedule.
- The growth task reads fresh Sheet data, checks primary evidence, prepares a weekly opportunity report and up to three existing-article revision proposals, and opens/updates a pull request here.
- The existing morning SAP and evening AI publisher remains unchanged.
- Revision proposals require review before any live change. Git merge alone must never publish a proposal.

The exact task contract is in automation-prompt.txt. Its enabled status and schedule live in ChatGPT Tasks, not in this JSON file. A saved configuration does not prove a run succeeded. Each cycle must link its evidence and report. If access fails, report a blocker instead of recycling old numbers.

## Repository contract

Reports: growth/reports/YYYY-MM-DD/report.md
Snapshots: growth/snapshots/YYYY-MM-DD.json (source, retrieval time, actual collection times, dates, bounded scope)
Proposals: growth/proposals/<existing-article-slug>/revision.html plus review.md
Use one growth/YYYY-MM-DD branch/PR per cycle. Check open PRs and existing URL keys first. Do not copy proposals into approved_articles or invoke the new-post catalog publisher.

## Measurement

Use two complete seven-day periods per source; earnings remain estimated. RPM is weighted, never an average of daily RPM. Keep GA4, AdSense and Search Console timezones separate. Page-level GSC data does not reveal queries or prove intent. A low-CTR/high-impression page is a review candidate, not a predicted uplift. Preserve original URLs and media; record exact approved changes and live date. Evaluate after 14 and 28 full days without claiming causation from an uncontrolled comparison.

## Activation evidence

The initial report and three proposals were prepared on 2026-11-05. These are review drafts, not published improvements. See the user-facing task confirmation for the actual enabled weekly automation. No deployment of the Apps Script collector is required for this task-based connection.
