from __future__ import annotations


class BM25Index:
    def __init__(self, *, provider: str = "memory") -> None:
        self.provider = provider

    @classmethod
    def from_config(cls, config: object) -> "BM25Index":
        keyword_index = getattr(config, "keyword_index", None)
        return cls(provider=getattr(keyword_index, "provider", "memory"))

