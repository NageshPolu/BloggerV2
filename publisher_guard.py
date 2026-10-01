"""Deterministic safety guards layered over the Blogger publisher."""
import re
from difflib import SequenceMatcher
import agent

EVENING_DOMAINS = ['sap.com']
STOPWORDS = {
    'a','an','and','are','as','at','be','by','for','from','how','in','into','is','of','on',
    'the','to','with','your','new','shift','rise','unlocking','driven','management',
    'launches','unveils','introduces','announces','advancing'
}
SAP_AI_TERMS = (
    'successfactors', 'joule', 'sap business ai', 'hcm', 'human capital', 'hr ',
    'workforce', 'employee', 'recruiting', 'onboarding', 'talent', 'learning'
)


def _tokens(title):
    return [t for t in re.findall(r'[a-z0-9]+', (title or '').casefold())
            if len(t) > 1 and t not in STOPWORDS]


def _core_tokens(title):
    """Keep product/model/topic identifiers; discard generic announcement wording."""
    return set(_tokens(title))


def is_duplicate_title(candidate, recent_posts):
    """Reject exact, near-identical, or same-core-topic titles deterministically."""
    cand = ' '.join(_tokens(candidate))
    if not cand:
        return True
    cand_tokens = cand.split()
    cand_set = set(cand_tokens)
    cand_bigrams = set(zip(cand_tokens, cand_tokens[1:]))
    for post in recent_posts[:100]:
        other = ' '.join(_tokens(post.get('title', '')))
        if not other:
            continue
        if cand == other or SequenceMatcher(None, cand, other).ratio() >= 0.68:
            return True
        other_tokens = other.split()
        other_set = set(other_tokens)
        other_bigrams = set(zip(other_tokens, other_tokens[1:]))
        # Same distinctive product/model/event core (e.g. Google DeepMind Gemini 3.8 Live)
        # is a duplicate even when the headline verb and angle are rewritten.
        overlap = cand_set & other_set
        union = cand_set | other_set
        if len(overlap) >= 3 and len(overlap) / max(1, len(union)) >= 0.42:
            return True
        if cand_bigrams & other_bigrams and len(overlap) >= 3:
            return True
    return False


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


def install():
    # Evening is intentionally constrained to SAP-grounded AI/HR practitioner content.
    agent.DOMAINS['evening'] = EVENING_DOMAINS[:]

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
        article, review = original_make_article(slot, now, history)
        if is_duplicate_article(article, history):
            raise RuntimeError('Deterministic duplicate-topic/source guard rejected candidate.')
        if slot == 'evening' and not _sap_hr_ai_topic(article):
            raise RuntimeError('Editorial guard rejected generic AI topic; evening requires SAP/HCM/HR intersection.')
        return article, review
    agent.make_article = guarded_make_article


def main():
    install()
    agent.main()


if __name__ == '__main__':
    main()
