# BloggerV2

Daily original articles for nageshpolu.com:

| Amsterdam time | Content |
|---|---|
| 07:00 | SAP SuccessFactors |
| 17:00 | Latest AI product/research news, verified within 48 hours |

Python standard-library worker, OpenAI research/writing/review, GitHub Actions,
and Blogger native scheduled publishing. Preparation starts an hour before each
slot. Europe/Amsterdam handles summer and winter time automatically.
The GitHub scheduler checks every 15 minutes; failures retry at the next check.
GitHub can delay jobs, so exact wall-clock publication depends on successful
preparation and Blogger accepting the schedule before the target time.

## Activation

Set repository Actions secrets:

- OPENAI_API_KEY
- GOOGLE_CLIENT_ID
- GOOGLE_CLIENT_SECRET
- BLOGGER_REFRESH_TOKEN (offline OAuth with the Blogger scope)
- BLOGGER_BLOG_ID

Run the workflow manually with mode preflight. It checks Google authorization and
that the destination is nageshpolu.com. Run research to test generation without
publishing. Run mode run with a slot and immediate=true for an acceptance post.
Only PASS with an exact Blogger ID and independently fetched public URL is a live
publication success. SCHEDULED means Blogger accepted a future publication.

After a verified acceptance post, turn off the old app's publishing scheduler
without deleting that application. Set repository variable V2_ENABLED=true.
Until this variable is set, scheduled production runs are disabled.

## Quality and recovery

Primary publisher allowlists; at least two readable source pages; source links
on every paragraph; escaped HTML; independent editorial evaluation requiring
95 quality / 90 SEO / 90 GEO and HIGH evidence. Scores are model judgments, not
guarantees. Unsupported, stale, irrelevant or duplicate material is rejected.
Recent live titles inform duplicate review. Same central event is rejected by
the reviewer. Daily slot labels reconcile draft, scheduled and live posts.
Ambiguous writes are not blindly retried within a run; the next run reconciles
before proceeding. Multiple matching posts stop for manual review.

GitHub job failures and stored run artifacts expose errors. Use GitHub Actions
notifications for failures. Do not interpret a successful test job as successful
publication. No credentials belong in repository files.

## Verification

Run python -m unittest discover -s tests -v.

Production acceptance requires real OAuth, funded OpenAI API access, a verified
live article, and subsequent successful scheduled runs. Local tests alone do not
establish production readiness.
