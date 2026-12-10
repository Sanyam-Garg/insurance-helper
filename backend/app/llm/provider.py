from __future__ import annotations

import logging
from typing import Protocol, TypeVar

import ollama
from pydantic import BaseModel

from app.config import get_settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMProvider(Protocol):
    async def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    async def generate_json(self, system_prompt: str, user_prompt: str, schema: type[T]) -> T: ...


class OllamaProvider:
    def __init__(
        self,
        base_url: str | None = None,
        chat_model: str | None = None,
        embed_model: str | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = base_url or settings.ollama_base_url
        self.chat_model = chat_model or settings.ollama_chat_model
        self.embed_model = embed_model or settings.ollama_embed_model
        self.client = ollama.AsyncClient(host=self.base_url)

    async def embed_texts(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        if not texts:
            return []
        embeddings: list[list[float]] = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = await self.client.embed(model=self.embed_model, input=batch)
            embeddings.extend(resp.embeddings)
        return embeddings

    async def generate_json(self, system_prompt: str, user_prompt: str, schema: type[T]) -> T:
        resp = await self.client.chat(
            model=self.chat_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            format=schema.model_json_schema(),
            options={"temperature": 0.0, "num_ctx": 6144, "num_predict": 900},
        )
        return schema.model_validate_json(resp.message.content)


def get_llm_provider() -> LLMProvider:
    settings = get_settings()
    if settings.llm_provider == "ollama":
        return OllamaProvider()
    raise ValueError(f"Unsupported LLM_PROVIDER: {settings.llm_provider}")
