# Imagem única do backend: serve a API, o worker do Celery e as migrações.
# O que muda entre os serviços é só o comando (ver docker-compose.yml).
FROM python:3.11-slim

# uv instala as dependências travadas em uv.lock (vem do PyPI, sem depender de outro registro de imagens)
RUN pip install --no-cache-dir uv==0.9.15

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=0 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app

WORKDIR /app

# Camada de dependências: só é refeita quando pyproject.toml ou uv.lock mudam
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Código da aplicação
COPY alembic.ini ./
COPY alembic ./alembic
COPY agents ./agents
COPY api ./api
COPY config ./config
COPY db ./db
COPY prompts ./prompts
COPY schemas ./schemas
COPY vectordb ./vectordb
COPY celery_app.py ./

# Pasta dos uploads temporários, compartilhada entre a API e o worker (ver TMPDIR no compose).
# Criada antes do volume para ele herdar o dono correto.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /data/uploads \
    && chown -R app:app /data /app
USER app

EXPOSE 8000

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
