# Install dependencies: pip install requests beautifulsoup4 lxml chromadb
# Optional custom model example: pip install sentence-transformers
"""Persistent ChromaDB embeddings and semantic search for product listings."""

import importlib
import json
import logging
import math
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Union

from data_acquisition.storage.database import STORE_PREFIX_ALIASES, STORE_PREFIXES


LOGGER = logging.getLogger(__name__)
DEFAULT_CHROMA_PATH = Path(__file__).with_name("chroma_db")
COLLECTION_NAME = "electronics_products"
ChromaPath = Union[str, Path]


class ChromaDBUnavailableError(RuntimeError):
    """Raised when the optional ChromaDB dependency is not installed."""


def _clean_text(value: Any) -> Optional[str]:
    """Convert optional values to trimmed, collapsed text."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text or None


def _store_scoped_id(product_id: str, website: str) -> str:
    """Keep vector IDs distinct across stores, even for caller-supplied raw IDs."""
    prefix = STORE_PREFIXES.get(website.casefold())
    if prefix is None:
        words = re.findall(r"[A-Za-z0-9]+", website)
        prefix = "".join(word[0] for word in words).upper()
    accepted_prefixes = (prefix,) + STORE_PREFIX_ALIASES.get(
        website.casefold(), ()
    )
    if any(
        product_id.upper().startswith(accepted_prefix + "_")
        for accepted_prefix in accepted_prefixes
    ):
        return product_id
    return "{}_{}".format(prefix or "STORE", product_id)


def _format_specifications(value: Any) -> List[str]:
    """Format specifications as readable lines for embedding documents."""
    if value is None:
        return []
    if isinstance(value, Mapping):
        lines = []
        for key in sorted(value, key=lambda item: str(item).casefold()):
            spec_value = _clean_text(value[key])
            if spec_value is not None:
                lines.append("{}: {}".format(_clean_text(key) or "Specification", spec_value))
        return lines
    if isinstance(value, (list, tuple, set)):
        return [
            "Specification: {}".format(text)
            for item in value
            if (text := _clean_text(item)) is not None
        ]
    text = _clean_text(value)
    if text is None:
        return []
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return ["Specifications: {}".format(text)]
    if isinstance(parsed, Mapping):
        return _format_specifications(parsed)
    return ["Specifications: {}".format(text)]


def build_product_document(product: Mapping[str, Any]) -> str:
    """Create readable semantic-search text from a product record."""
    if not isinstance(product, Mapping):
        raise TypeError("product must be a mapping")

    title = _clean_text(
        product.get("title")
        or product.get("display_title")
        or product.get("raw_title")
    )
    brand = _clean_text(product.get("brand"))
    category = _clean_text(product.get("category"))
    model_id = _clean_text(product.get("model_id"))
    variant_id = _clean_text(product.get("variant_id"))

    lines: List[str] = []
    if title is not None:
        lines.append(title)
    if brand is not None:
        lines.append("Brand: {}".format(brand))
    if category is not None:
        lines.append("Category: {}".format(category))
    if model_id is not None:
        lines.append("Model: {}".format(model_id))
    if variant_id is not None:
        lines.append("Variant: {}".format(variant_id))
    lines.extend(_format_specifications(product.get("specifications")))

    document = "\n".join(lines)
    if not document:
        raise ValueError("A product needs a title or other descriptive fields.")
    return document


def _load_chromadb() -> Any:
    """Import ChromaDB only when a vector-store operation is requested."""
    try:
        return importlib.import_module("chromadb")
    except ImportError as error:
        raise ChromaDBUnavailableError(
            "ChromaDB is not available in this Python environment. Install it with "
            "'pip install chromadb', then rerun the pipeline."
        ) from error


def _default_embedding_function() -> Any:
        """Create Chroma's built-in ONNX embedding function."""
        try:
            embedding_module = importlib.import_module(
                "chromadb.utils.embedding_functions"
            )
        except ImportError as error:
            raise ChromaDBUnavailableError(
                "The installed ChromaDB package does not provide its default "
                "embedding function; upgrade ChromaDB or pass a custom function."
            ) from error
        embedding_factory = getattr(embedding_module, "DefaultEmbeddingFunction", None)
        if not callable(embedding_factory):
            raise ChromaDBUnavailableError(
                "The installed ChromaDB package does not provide its default "
                "embedding function; upgrade ChromaDB or pass a custom function."
            )
        try:
            return embedding_factory()
        except ImportError as error:
            raise ChromaDBUnavailableError(
                "ChromaDB's default embedding runtime is unavailable in this "
                "Python environment; use a supported Python version or pass a "
                "custom embedding function."
            ) from error


def get_collection(
    persist_directory: ChromaPath = DEFAULT_CHROMA_PATH,
    collection_name: str = COLLECTION_NAME,
    embedding_function: Optional[Any] = None,
) -> Any:
    """Open or create the persistent product collection.

    By default, ChromaDB's built-in embedding function is used. To swap models,
    pass a Chroma-compatible embedding function here and use that same function
    when querying. For example, SentenceTransformerEmbeddingFunction requires
    the optional ``sentence-transformers`` package.
    """
    chromadb = _load_chromadb()
    if embedding_function is None:
        embedding_function = _default_embedding_function()

    path = Path(persist_directory)
    path.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(path))
    return client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},
        embedding_function=embedding_function,
    )


