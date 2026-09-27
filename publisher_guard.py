"""Deterministic safety guards layered over the Blogger publisher."""
import re
from difflib import SequenceMatcher
import agent

EVENING_DOMAINS = ['sap.com']
STOPWORDS = {
    'a','an','and','are','as','at','be','by','for','from','how','in','into','is','of','on',
    'the','to','with','your','new','shift','rise','unlocking','driven','management'
}
SAP_AI_TERMS = (
    'successfactors', 'joule', 'sap business ai', 'hcm', 'human capital', 'hr ',
    'workforce', 'employee', 'recruiting', 'onboarding', 'talent', 'learning'
)


def _tokens(title):
    return [t for t in re.findall(r'[a-z0-9]+', (title or '').casefold())
            if len(t) > 1 and t not in STOPWORDS]


def is_duplicate_title(candidate, recent_posts):
    """Reject exact, near-identical, or same-core-topic titles deterministically."""
    cand = ' '.join(_tokens(candidate))
    if not cand:
        return True
    cand_tokens = cand.split()
    cand_bigrams = set(zip(cand_tokens, cand_tokens[1:]))
    for post in recent_posts[:100]:
        other = ' '.join(_tokens(post.get('title', ')))
        if not other:
            continue
        if cand == other or SequenceMatcher(None, cand, other).ratio() >= 0.72:
            return True
        other_tokens = other.split()
        other_bigrams = set(zip(other_tokens, other_tokens[1:]))
        # A repeated distinctive two-word phrase such as "autonomous HCM" is
        # enough to stop another article on the same core topic.
        if cand_bigrams & other_bigrams:
            return True
    return False


def _sap_hr_ai_topic(article):
    text = (article.get('title', '') + ' ' + article.get('description', '')).casefold()
    return any(term in text for term in SAP_AI_TERMS)


def install():
    # Generic AI news is not eligible for the evening slot. AI content must be
    # sourced from SAP and directly intersect SAP/HCM/HR practitioner work.
    agent.DOMAINS['evening'] = EVENING_DOMAINS[:]
    original_make_article = agent.make_article

    def guarded_make_article(slot, now, history):
        article, review = original_make_article(slot, now, history)
        if is_duplicate_title(article.get('title', ''), history):
            raise RuntimeError('Deterministic duplicate-topic guard rejected candidate.')
        if slot == 'evening' and not _sap_hr_ai_topic(article):
            raise RuntimeError('Editorial guard rejected generic AI topic; evening requires SAP/HCM/HR intersection.')
        return article, review

    agent.make_article = guarded_make_article


def main():
    install()
    agent.main()


if __name__ == '__main__':
    main()
