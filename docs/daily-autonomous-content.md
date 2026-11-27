# Unattended daily content (candidate publisher)

A scheduled agent supplies fresh, sourced content for each slot without a pull request.

1. Research the best story: morning = SAP SuccessFactors (sources on `sap.com` only), evening = AI (hosts in `agent.DOMAINS['evening']`).
   `kind` is `news` (source published in the last 3 days) or `howto` (source published in the last 60 days).
2. Write `candidates/<YYYY-MM-DD>-<slot>.json` on the `autonomous-trigger` branch:

   ```json
   {"date": "2026-11-28", "slot": "evening", "kind": "news",
    "title": "...", "description": "140-160 characters",
    "paragraphs": [{"heading": "...", "text": "...", "source_urls": ["https://..."]}]}
   ```

   600-1100 visible words (description counts), 1-3 distinct source URLs, every number in the article must literally appear in a cited page's visible text.
3. Commit with the exact message `Publish reviewed candidate <YYYY-MM-DD> <slot>` and push to `autonomous-trigger`
   (also change `.autonomous-trigger` so the path filter fires).

`publish_reviewed_candidate.py` (run from `main`) re-fetches every source, checks host, freshness and figures,
runs duplicate screening and an independent model review, and publishes only if every gate passes.
It fails closed; the agent may fix the candidate and push again.
