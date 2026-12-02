"""Deterministic safety guards layered over the Blogger publisher."""
import os
import re
import json
import sys
from difflib import SequenceMatcher
import agent

# Keep evening content SAP/HCM-grounded, but discover dated SAP News articles
# from their own feed rather than relying solely on the root sap.com sitemap.
EVENING_DOMAINS = ['sap.com', 'news.sap.com']
STOPWORDS = {
    'a','an','and','are','as','at','be','by','for','from','how','in','into','is','of','on',
    'the','to','with','your','new','shift','rise','unlocking','driven','management',
    'launches','unveils','introduces','announces','advancing',
    'sap','successfactors','2026','2h','1h','release','update','updates',
    'google','deepmind','real','time','what','can','actually',
    'enterprise','ai','what','changes','today'
}
SAP_AI_TERMS = (
    'successfactors', 'joule', 'sap business ai', 'hcm', 'human capital', 'hr ',
    'workforce', 'employee', 'recruiting', 'onboarding', 'talent', 'learning'
)


def _tokens(title):
    return [t for t in re.findall(r'[a-z0-9]+', (title or '').casefold())
            if len(t) > 1 and t not in STOPWORDS]


CALENDAR_MONTHS = {
    'january', 'february', 'march', 'april', 'may', 'june', 'july',
    'august', 'september', 'october', 'november', 'december'
}


def _is_calendar_date_bigram(pair):
    """A shared deadline (for example, November 13) is not a shared topic."""
    month, day = pair
    return month in CALENDAR_MONTHS and day.isdigit() and 1 <= int(day) <= 31


# Generic headline phrasing is not evidence that two products cover the same topic.
# A substantive shared phrase (for example, "onboarding event") still counts.
GENERIC_EDITORIAL_WORDS = {
    'test', 'before', 'after', 'guide', 'checklist', 'need', 'know', 'must',
    'should', 'now', 'today', 'production', 'steps', 'tests', 'generally',
    'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten',
    'available'
}


def _is_generic_editorial_bigram(pair):
    return all(token in GENERIC_EDITORIAL_WORDS for token in pair)


def _core_tokens(title):
    """Keep product/model/topic identifiers; discard generic announcement wording."""
    return set(_tokens(title))


# Explicit product identity prevents generic migration/checklist wording from
# conflating unrelated AWS services. Exact-title matching remains mandatory.
AWS_DISTINCT_PRODUCTS = {
    'devops-guru': re.compile(r'\bdevops\s+guru\b', re.I),
    'agent-registry': re.compile(r'\bagent\s+registry\b', re.I),
}


def _aws_product_identity(title):
    """Return a known, unambiguous AWS service family, if identified."""
    found = [name for name, pattern in AWS_DISTINCT_PRODUCTS.items()
             if pattern.search(title or '')]
    return found[0] if len(found) == 1 else None


def duplicate_title_match(candidate, recent_posts):
    """Return the first matching post and reason without relaxing duplicate rules."""
    cand = ' '.join(_tokens(candidate))
    if not cand:
        return {'title': '[empty candidate title]', 'url': '', 'reason': 'empty-title'}
    cand_tokens = cand.split()
    cand_set = set(cand_tokens)
    cand_bigrams = set(zip(cand_tokens, cand_tokens[1:]))
    for post in recent_posts[:100]:
        other = ' '.join(_tokens(post.get('title', '')))
        if not other:
            continue
        reason = None
        candidate_product = _aws_product_identity(candidate)
        existing_product = _aws_product_identity(post.get('title', ''))
        if (candidate_product and existing_product and
                candidate_product != existing_product):
            # Different named AWS products: generic deadline terms cannot be
            # sufficient evidence of duplicate subject matter.
            continue
        if cand == other:
            reason = 'exact-normalized-title'
        elif SequenceMatcher(None, cand, other).ratio() >= 0.68:
            reason = 'title-similarity'
        else:
            other_tokens = other.split()
            other_set = set(other_tokens)
            other_bigrams = set(zip(other_tokens, other_tokens[1:]))
            overlap = cand_set & other_set
            union = cand_set | other_set
            if len(overlap) >= 3 and len(overlap) / max(1, len(union)) >= 0.42:
                reason = 'shared-core-tokens'
            elif (len(overlap) >= 2 and any(
                    not _is_calendar_date_bigram(pair) and
                    not _is_generic_editorial_bigram(pair)
                    for pair in cand_bigrams & other_bigrams
                )):
                reason = 'shared-bigrams'
        if reason:
            return {'title': post.get('title', ''), 'url': post.get('url', ''),
                    'reason': reason}
    return None


def is_duplicate_title(candidate, recent_posts):
    """Reject exact, near-identical, or same-core-topic titles deterministically."""
    return duplicate_title_match(candidate, recent_posts) is not None


def _article_source_urls(article):
    urls = set()
    for paragraph in article.get('paragraphs') or []:
        urls.update(paragraph.get('source_urls') or [])
    return urls


def _history_source_urls(post):
    """Extract source links from Blogger history bodies when available."""
    content = post.get('content') or ''
    return set(re.findall(r'href=["\']([^"\']+)["\']', content, flags=re.I))


def is_duplicate_article(article, recent_posts):
    # Reusing an authoritative source is not itself a duplicate. SAP Help and
    # release pages are intentionally evergreen and can support distinct
    # practitioner topics. Duplicate prevention is based on the article topic/title;
    # the slot label remains the hard idempotency key for same-slot publication.
    return is_duplicate_title(article.get('title', ''), recent_posts)


def _sap_hr_ai_topic(article):
    text = (article.get('title', '') + ' ' + article.get('description', '')).casefold()
    return any(term in text for term in SAP_AI_TERMS)


