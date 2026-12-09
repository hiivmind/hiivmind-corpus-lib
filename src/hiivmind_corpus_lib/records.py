"""The corpus's records as one document store (agent-tools records): index entries, graph concepts and relationships.

`CORPUS.get`, `list`, `apply` and `validate` take the corpus directory. A batch is saved through `store.save`, which
also renders `index.md`; `save` stamps each changed document's meta. A new entry is the pending entry a file git
added gets; a new relationship's origin is `manual` unless given. `validate` is the graph's six rules.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast

from agent_tools.records import Applied, Collection, Document, DocumentStore, Issue, Key, Operation

from . import graph as graph_module
from . import index as index_module
from . import schema, store
from .corpus import Corpus
from .errors import InvalidFile
from .files import write_set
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


def _graph_issues(corpus: Corpus) -> tuple[graph_module.Issue, ...]:
    """The graph's issues; with no graph.yaml, those of an empty graph (the entries' concepts dangle already)."""
    graph = corpus.graph
    return graph.report(graph._load() if graph.exists() else Graph(schema_version=2)).issues


def _written(corpus: Corpus) -> dict[str, bytes]:
    """The files a save of the store may change, by name, as they are now."""
    return {p.name: p.read_bytes() for p in corpus.path.iterdir()
            if p.is_file() and (p.name in (graph_module.FILE, index_module.FILE)
                                or (p.name.startswith("index") and p.name.endswith(".md")))}


def guarded_apply(corpus: Corpus, operations: Sequence[Operation]) \
        -> tuple[Applied, tuple[graph_module.Issue, ...], tuple[graph_module.Issue, ...]]:
    """Apply `operations` to the corpus's store unless they add an error to the graph's rules. Returns what `apply` did,
    the graph's issues after, and the errors the write added; a write that added one is put back, file by file, as the
    corpus had them, and comes back refused."""
    before = {(i.rule, i.detail) for i in _graph_issues(corpus) if i.severity == "error"}
    files = _written(corpus)
    applied = document_store(corpus.now).apply(corpus.path, operations)
    if not applied.ok:
        return applied, (), ()
    issues = _graph_issues(corpus)
    added = tuple(i for i in issues if i.severity == "error" and (i.rule, i.detail) not in before)
    if not added:
        return applied, issues, ()
    now = _written(corpus)
    write_set(corpus.path, {name: text.decode("utf-8") for name, text in files.items()},
              [name for name in now if name not in files])
    return Applied(ok=False, reason="the write would add errors to the graph"), issues, added
