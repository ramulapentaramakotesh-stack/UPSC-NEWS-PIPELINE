import re
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from pipeline.config import DEDUP_SIMILARITY_THRESHOLD, NOISE_PATTERNS
from pipeline.schemas import RawArticle

COMPILED_NOISE = [re.compile(p, re.IGNORECASE) for p in NOISE_PATTERNS]


def _is_noise(article: RawArticle) -> bool:
    blob = f"{article.title} {article.summary}"
    return any(pattern.search(blob) for pattern in COMPILED_NOISE)


def filter_and_deduplicate(articles: list[RawArticle]) -> list[RawArticle]:
    cleaned = [a for a in articles if not _is_noise(a)]
    if len(cleaned) <= 1:
        print(f"[Stage 2] {len(cleaned)} candidates survived noise filter.")
        return cleaned

    # Sort highest-priority sources first so Explained/PIB win duplicate merges
    cleaned.sort(key=lambda a: (a.priority, a.published_ts), reverse=True)

    corpus = [f"{a.title} {a.summary}" for a in cleaned]
    tfidf = TfidfVectorizer(stop_words="english", ngram_range=(1, 2)).fit_transform(corpus)
    sim_matrix = cosine_similarity(tfidf)

    kept: list[RawArticle] = []
    dropped_indices: set[int] = set()

    for i, primary in enumerate(cleaned):
        if i in dropped_indices:
            continue
        merged_notes: list[str] = []
        for j in range(i + 1, len(cleaned)):
            if j in dropped_indices:
                continue
            if sim_matrix[i, j] >= DEDUP_SIMILARITY_THRESHOLD:
                dropped_indices.add(j)
                dup = cleaned[j]
                merged_notes.append(f"[{dup.source_name}] {dup.title}: {dup.summary}")

        if merged_notes:
            primary.secondary_context = "\n".join(merged_notes)[:1200]
        kept.append(primary)

    # Cap candidate payload to top 50 so Stage 3 fits in one ultra-cheap batch call
    candidates = kept[:50]
    print(
        f"[Stage 2] {len(articles)} raw -> {len(cleaned)} non-noise -> {len(candidates)} deduplicated candidates."
    )
    return candidates