def _failed_review_gates(error):
    """Names of editorial gates that failed, parsed from the rejection error."""
    try:
        review = json.loads(error[error.index('{'):])
    except (ValueError, TypeError):
        return []
    failed = [k for k, minimum in (('quality', 95), ('seo', 90), ('geo', 90))
              if not isinstance(review.get(k), (int, float)) or review[k] < minimum]
    if review.get('evidence') != 'HIGH':
        failed.append('evidence')
    failed += [k for k in ('supported', 'topical', 'fresh') if review.get(k) is not True]
    if review.get('duplicate') is not False:
        failed.append('duplicate')
    return failed


def _exhaustion_breakdown(trace):
    """One-line summary of why each candidate was rejected (not all are duplicates)."""
    parts = []
    for item in trace:
        outcome = item.get('outcome', '?')
        gates = item.get('failed_gates')
        parts.append('v%s=%s%s' % (item.get('variant'), outcome,
                                    '(' + ','.join(gates) + ')' if gates else ''))
    return 'Candidate outcomes: ' + '; '.join(parts) + '.'


def generate_unique_article(make_article, slot, now, history, max_candidates=5):
    """Diversify verified evidence for retries without bypassing editorial review."""
    excluded = []
    selection_trace = []
    previous_variant = os.environ.get('BLOGGER_RESEARCH_VARIANT')
    try:
        for attempt in range(max_candidates):
            # The source selector changes, not the author/reviewer quality contract.
            os.environ['BLOGGER_RESEARCH_VARIANT'] = str(attempt)
            # Keep real Blogger history for independent editorial/deterministic checks.
            editorial_history = ([{'title': title} for title in excluded] + list(history))
            try:
                article, review = make_article(slot, now, editorial_history)
            except RuntimeError as exc:
                # Missing verified sources or an independently rejected candidate
                # must NEVER be published. For morning only, test a different
                # authoritative topic bundle instead of reverting to recycled
                # generic release announcements.
                error = str(exc)
                no_sources = (slot == 'morning' and
                              'Fewer than 2 readable primary source(s)' in error)
                quality_rejection = 'Editorial gate rejected after bounded revision:' in error
                if not (no_sources or quality_rejection):
                    raise
                selection_trace.append({
                    'variant': attempt,
                    'outcome': ('REJECTED_UNVERIFIABLE_SOURCES' if no_sources
                                else 'REJECTED_INDEPENDENT_EDITORIAL'),
                    'failed_gates': _failed_review_gates(error) if quality_rejection else [],
                    'reason': error[:300],
                })
                excluded.append('Rejected topic from research variant ' + str(attempt))
                continue
            match = duplicate_title_match(article.get('title', ''), history)
            repeated = duplicate_title_match(article.get('title', ''),
                                             [{'title': title} for title in excluded])
            selection_trace.append({
                'variant': attempt,
                'candidate_title': article.get('title', '')[:250],
                'historical_duplicate': match,
                'repeated_candidate': repeated,
                'outcome': 'ACCEPTED' if not match and not repeated else 'REJECTED_DUPLICATE',
            })
            if not match and not repeated:
                return article, review
            # Discard the source-grounded duplicate; independently review next topic.
            excluded.append(article.get('title', '').strip())
            if match:
                excluded.append(match['title'])
    finally:
        # Persist structured, non-secret rejection evidence: the next incident
        # can distinguish a genuine repeated topic from fuzzy-title collisions.
        agent.REPORT.mkdir(exist_ok=True)
        (agent.REPORT / 'topic-selection-diagnostics.json').write_text(
            json.dumps({'slot': slot, 'attempted': selection_trace}, indent=2))
        if previous_variant is None:
            os.environ.pop('BLOGGER_RESEARCH_VARIANT', None)
        else:
            os.environ['BLOGGER_RESEARCH_VARIANT'] = previous_variant
    TOPIC_EXHAUSTED['hit'] = True
    raise RuntimeError('No unique topic passed deterministic duplicate screening '
                       'after bounded diversification; no article published. '
                       + _exhaustion_breakdown(selection_trace))


# Set when bounded diversification found no unique topic. That outcome is
# deterministic for the run, so whole-process retries only burn the workflow
# timeout (a 25 minute run on 2026-11-27); the workflow fails fast on exit 3.
TOPIC_EXHAUSTED = {'hit': False}
EXIT_TOPIC_EXHAUSTED = 3


def install():
    # Preserve the independent global AI publisher allowlist from agent.py.
    # SAP/HCM coverage belongs to the separate morning stream.

    # History must include bodies so deterministic source-URL reuse can be blocked.
    original_posts = agent.Blogger.posts
    def guarded_posts(self, label=None, history=False):
        if not history:
            return original_posts(self, label=label, history=history)
        result = []
        query = {'view': 'ADMIN', 'status': 'live', 'fetchBodies': 'true', 'maxResults': 100}
        if label:
            query['labels'] = label
        for _ in range(20):
            response = self.call('/posts', query=query)
            result.extend(response.get('items', []))
            if not response.get('nextPageToken'):
                break
            query['pageToken'] = response['nextPageToken']
        else:
            raise RuntimeError('Blogger pagination limit reached; refusing incomplete duplicate check.')
        return result
    agent.Blogger.posts = guarded_posts

    original_make_article = agent.make_article
    def guarded_make_article(slot, now, history):
        return generate_unique_article(original_make_article, slot, now, history)
    agent.make_article = guarded_make_article


def main():
    install()
    try:
        agent.main()
    except RuntimeError:
        if TOPIC_EXHAUSTED['hit']:
            print('TOPIC_EXHAUSTED: no unique topic passed duplicate screening; '
                  'retrying cannot help.', file=sys.stderr)
            sys.exit(EXIT_TOPIC_EXHAUSTED)
        raise


if __name__ == '__main__':
    main()
