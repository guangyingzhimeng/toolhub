from __future__ import annotations


class PgVectorIndex:
    def __init__(
        self,
        *,
        dsn: str | None = None,
        collection: str = "tool_cards",
        dimension: int | None = None,
    ) -> None:
        self.dsn = dsn
        self.collection = collection
        self.dimension = dimension

    @classmethod
    def from_config(cls, config: object) -> "PgVectorIndex":
        vector_store = getattr(config, "vector_store", None)
        return cls(
            dsn=getattr(vector_store, "dsn", None),
            collection=getattr(vector_store, "collection", "tool_cards"),
            dimension=getattr(vector_store, "dimension", None),
        )

