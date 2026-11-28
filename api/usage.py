from __future__ import annotations

from sqlalchemy import func, select

from api.exceptions import UserTokenLimitError
from config.env_settings import get_settings
from db.models import UsageEvent
from db.session import get_session

CHAT = "chat"
EMBEDDING = "embedding"

_LIMITS = {
    CHAT: ("USER_MAX_CHAT_TOKENS", "chat"),
    EMBEDDING: ("USER_MAX_EMBEDDING_TOKENS", "embedding"),
}


class UsageStore:
    def record(self, user_hash: str, kind: str, tokens: int | None) -> None:
        if not tokens or tokens <= 0:
            return
        session = get_session()
        try:
            session.add(UsageEvent(user_hash=user_hash, kind=kind, tokens=int(tokens)))
            session.commit()
        finally:
            session.close()

    def get_total(self, user_hash: str, kind: str) -> int:
        session = get_session()
        try:
            stmt = (
                select(func.coalesce(func.sum(UsageEvent.tokens), 0))
                .where(UsageEvent.user_hash == user_hash)
                .where(UsageEvent.kind == kind)
            )
            return int(session.execute(stmt).scalar_one() or 0)
        finally:
            session.close()

    def ensure_within_limit(self, user_hash: str, kind: str, extra_tokens: int = 0) -> None:
        setting, label = _LIMITS[kind]
        limit = getattr(get_settings(), setting)
        total = self.get_total(user_hash, kind)
        if total >= limit or total + extra_tokens > limit:
            raise UserTokenLimitError(
                f"Limite gratuito de tokens de {label} atingido (token limit exceeded). "
                "Informe sua própria chave de API para continuar."
            )
