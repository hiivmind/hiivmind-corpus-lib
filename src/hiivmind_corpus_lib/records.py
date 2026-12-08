"""The corpus's records as one document store (agent-tools records): index entries, graph concepts and relationships.

`CORPUS.get`, `list`, `apply` and `validate` take the corpus directory. A batch is saved through `store.save`, which
also renders `index.md`; `save` stamps each changed document's meta. A new entry is the pending entry a file git
added gets; a new relationship's origin is `manual` unless given. `validate` is the graph's six rules.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast

from agent_tools.records import Collection, Document, DocumentStore, Issue, Key

from . import graph as graph_module
from . import index as index_module
from . import schema, store
from .corpus import Corpus
from .errors import InvalidFile
from .graph import Concept, Graph, GraphMeta, Relationship
from .index import Entry, IndexMeta
from .sources.capability import by_section, pending_entry


class SchemaCodec:
    """A corpus type's records as its file writes them: `schema.mapping` out, `schema.read` in, unknown keys kept."""

    def __init__(self, type: type, file: str) -> None:
        self.fields = frozenset(f.metadata.get("key", f.name) for f in dataclasses.fields(type) if f.name != "extra")
        self._type = type
        self._file = file

    def to_data(self, record: Any) -> dict[str, Any]:
        return schema.mapping(record)

    def from_data(self, data: dict[str, Any], where: str) -> Any:
        try:
            return schema.read(self._type, data, self._file)
        except InvalidFile as error:
            raise ValueError(error.detail) from None


def document_store(clock: Callable[[], datetime] | None = None) -> DocumentStore:
    """The corpus's store; `clock` is the corpus's (the time now, by default)."""

    def opened(root: Path) -> Corpus:
        return Corpus.open(root, clock=clock)

    def load(root: Path) -> dict[str, Any]:
        corpus = opened(root)
        graph = corpus.graph._load() if corpus.graph.exists() else Graph(schema_version=2)
        return {"index": corpus.index.load(), "graph": graph}

    def save(root: Path, changed: dict[str, Any]) -> tuple[str, ...]:
        corpus = opened(root)
        now = corpus.now()
        index, graph = changed.get("index"), changed.get("graph")
        if index is not None:
            index = replace(index, meta=replace(index.meta or IndexMeta(), generated_at=now))
        if graph is not None:
            graph = replace(graph, meta=replace(
                graph.meta or GraphMeta(), generated_at=now, concept_count=len(graph.concepts or {}),
                relationship_count=len(graph.relationships or ())))
        return store.save(corpus, index=index, graph=graph)

    def rules(root: Path) -> list[Issue]:
        corpus = opened(root)
        if not corpus.graph.exists():
            return []
        return [Issue("graph", i.rule, cast(Literal["error", "warning"], i.severity), i.detail)
                for i in corpus.graph.validate().issues]

    def pending(values: dict[str, Any], key: Key, root: Path) -> dict[str, Any]:
        if "source" not in values or "path" not in values:
            raise ValueError("a new entry needs source and path")
        corpus = opened(root)
        entry = pending_entry(values["source"], values["path"], corpus.now(), by_section(corpus.config.load()))
        if entry.id != key:  # another key would be a second entry for the same file
            raise ValueError(f"source {entry.source} and path {entry.path} make the id {entry.id}")
        return {**schema.mapping(entry), **values}

    def manual(values: dict[str, Any], key: Key, root: Path) -> dict[str, Any]:
        return {"origin": "manual", **values}

    return DocumentStore(
        documents=(
            Document("index", (
                Collection("entries", Entry, key="id", codec=SchemaCodec(Entry, index_module.FILE), derive=pending),
            )),
            Document("graph", (
                Collection("concepts", Concept, shape="map", codec=SchemaCodec(Concept, graph_module.FILE)),
                Collection("relationships", Relationship, key=("from", "type", "to"),
                           codec=SchemaCodec(Relationship, graph_module.FILE), derive=manual),
            )),
        ),
        load=load,
        save=save,
        rules=rules,
    )


CORPUS = document_store()
