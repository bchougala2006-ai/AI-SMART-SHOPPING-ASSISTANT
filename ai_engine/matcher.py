"""Semantic product search with explicit product-specification validation."""

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any


_SPEC_ALIASES = {
    "brand": ("brand", "brand_name", "manufacturer"),
    "model": ("model_number", "model_no", "model", "model_name", "product_model"),
    "processor": ("processor", "processor_model", "cpu", "cpu_model", "chipset"),
    "ram": ("ram", "ram_gb", "memory", "memory_ram", "memory_gb"),
    "storage": ("storage", "storage_gb", "storage_capacity", "capacity", "disk"),
    "screen_size": (
        "screen_size",
        "screen_size_inches",
        "screen_inches",
        "display_size",
        "display_size_inches",
        "display",
    ),
}
_PROCESSOR_PATTERN = re.compile(
    r"\b(?:intel\s+)?(?:(?:core\s+)?ultra\s+[3579](?:\s+\d{3,5}[a-z]{0,2})?"
    r"|(?:core\s+)?i[3579](?:[- ]?\d{4,5}[a-z]{0,2})?)"
    r"|\b(?:amd\s+)?ryzen\s+[3579](?:\s+\d{4}[a-z]{0,2})?",
    re.IGNORECASE,
)


def _as_text(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return None
    text = str(value).strip()
    return text or None


def _structured_value(record: Mapping[str, Any], spec: str) -> str | None:
    for key in _SPEC_ALIASES[spec]:
        value = _as_text(record.get(key))
        if value is not None:
            if (
                spec == "ram"
                or key.endswith("_gb")
            ) and re.fullmatch(r"\d+(?:\.\d+)?", value):
                return f"{value} GB"
            return value
    return None


def _extract_spec(text: str, spec: str) -> str | None:
    if spec == "processor":
        match = _PROCESSOR_PATTERN.search(text)
        return match.group(0).strip() if match else None
    if spec == "ram":
        patterns = (
            r"\b(\d{1,3}\s*(?:gb|gib))\s*(?:ddr[345]\s*)?(?:ram|memory)\b",
            r"\b(?:ram|memory)\s*[:=]?\s*(\d{1,3}\s*(?:gb|gib))\b",
        )
    elif spec == "storage":
        patterns = (
            r"\b(?:storage|ssd|hdd|nvme|disk)\s*[:=]?\s*(\d+(?:\.\d+)?\s*(?:tb|gb|gib|tib))\b",
            r"\b(\d+(?:\.\d+)?\s*(?:tb|gb|gib|tib))\s*(?:ssd|hdd|nvme|storage|disk)\b",
        )
    elif spec == "screen_size":
        match = re.search(
            r"\b(\d{1,2}(?:\.\d+)?)\s*(?:-?\s*(?:inch(?:es)?|in\.))\b",
            text,
            re.IGNORECASE,
        )
        return match.group(1) if match else None
    else:
        return None

    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return re.sub(r"\s+", "", match.group(1)).upper()
    return None


def _normalise(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def _capacity_gb(value: str) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)\s*(tib|tb|gib|gb)\b", value, re.IGNORECASE)
    if not match:
        return None
    amount = float(match.group(1))
    unit = match.group(2).casefold()
    return amount * 1024 if unit in ("tb", "tib") else amount


def _normalise_processor(value: str) -> str:
    value = re.sub(r"^(?:intel|amd)\s+", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^core\s+", "", value, flags=re.IGNORECASE)
    return _normalise(value)


def _same_spec(spec: str, requested: str, candidate: str) -> bool:
    if spec in ("ram", "storage"):
        requested_capacity = _capacity_gb(requested)
        candidate_capacity = _capacity_gb(candidate)
        if requested_capacity is not None and candidate_capacity is not None:
            return math.isclose(requested_capacity, candidate_capacity, rel_tol=0.0, abs_tol=0.01)
    if spec == "processor":
        return _normalise_processor(requested) == _normalise_processor(candidate)
    if spec == "screen_size":
        requested_size = re.search(r"\d+(?:\.\d+)?", requested)
        candidate_size = re.search(r"\d+(?:\.\d+)?", candidate)
        if requested_size and candidate_size:
            return math.isclose(
                float(requested_size.group()), float(candidate_size.group()), rel_tol=0.0, abs_tol=0.1
            )
    return _normalise(requested) == _normalise(candidate)


def _query_specifications(
    query: str,
    products: Sequence[Mapping[str, Any]],
    requested: Mapping[str, Any] | None,
) -> dict[str, str]:
    specifications: dict[str, str] = {}
    if requested is not None:
        for key, value in requested.items():
            canonical_key = (
                next(
                    (name for name, aliases in _SPEC_ALIASES.items() if key.casefold() in aliases),
                    None,
                )
                if isinstance(key, str)
                else None
            )
            text = _as_text(value)
            if canonical_key is not None and text is not None:
                specifications[canonical_key] = text

    for spec in ("processor", "ram", "storage", "screen_size"):
        if spec not in specifications:
            value = _extract_spec(query, spec)
            if value is not None:
                specifications[spec] = value

    query_normalised = _normalise(query)
    for spec in ("brand", "model"):
        if spec in specifications:
            continue
        mentioned = {
            value
            for product in products
            if (value := _structured_value(product, spec)) is not None
            and _normalise(value)
            and _normalise(value) in query_normalised
        }
        if len(mentioned) == 1:
            specifications[spec] = mentioned.pop()
    return specifications


def _candidate_specification(product: Mapping[str, Any], document: str, spec: str) -> str | None:
    value = _structured_value(product, spec)
    if value is not None:
        return value
    title = _as_text(product.get("title")) or _as_text(product.get("name")) or ""
    return _extract_spec(f"{title} {document}", spec)


def _similarity(distance: float, metric: str) -> float:
    if not math.isfinite(distance):
        raise ValueError("ChromaDB returned a non-finite distance")
    if metric == "l2":
        score = 1.0 / (1.0 + max(distance, 0.0))
    elif metric in ("cosine", "ip"):
        score = 1.0 - distance
    else:
        raise ValueError(f"Unsupported ChromaDB distance metric: {metric}")
    return min(1.0, max(0.0, score))


def _embed_query(embedding_model: Any, query: str) -> list[float]:
    if hasattr(embedding_model, "encode"):
        embeddings = embedding_model.encode([query])
    elif callable(embedding_model):
        embeddings = embedding_model([query])
    else:
        raise TypeError("embedding_model must expose encode() or be callable")

    if hasattr(embeddings, "tolist"):
        embeddings = embeddings.tolist()
    if not isinstance(embeddings, Sequence) or not embeddings:
        raise ValueError("The embedding model returned no embeddings")

    embedding = embeddings[0]
    if hasattr(embedding, "tolist"):
        embedding = embedding.tolist()
    if not isinstance(embedding, Sequence) or not embedding:
        raise ValueError("The embedding model returned an invalid query embedding")
    vector = [float(value) for value in embedding]
    if not all(math.isfinite(value) for value in vector):
        raise ValueError("The embedding model returned a non-finite query embedding")
    return vector


def _classify_match(
    query: str,
    product: Mapping[str, Any],
    score: float,
    comparison: Mapping[str, Mapping[str, str | None]],
) -> str:
    mismatches = {
        spec for spec, result in comparison.items() if result["status"] == "mismatch"
    }
    if "brand" in mismatches:
        return "related_product"
    if mismatches:
        return "similar_variant"

    model_result = comparison.get("model")
    if model_result is not None and model_result["status"] == "match":
        return "exact_match"

    title = _as_text(product.get("title")) or _as_text(product.get("name"))
    if title and _normalise(title) == _normalise(query):
        return "exact_match"

    if score < 0.35:
        return "related_product"
    return "similar_variant"


def match_products(
    query: str,
    collection: Any,
    embedding_model: Any,
    n_results: int = 10,
    min_similarity: float = 0.0,
    specifications: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Find relevant products and annotate vector and specification matches.

    ``embedding_model`` may be a SentenceTransformer-like object with
    ``encode(list[str])`` or a callable accepting a list of texts. Results
    contain the original Chroma metadata under ``product`` and a
    ``match_type`` of ``exact_match``, ``similar_variant``, or
    ``related_product``.
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    if isinstance(n_results, bool) or not isinstance(n_results, int) or n_results < 1:
        raise ValueError("n_results must be a positive integer")
    if (
        isinstance(min_similarity, bool)
        or not isinstance(min_similarity, (int, float))
        or not math.isfinite(min_similarity)
        or not 0.0 <= min_similarity <= 1.0
    ):
        raise ValueError("min_similarity must be between 0 and 1")

    query = query.strip()
    response = collection.query(
        query_embeddings=[_embed_query(embedding_model, query)],
        n_results=n_results,
        include=["metadatas", "documents", "distances"],
    )
    ids = response["ids"][0]
    metadatas = response.get("metadatas")
    documents = response.get("documents")
    distances = response.get("distances")
    metadata_rows = metadatas[0] if metadatas else [None] * len(ids)
    document_rows = documents[0] if documents else [None] * len(ids)
    distance_rows = distances[0] if distances else [None] * len(ids)

    products: list[dict[str, Any]] = []
    for product_id, metadata, document, distance in zip(
        ids, metadata_rows, document_rows, distance_rows
    ):
        product = dict(metadata) if isinstance(metadata, Mapping) else {}
        product_document = document if isinstance(document, str) else ""
        products.append(
            {
                "id": product_id,
                "product": product,
                "document": product_document,
                "distance": float(distance) if distance is not None else None,
            }
        )

    requested_specs = _query_specifications(
        query, [item["product"] for item in products], specifications
    )
    metric = "l2"
    collection_metadata = getattr(collection, "metadata", None)
    if isinstance(collection_metadata, Mapping):
        metric = str(collection_metadata.get("hnsw:space", metric)).casefold()

    results: list[dict[str, Any]] = []
    for item in products:
        distance = item["distance"]
        score = _similarity(distance, metric) if distance is not None else 0.0
        if score < min_similarity:
            continue

        comparison: dict[str, dict[str, str | None]] = {}
        for spec, requested_value in requested_specs.items():
            candidate_value = _candidate_specification(item["product"], item["document"], spec)
            if candidate_value is None:
                status = "unknown"
            else:
                status = (
                    "match"
                    if _same_spec(spec, requested_value, candidate_value)
                    else "mismatch"
                )
            comparison[spec] = {
                "requested": requested_value,
                "candidate": candidate_value,
                "status": status,
            }

        results.append(
            {
                **item,
                "similarity_score": score,
                "specification_comparison": comparison,
                "match_type": _classify_match(
                    query, item["product"], score, comparison
                ),
            }
        )

    results.sort(key=lambda result: result["similarity_score"], reverse=True)
    return results