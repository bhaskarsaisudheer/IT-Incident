def reciprocal_rank_fusion(rankings: list[tuple[float, list[str]]], damp: int = 5) -> dict[str, float]:
    """Fuse ordered id lists. `rankings` is (weight, ids best-first)."""
    scores: dict[str, float] = {}
    for weight, doc_ids in rankings:
        seen: set[str] = set()
        for rank, doc_id in enumerate(doc_ids, start=1):
            if not doc_id or doc_id in seen:
                continue
            seen.add(doc_id)
            scores[doc_id] = scores.get(doc_id, 0.0) + weight / (damp + rank)
    return scores
