# BloggerV2 single-host worker

This implements the execution layer over PR #54. It is a single-host pilot,
not high availability or evidence of 24/7 publication. The default is `verify`:
it reads existing Blogger posts and never publishes. Current GitHub publishing
continues until an explicit ownership cutover.

## Runtime

- `python -m staff.worker` schedules dated jobs and processes the durable queue.
- The database, per-attempt result receipts, reports and hourly SQLite backups
  live below `STAFF_QUEUE_PATH`'s parent directory on one persistent local disk.
- One process holds a host file lock. Handler subprocesses inherit it so an
  orphaned child prevents a replacement worker from publishing concurrently.
- Every claim has a new owner identity. The parent renews leases, stops children
  on lease loss, timeout or shutdown, and records success only from a validated
  receipt. Publication handlers also check their lease before Blogger writes.
- Publication reuses the existing deterministic topic/source guards, Blogger
  label reconciliation and exact public-URL verification. A crash after a remote
  write is reconciled on retry, not treated as permission for another POST.
- Date rollover refuses historical writes. Yesterday's work is verification-only;
  missing historical slots remain a visible failure, not a fabricated catch-up.
- Current publish-mode scope is the existing morning and evening slots. The
  supplemental approved-catalog pipeline and all 14 advisory staff roles are not
  migrated by this pilot. Keep the pilot in verify mode until the intended full
  publishing scope has been accepted.

## Render deployment

`render.yaml` defines one paid Python background worker in Frankfurt, one 1 GB
persistent disk, CI-gated deploys, and verification-only startup. Do not deploy
this as a cron job or save SQLite on an ephemeral filesystem. Render background
workers and persistent disks are documented at:
https://render.com/docs/background-workers and https://render.com/docs/disks.

The Blueprint must be planned and its exact resource plan approved before apply.
Enter runtime secrets in Render's Environment screen, never in git or chat:
GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, BLOGGER_REFRESH_TOKEN, BLOGGER_BLOG_ID,
GROQ_API_KEY, GEMINI_API_KEY and GITHUB_STAFF_TOKEN. These existing GitHub secrets
cannot be read back through the connector. They must be securely provisioned to
Render. Verification needs the four Google/Blogger values; the other three are
needed for the supported publishing/provider fallback and ownership check.

GITHUB_STAFF_TOKEN needs access only to NageshPolu/BloggerV2 and repository
Variables read permission for the ownership gate. It is not used for source
writes, workflow dispatches, merges, or arbitrary repair execution.

## Acceptance before activation

1. Run `python -m unittest discover -s tests -v` and require green PR CI.
2. On the mounted production disk, execute a local persistence probe:
   `python -m staff.worker --db /var/data/bloggerv2/acceptance.sqlite --once --no-schedule --probe`.
   Repeat it after a real Render restart. There must still be exactly one done
   probe, attempts=1, with LOCAL_OK receipt. This is not a publication test.
3. Verify real Blogger authorization and destination, then verify-mode results
   with an exact live Blogger post ID and public URL in stored receipts.
4. Confirm the service automatically restarts after process failure and the same
   jobs.sqlite survives redeployment. Review Render events and logs as evidence.
5. Configure independent monitoring of heartbeat age, oldest queued job,
   dead-letter count, disk usage and missed publication deadlines. This repository
   provides a local health command; no external alert receiver is provisioned.
6. Test an off-host backup/restore before relying on host-loss recovery. Automatic
   hourly backups here are on the same disk and do not protect against disk loss.

`python -m staff.queue_admin --db /var/data/bloggerv2/jobs.sqlite health` exits
non-zero for stale/stopped/degraded evidence or an excessive due-job backlog.
Use `dead` to inspect the last 100 dead jobs; `replay --job-id ID` is an explicit,
audited replay after correcting its cause. It retains the original key/date.
Use `backup --out /new/path.sqlite` for an integrity-checked SQLite backup.
Transfer backups off-host using a separately configured encrypted destination.

## Controlled ownership cutover and rollback

The deploy starts in verify mode. To activate writing only after acceptance:

1. Set the GitHub repository Actions variable BLOGGER_PUBLISH_OWNER to `hosted`.
   The publisher, automatic publisher recovery and supplemental publisher jobs
   now skip. Wait for already-running/queued publisher runs to finish or stop;
   changing a variable does not cancel work already in progress.
2. Confirm no other app or scheduler can publish the same jobs. AppDeploy may
   still dispatch GitHub runs, but guarded publishing jobs will skip.
3. Set Render STAFF_WORKER_MODE=publish and BLOGGER_PUBLISH_OWNER=hosted.
   Runtime checks the GitHub variable before every Blogger write and fails closed
   if the token cannot read it or it disagrees. Do not bypass this gate.
4. Run one due slot, verify the exact Blogger ID/public URL, and examine queue
   receipt plus independent watchdog evidence before broadening operation.

Rollback: stop/suspend the hosted writer first and confirm its children have
stopped. Then return the GitHub variable to `github`. Retain the database for
reconciliation. Never run an independent fallback publisher against the same
slots without coordination.

## Explicit remaining boundaries

This single disk cannot be shared across Render instances and does not provide
host/region failover. Render disk-backed deploys have a stop/start interruption.
External monitoring, off-host backups, credentials and production restart/live
publication evidence must be verified separately. Advisory staff cadence,
source intake, supplemental catalog integration and broader staff orchestration
remain distinct from this queue worker. A continuously running process alone
cannot guarantee publication when sources, editorial review or providers fail.
