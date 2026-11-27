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

## Quality standard (enforced in code where possible, and by the independent reviewer)

- **Precise and concise:** 600-900 visible words, no filler, hype or speculation. Every sentence is a sourced fact or a clearly labelled implication for practitioners.
- **Proof:** every claim cites a first-party page; every number appears verbatim in that page's visible text (chart alt text does not count). Name the organisation and date ("According to Anthropic's 25 November 2026 engineering post...").
- **SEO:** title 70 characters or fewer, leading with the main keyword; description 140-160 characters stating the key fact; at least 4 distinct, descriptive section headings.
- **GEO (found and quoted by AI search):** the first section answers the headline question directly in 70 words or fewer; each heading works as a standalone, quotable answer; exact figures, dates and attributions sit in the same sentence; end with a practical takeaway section.
- **Topics:** breaking news first; otherwise a practical how-to anchored in official documentation.
