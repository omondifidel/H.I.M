import random
import re
from collections import defaultdict

MAX_PASSAGE_LENGTH = 620
_WORDS = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
_SENTENCE_END = re.compile(r"[.!?።][\"'”’)\]]*")
_BAD_START = re.compile(r"^(?:table\s+of\s+contents|contents|index|glossary|bibliography|references)\b", re.I)
_ELLIPSIS = re.compile(r"(?:\.{3,}|…{2,}|_{3,})")
_POSITIVE_WORDS = set("""
hope hopeful courage courageous brave strength strengthen strong peace peaceful love loved loving
faith faithful grace wisdom wise purpose joy joyful kind kindness compassion compassionate patient
patience persevere perseverance overcome overcame healing heal healed growth grow growing learn learned
learning resilient resilience comfort comforted blessing blessed forgive forgiveness trust truth light
support supported encourage encouraged encouragement inspire inspired gratitude grateful thankful renew
renewal confidence confident possible possibility freedom mercy victory care caring help helpful restored
restoration promise promised opportunity together service respect dignity
""".split())
_NEGATIVE_WORDS = set("""
despair hopeless hatred hate grief sorrow suffering pain lonely alone broken failure weak shame violence
destroy death evil anger punish punishment
""".split())
_ENCOURAGING_PHRASES = (
    re.compile(r"\b(?:do not|don't)\s+(?:be\s+)?(?:afraid|fear)\b", re.I),
    re.compile(r"\bnot\s+alone\b", re.I),
    re.compile(r"\bkeep\s+going\b", re.I),
    re.compile(r"\b(?:you|we)\s+(?:can|will|are able to)\b", re.I),
    re.compile(r"\bthere\s+is\s+(?:still\s+)?hope\b", re.I),
    re.compile(r"\bbe\s+(?:strong|courageous|patient|kind)\b", re.I),
)


def passage_quality(text: str) -> int:
    """Score complete, concise passages, favoring constructive themes and clear sentences."""
    passage = re.sub(r"\s+", " ", str(text or "")).strip()
    if not 80 <= len(passage) <= MAX_PASSAGE_LENGTH:
        return 0
    if _BAD_START.match(passage) or _ELLIPSIS.search(passage):
        return 0
    if not re.search(r'[.!?።]["\'”’)\]]*$', passage):
        return 0

    words = _WORDS.findall(passage)
    letters = re.findall(r"[^\W\d_]", passage, re.UNICODE)
    if len(words) < 12 or len(letters) < 50 or len(letters) / len(passage) < 0.55:
        return 0
    if sum(word.isdecimal() for word in words) / len(words) > 0.2:
        return 0
    if sum(len(word) == 1 and word.isalpha() for word in words) / len(words) > 0.3:
        return 0

    sentence_count = len(re.findall(r"[.!?።]", passage))
    average_sentence_words = len(words) / max(1, sentence_count)
    score = 35
    score += 15 if 120 <= len(passage) <= 520 else 8
    score += 8 if 1 <= sentence_count <= 3 else 0
    score += 10 if 8 <= average_sentence_words <= 35 else 0

    tokens = {word.casefold() for word in words}
    score += min(30, 5 * len(tokens & _POSITIVE_WORDS))
    score += 12 if any(pattern.search(passage) for pattern in _ENCOURAGING_PHRASES) else 0
    score -= min(15, 3 * len(tokens & _NEGATIVE_WORDS))
    score += 5 if len(tokens) / len(words) >= 0.45 else 0
    return max(1, min(100, score))


def passages_from_page(text: str) -> list[str]:
    """Build readable one-to-three-sentence candidates from an indexed PDF page."""
    normalized = re.sub(r"\s+", " ", str(text or "")).strip()
    sentences = []
    start = 0
    for match in _SENTENCE_END.finditer(normalized):
        end = match.end()
        if end == len(normalized) or normalized[end].isspace():
            sentence = normalized[start:end].strip()
            if sentence:
                sentences.append(sentence)
            start = end
    tail = normalized[start:].strip()
    if tail:
        sentences.append(tail)

    candidates = []
    seen = set()
    for start in range(len(sentences)):
        for size in range(1, min(3, len(sentences) - start) + 1):
            candidate = " ".join(sentences[start:start + size])
            if len(candidate) > MAX_PASSAGE_LENGTH:
                break
            if passage_quality(candidate) and candidate not in seen:
                candidates.append(candidate)
                seen.add(candidate)
    return candidates


def choose_passage(candidates: list[dict], exclude_key: str = "") -> dict | None:
    """Choose fairly across source books, then favor the strongest passages within that book."""
    pool = [candidate for candidate in candidates if candidate.get("key") != exclude_key]
    if not pool:
        pool = candidates

    by_book = defaultdict(list)
    for candidate in pool:
        score = passage_quality(candidate["text"])
        if score:
            by_book[candidate["document_id"]].append((score, candidate))
    if not by_book:
        return None

    best_by_book = {}
    for document_id, scored in by_book.items():
        best_score = max(score for score, _ in scored)
        best_by_book[document_id] = [
            candidate for score, candidate in scored if score >= best_score - 12
        ]

    books = sorted(best_by_book)
    weights = [
        max(1, max(passage_quality(item["text"]) for item in best_by_book[book]) - 50)
        for book in books
    ]
    selected_book = random.choices(books, weights=weights, k=1)[0]
    return random.choice(best_by_book[selected_book])
