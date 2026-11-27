"""Generic fail-closed publisher for an externally researched, reviewed candidate.

The candidate JSON is read from the autonomous-trigger branch at
candidates/<date>-<slot>.json, so a daily unattended agent can supply fresh,
sourced content without a pull request. Production code still comes from main
and every existing gate applies:

* the source host must be on agent.DOMAINS for the slot (morning is sap.com only),
* every source is re-fetched live and its declared publication date must be fresh,
* every number in the article must literally appear in a fetched source,
* title/source duplicate screening and exact Blogger LIVE readback run unchanged,
* an independent model review (quality >=95, seo/geo >=90, evidence HIGH) must pass.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import agent
import publisher_guard

BRANCH = 'autonomous-trigger'
MAX_SOURCES = 3
MAX_WORDS = 900          # concise: answer-first, no padding
MAX_TITLE = 70           # fits a search result title
MAX_LEAD_WORDS = 70      # the first paragraph must answer the question directly
MAX_AGE_DAYS = {'news': 3, 'howto': 60}
NUMBER = re.compile(r'\d[\d,.]*\d%?|\d%?')
YEARS = {'2023', '2024', '2025', '2026', '2027'}


def load_candidate(date, slot, runner=subprocess.run):
    override = os.environ.get('CANDIDATE_FILE')
    if override:
        return json.loads(Path(override).read_text(encoding='utf-8'))
    runner(['git', 'fetch', '--depth=1', 'origin', BRANCH], check=True)
    shown = runner(['git', 'show', 'FETCH_HEAD:candidates/%s-%s.json' % (date, slot)],
                   check=True, capture_output=True, text=True)
    return json.loads(shown.stdout)


def numeric_claims(candidate):
    text = ' '.join([candidate['description']] +
                    [p['heading'] + ' ' + p['text'] for p in candidate['paragraphs']])
    found = {m.group(0).rstrip('.,') for m in NUMBER.finditer(text)}
    return sorted(t for t in found if t not in YEARS
                  and (t.endswith('%') or not re.fullmatch(r'\d{1,2}', t)))


def full_source(url, slot):
    raw, preview = agent.source_page(url, slot)
    parser = agent.PlainText()
    parser.feed(raw)
    full = ' '.join(' '.join(parser.parts).split())
    return raw, (full[:60000] if len(full) > len(preview) else preview)


def reviewed_candidate_factory(date, slot):
    def reviewed(slot_arg, now, history):
        if slot_arg != slot:
            raise RuntimeError('Candidate slot mismatch.')
        candidate = load_candidate(date, slot)
        if candidate.get('slot') != slot or candidate.get('date') != date:
            raise RuntimeError('Candidate date or slot does not match the trigger.')
        kind = candidate.get('kind')
        if kind not in MAX_AGE_DAYS:
            raise RuntimeError('Candidate kind must be news or howto.')
        urls = []
        for p in candidate['paragraphs']:
            for u in p.get('source_urls') or []:
                if u not in urls:
                    urls.append(u)
        if not 1 <= len(urls) <= MAX_SOURCES:
            raise RuntimeError('Candidate must cite between 1 and %d sources.' % MAX_SOURCES)
        if not 140 <= len(candidate['description']) <= 160:
            raise RuntimeError('Invalid article description length.')
        today = now.astimezone(agent.AMSTERDAM).date()
        texts = {}
        for url in urls:
            raw, text = full_source(url, slot)
            published = agent.publication_date(raw)
            if published is None:
                raise RuntimeError('Official source published date could not be verified.')
            if not 0 <= (today - published).days <= MAX_AGE_DAYS[kind]:
                raise RuntimeError('Source outside freshness window.')
            texts[url] = text
        cited, words = agent.validate_article_structure(candidate, texts)
        if cited != set(urls) or not 600 <= words <= MAX_WORDS:
            raise RuntimeError('Source coverage or actual visible word count failed.')
        paragraphs = candidate['paragraphs']
        headings = [p['heading'].strip().casefold() for p in paragraphs]
        if len(paragraphs) < 4 or len(set(headings)) != len(headings) or '' in headings:
            raise RuntimeError('Need at least 4 sections with distinct non-empty headings.')
        if len(candidate['title']) > MAX_TITLE:
            raise RuntimeError('Title longer than %d characters.' % MAX_TITLE)
        if len(paragraphs[0]['text'].split()) > MAX_LEAD_WORDS:
            raise RuntimeError('Opening section must answer directly in %d words or fewer.' % MAX_LEAD_WORDS)
        if not any(re.search(r'\b(according to|reports?|announced|states?|published)\b',
                             p['text'], re.I) for p in paragraphs):
            raise RuntimeError('Article must attribute claims to the cited source.')
        if any(p.get('title', '').strip().casefold() == candidate['title'].casefold()
               for p in history):
            raise RuntimeError('Duplicate Blogger headline rejected.')
        combined = ' '.join(texts.values())
        claims = numeric_claims(candidate)
        missing = [c for c in claims if c not in combined]
        if missing:
            raise RuntimeError('Article figures not present in sources: ' + ', '.join(missing[:10]))
        per_window = max(250, min(900, 9000 // max(1, len(claims))))
        evidence_by_url = {}
        for url, text in texts.items():
            windows = [text[:1800]]
            for c in claims:
                pos = text.find(c)
                if pos >= 0:
                    windows.append(text[max(0, pos - per_window // 3):
                                        min(len(text), pos + per_window * 2 // 3)])
            evidence_by_url[url] = '\n'.join(windows)
        if sum(len(v) for v in evidence_by_url.values()) > 14000:
            raise RuntimeError('Editorial evidence payload unexpectedly large.')
        research = (
            'You are a separate, strict independent fact-checking editor. The article '
            'was authored outside your model. Judge the supplied ARTICLE without '
            'assuming its claims are true. Compare EVERY claim to the live source '
            'evidence; do not use model memory or outside sources to justify unsupported '
            'claims. Return strict JSON with quality, seo, geo 0-100; evidence HIGH/MEDIUM/LOW; '
            'supported, topical, fresh, duplicate booleans; reasons array. '
            'Reject invented figures, unsupported performance claims or claims the source '
            'does not make. Also score SEO and GEO strictly: the first section must answer '
            'the headline question directly; claims must be attributed to the named source '
            'organisation with exact figures and dates; headings must be descriptive and '
            'stand alone as answers an AI search engine could quote; no filler or hype; '
            'concise and precise. Acceptance criteria: quality >=95, seo >=90, geo >=90, '
            'evidence HIGH, supported/topical/fresh true, duplicate false. Fail closed.'
            '\nARTICLE: ' + json.dumps({k: candidate[k] for k in ('title', 'description', 'paragraphs')}) +
            '\nRECENT POSTS: ' + json.dumps(agent.review_post_summaries(history, limit=10)) +
            '\nLIVE SOURCE EVIDENCE: ' + json.dumps(evidence_by_url))
        review = agent.gemini(research, slot, agent.REVIEW_SCHEMA, 'review')
        if not agent.review_passes(review):
            raise RuntimeError('Independent editorial review rejected: ' + json.dumps(review))
        return candidate, review
    return reviewed


def main():
    if len(sys.argv) != 3 or sys.argv[2] not in ('morning', 'evening') \
            or not re.fullmatch(r'20\d\d-\d\d-\d\d', sys.argv[1]):
        raise RuntimeError('Usage: publish_reviewed_candidate.py YYYY-MM-DD morning|evening')
    date, slot = sys.argv[1], sys.argv[2]
    now = datetime.now(timezone.utc)
    local = now.astimezone(agent.AMSTERDAM).date().isoformat()
    args = ['--mode', 'run', '--slot', slot]
    if local != date:
        agent.validate_catchup_date('run', slot, date, now)
        args += ['--catchup-date', date]
    agent.make_article = reviewed_candidate_factory(date, slot)
    publisher_guard.install()
    sys.argv = ['publish_reviewed_candidate'] + args
    agent.main()


if __name__ == '__main__':
    main()