def _product_metadata(
    product: Mapping[str, Any],
) -> Dict[str, Union[str, int, float, bool]]:
    """Return Chroma-compatible scalar metadata for a product listing."""
    metadata: Dict[str, Union[str, int, float, bool]] = {}
    fields = {
        "title": product.get("title") or product.get("display_title"),
        "brand": product.get("brand"),
        "category": product.get("category"),
        "variant_id": product.get("variant_id"),
        "website": product.get("website"),
        "source_type": product.get("source_type"),
        "product_url": product.get("product_url") or product.get("url"),
        "model_id": product.get("model_id"),
        "availability": product.get("availability"),
    }
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, bool):
            metadata[key] = value
        elif isinstance(value, (int, float)):
            number = float(value)
            if math.isfinite(number):
                metadata[key] = number
        else:
            cleaned = _clean_text(value)
            if cleaned is not None:
                metadata[key] = cleaned
    return metadata


def upsert_product_embeddings(
    products: Iterable[Mapping[str, Any]],
    collection: Optional[Any] = None,
    persist_directory: ChromaPath = DEFAULT_CHROMA_PATH,
    collection_name: str = COLLECTION_NAME,
    embedding_function: Optional[Any] = None,
) -> int:
    """Upsert product documents using store-scoped product IDs.

    Records without an ID or usable document are logged and skipped. The return
    value is the number of unique records sent to ChromaDB.
    """
    prepared: Dict[str, Dict[str, Any]] = {}
    for product in products:
        if not isinstance(product, Mapping):
            LOGGER.warning("Skipping non-mapping product for vector storage: %r.", product)
            continue
        product_id = _clean_text(product.get("product_id"))
        if product_id is None:
            LOGGER.warning("Skipping vector record without product_id: %r.", product)
            continue
        website = _clean_text(product.get("website"))
        if website is None:
            LOGGER.warning(
                "Skipping vector record %s without a store/website.", product_id
            )
            continue
        product_id = _store_scoped_id(product_id, website)
        try:
            document = build_product_document(product)
        except (TypeError, ValueError):
            LOGGER.exception(
                "Could not build an embedding document for product %s; skipping it.",
                product_id,
            )
            continue
        prepared[product_id] = {
            "document": document,
            "metadata": _product_metadata(product),
        }

    if not prepared:
        return 0

    target = (
        collection
        if collection is not None
        else get_collection(
            persist_directory=persist_directory,
            collection_name=collection_name,
            embedding_function=embedding_function,
        )
    )
    target.upsert(
        ids=list(prepared),
        documents=[entry["document"] for entry in prepared.values()],
        metadatas=[entry["metadata"] for entry in prepared.values()],
    )
    LOGGER.info("Upserted %d product document(s) to ChromaDB.", len(prepared))
    return len(prepared)


def search_similar_products(
    query: str,
    n_results: int = 5,
    collection: Optional[Any] = None,
    persist_directory: ChromaPath = DEFAULT_CHROMA_PATH,
    collection_name: str = COLLECTION_NAME,
    embedding_function: Optional[Any] = None,
    where: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Return nearest product documents and metadata for a natural-language query.

    ChromaDB's returned ``distance`` is smaller for more similar results when
    the collection uses cosine distance.
    """
    normalized_query = _clean_text(query)
    if normalized_query is None:
        raise ValueError("query must not be empty")
    if n_results < 1:
        raise ValueError("n_results must be at least 1")

    target = (
        collection
        if collection is not None
        else get_collection(
            persist_directory=persist_directory,
            collection_name=collection_name,
            embedding_function=embedding_function,
        )
    )
    query_options: Dict[str, Any] = {
        "query_texts": [normalized_query],
        "n_results": n_results,
    }
    if where is not None:
        query_options["where"] = dict(where)
    result = target.query(**query_options)

    ids = result.get("ids", [[]])[0]
    documents = result.get("documents", [[]])[0] or []
    metadatas = result.get("metadatas", [[]])[0] or []
    distances = result.get("distances", [[]])[0] or []
    matches: List[Dict[str, Any]] = []
    for index, product_id in enumerate(ids):
        matches.append(
            {
                "product_id": product_id,
                "document": documents[index] if index < len(documents) else None,
                "metadata": metadatas[index] if index < len(metadatas) else {},
                "distance": distances[index] if index < len(distances) else None,
            }
        )
    return matches


if __name__ == "__main__":
    sample_products = [
        {
            "product_id": "AMZ_DEMO_001",
            "title": "HP Laptop 15",
            "brand": "HP",
            "category": "laptop",
            "specifications": {
                "Processor": "Intel Core i5",
                "RAM": "16GB",
                "Storage": "512GB SSD",
            },
            "website": "Amazon India Electronics",
            "price": 52999.0,
            "availability": "In Stock",
        }
    ]
    chromadb = _load_chromadb()
    collection = chromadb.EphemeralClient().get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
        embedding_function=_default_embedding_function(),
    )
    count = upsert_product_embeddings(sample_products, collection=collection)
    matches = search_similar_products(
        "HP laptop with Intel i5 and 16GB RAM",
        collection=collection,
    )
    assert matches
    assert "price" not in matches[0]["metadata"]
    assert "rating" not in matches[0]["metadata"]
    print(json.dumps({"upserted": count, "matches": matches}, indent=2))
