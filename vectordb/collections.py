from __future__ import annotations

import re

from config.providers import LEGACY_EMBEDDING_REF


def collection_name(user_hash: str, embedding_ref: str) -> str:
    """Uma colecao por usuario e modelo de embedding. O modelo legado mantem o nome antigo."""
    if embedding_ref == LEGACY_EMBEDDING_REF:
        return user_hash
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", embedding_ref)
    return f"{user_hash}__{slug}"
