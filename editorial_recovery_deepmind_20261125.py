"""Single-use, strictly reviewed 25-Nov evening editorial recovery.

Never accepts a model-generated review from the article writer. All claims
must be sourced in LIVE first-party evidence and pass an independent model.
"""
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import agent
import publisher_guard

CANDIDATE_PATH = Path(__file__).with_name('approved_articles') / 'recovery_deepmind_quantum_20261125.json'
SOURCE_URL = 'https://deepmind.google/blog/finding-faster-quantum-algorithms-with-agents-and-formal-verification/'
TARGET_DATE = '2026-11-25'
ANNOUNCED = date(2026, 11, 23)


def reviewed_recovery_candidate(slot, now, history):
    if slot != 'evening':
        raise RuntimeError('Editorial rescue is restricted to the evening AI slot.')
    candidate = json.loads(CANDIDATE_PATH.read_text(encoding='utf-8'))
    if candidate['event_date'] != ANNOUNCED.isoformat():
        raise RuntimeError('Candidate announcement date does not match source.')
    raw, source_text = agent.source_page(SOURCE_URL, 'evening')
    published = agent.publication_date(raw)
    if published != ANNOUNCED:
        raise RuntimeError('Official source published date could not be verified.')
    age = (now.astimezone(agent.AMSTERDAM).date() - published).days
    if not 0 <= age <= 3:
        raise RuntimeError('Source outside rescue freshness window.')
    if len(candidate['description']) < 140 or len(candidate['description']) > 160:
        raise RuntimeError('Invalid article description length.')
    relevant_start = source_text.find('Finding faster quantum algorithms with agents and formal verification')
    if relevant_start < 0:
        raise RuntimeError('Official announcement body not found.')
    evidence = source_text[relevant_start:relevant_start + 9500]
    # A source excerpt must actually cover the article's measurable results.
    for required in ('11.8', '5,650', '4,338', '2.57', '290', 'Lean'):
        if required not in evidence:
            raise RuntimeError('Official evidence excerpt missing result ' + required)
    sources = {SOURCE_URL: evidence}
    cited, words = agent.validate_article_structure(candidate, sources)
    if cited != {SOURCE_URL} or not 600 <= words <= 1100:
        raise RuntimeError('Source coverage or actual visible word count failed.')
    if any(p.get('title', '').strip().casefold() == candidate['title'].casefold()
           for p in history):
        raise RuntimeError('Duplicate Blogger headline rejected.')
    research = (
        'You are a separate, strict independent fact-checking editor. '
        'The article was authored outside your model. Judge the supplied '
        'ARTICLE without assuming its claims are true. Compare EVERY claim '
        'to the official live evidence; do not use model memory, assumptions, '
        'related page menus, or outside sources to justify unsupported claims. '
        'The 23-Nov-2026 primary source is permitted for 25-Nov publication. '
        'Return strict JSON with quality, seo, geo 0-100; evidence HIGH/MEDIUM/LOW; '
        'supported, topical, fresh, duplicate booleans; reasons array. '
        'Reject unsupported future plans or assumptions about real hardware. '
        'Quality rates factual accuracy, practitioner value and clarity. '
        'SEO rates search intent, descriptive title/headings and description. '
        'GEO rates direct answer, exact citations and standalone specificity. '
        'Do not inflate scores. The acceptance criteria are quality >=95, '
        'seo >=90, geo >=90, evidence HIGH, supported/topical/fresh true, '
        'duplicate false. Publication must fail closed if any fail.'
        '\\nARTICLE: ' + json.dumps(candidate) +
        '\\nRECENT POSTS: ' + json.dumps(agent.review_post_summaries(history, limit=10)) +
        '\\nOFFICIAL LIVE EVIDENCE: ' + json.dumps(sources)
    )
    review = agent.gemini(research, slot, agent.REVIEW_SCHEMA, 'review')
    if not agent.review_passes(review):
        raise RuntimeError('Independent editorial review rejected: ' + json.dumps(review))
    return candidate, review


def main():
    now = datetime.now(timezone.utc)
    local_date = now.astimezone(agent.AMSTERDAM).date().isoformat()
    if local_date == TARGET_DATE:
        args = ['--mode', 'run', '--slot', 'evening']
    elif local_date == '2026-11-26':
        agent.validate_catchup_date('run', 'evening', TARGET_DATE, now)
        args = ['--mode', 'run', '--slot', 'evening', '--catchup-date', TARGET_DATE]
    else:
        raise RuntimeError('Editorial rescue date expired; do not backdate stale news.')
    # Same Blogger LIVE checks, exact slot label reconciliation, and full
    # deterministic title/source duplicate protection as ordinary publisher.
    agent.make_article = reviewed_recovery_candidate
    publisher_guard.install()
    sys.argv = ['editorial_recovery'] + args
    agent.main()


if __name__ == '__main__':
    main()
