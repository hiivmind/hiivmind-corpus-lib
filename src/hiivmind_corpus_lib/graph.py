"""`graph.yaml`: concepts, the relationships between them, and the six validation rules."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

from . import schema
from .errors import InvalidFile
from .files import write_set
from .index import Entry, Index
from .markdown import slug
from .schema import _found
from .yamlio import dump_yaml, load_yaml

if TYPE_CHECKING:
    from .corpus import Corpus

FILE = "graph.yaml"
INDEX_FILE = "index.yaml"
RELATIONSHIP_TYPES = ("includes", "depends-on", "see-also", "extends", "contrast-with")
ORIGINS = ("wikilink", "tag", "frontmatter", "manual")
Extra = tuple[tuple[str, Any], ...]


@dataclass(frozen=True)
class Concept:
    label: str | None = None
    description: str | None = None
    tags: tuple[str, ...] | None = None
    entries: tuple[str, ...] | None = None
    entry_count: int | None = None
    extra: Extra = ()


@dataclass(frozen=True)
class Relationship:
    from_: str | None = field(default=None, metadata={"key": "from"})
    to: str | None = None
    type: str | None = None
    origin: str | None = None
    evidence: str | None = None
    extra: Extra = ()


@dataclass(frozen=True)
class GraphMeta:
    generated_at: datetime | None = None
    concept_count: int | None = None
    relationship_count: int | None = None
    extra: Extra = ()


@dataclass(frozen=True)
class Issue:
    severity: str
    rule: str
    detail: str


@dataclass(frozen=True)
class GraphReport:
    concepts: int
    relationships: int
    issues: tuple[Issue, ...]
    valid: bool


@dataclass(frozen=True)
class ConceptSummary:
    id: str
    label: str | None
    description: str | None
    tags: tuple[str, ...]
    entries: int   # how many entries of index.yaml list the concept


@dataclass(frozen=True)
class GraphOverview:
    schema_version: int | None
    concepts: tuple[ConceptSummary, ...]
    relationships: tuple[Relationship, ...]
    meta: GraphMeta | None


@dataclass(frozen=True)
class GraphWrite:
    """What a graph write did: the concepts, relationships (`(from, type, to)`) and members it added and the ones asked
    for that were there already, with the graph's issues after it; or why it wrote nothing, and the errors it would
    have added."""
    ok: bool
    concepts: tuple[str, ...] = ()
    relationships: tuple[tuple[str, str, str], ...] = ()
    existing: tuple[tuple[str, str, str], ...] = ()
    members: tuple[str, ...] = ()
    issues: tuple[Issue, ...] = ()
    reason: str | None = None
    errors: tuple[Issue, ...] = ()


@dataclass(frozen=True)
class Candidate:
    """Two concepts that look related and are not, in concept order, with why."""
    from_: str
    to: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Graph:
    schema_version: int | None = None
    concepts: dict[str, Concept] | None = None
    relationships: tuple[Relationship, ...] | None = None
    meta: GraphMeta | None = None
    extra: Extra = ()

    @classmethod
    def loads(cls, text: str) -> Graph:
        data = load_yaml(text, FILE)
        if not isinstance(data, dict):
            raise InvalidFile(FILE, "", f"the file must be a mapping, found {_found(data)}")
        return schema.read(cls, data, FILE)

    def dumps(self) -> str:
        return dump_yaml(schema.mapping(self))

    def without_entries(self, ids: set[str]) -> Graph:
        """Schema 1: the ids leave each concept's `entries` and `entry_count` follows. Else `self`."""
        return self._with_concept_entries(lambda entries: tuple(e for e in entries if e not in ids))

    def with_entries_merged(self, into: Mapping[str, str]) -> Graph:
        """Schema 1: each id merged away is replaced, once, by the entry it finally went into. Else `self`."""
        def final(entry_id: str) -> str:
            while entry_id in into:
                entry_id = into[entry_id]
            return entry_id

        return self._with_concept_entries(lambda entries: tuple(dict.fromkeys(final(e) for e in entries)))

    def _with_concept_entries(self, rewrite: Callable[[tuple[str, ...]], tuple[str, ...]]) -> Graph:
        if self.schema_version != 1 or self.concepts is None:
            return self
        concepts = {}
        for cid, concept in self.concepts.items():
            if concept.entries is not None:
                kept = rewrite(concept.entries)
                if kept != concept.entries:
                    count = len(kept) if concept.entry_count is not None else None
                    concept = replace(concept, entries=kept, entry_count=count)
            concepts[cid] = concept
        return replace(self, concepts=concepts)


class GraphCapability:
    def __init__(self, corpus: Corpus):
        self._corpus = corpus

    def exists(self) -> bool:
        return (self._corpus.path / FILE).is_file()

    def _load(self) -> Graph:
        return Graph.loads((self._corpus.path / FILE).read_text(encoding="utf-8"))

    def _entries(self) -> tuple[Entry, ...]:
        index_file = self._corpus.path / INDEX_FILE
        return Index.loads(index_file.read_text(encoding="utf-8")).entries if index_file.is_file() else ()

    def overview(self) -> GraphOverview:
        """The concepts in file order, each with how many entries name it; the relationships; the meta."""
        graph = self._load()
        named: dict[str, int] = {}
        for entry in self._entries():
            for cid in entry.concepts or ():
                named[cid] = named.get(cid, 0) + 1
        concepts = tuple(ConceptSummary(cid, c.label, c.description, tuple(c.tags or ()), named.get(cid, 0))
                         for cid, c in (graph.concepts or {}).items())
        return GraphOverview(graph.schema_version, concepts, tuple(graph.relationships or ()), graph.meta)

    def writable(self) -> bool:
        """True when there is no graph.yaml or it is schema version 2: a v1 graph fails the rules after any write."""
        return not self.exists() or self._load().schema_version == 2

    def validate(self) -> GraphReport:
        return self.report(self._load())

    def report(self, graph: Graph) -> GraphReport:
        """The six rules over `graph` and the entries of index.yaml."""
        entries = self._entries()
        concepts, relationships = graph.concepts or {}, graph.relationships or ()
        issues: list[Issue] = []

        def issue(severity: str, rule: str, detail: str) -> None:
            issues.append(Issue(severity, rule, detail))

        # 1. schema
        if graph.schema_version != 2:
            issue("error", "schema", f"schema_version is {graph.schema_version!r}, not 2")
        for cid, concept in concepts.items():
            for name in ("label", "description"):
                if getattr(concept, name) is None:
                    issue("error", "schema", f"concept `{cid}` has no {name}")
        for n, rel in enumerate(relationships, 1):
            for name, value in (("from", rel.from_), ("to", rel.to), ("type", rel.type), ("origin", rel.origin)):
                if not value:
                    issue("error", "schema", f"relationship {n} has no {name}")
        meta = graph.meta or GraphMeta()
        for name in ("generated_at", "concept_count", "relationship_count"):
            if getattr(meta, name) is None:
                issue("error", "schema", f"meta has no {name}")

        # 2. dangling concept references
        named: set[str] = set()
        for entry in entries:
            for cid in entry.concepts or ():
                named.add(cid)
                if cid not in concepts:
                    issue("error", "dangling-concept",
                          f"entry {entry.id} names concept `{cid}`, which graph.yaml lacks")

        # 3. dangling relationships
        for n, rel in enumerate(relationships, 1):
            for end, verb in ((rel.from_, "comes from"), (rel.to, "goes to")):
                if end and end not in concepts:
                    issue("error", "dangling-relationship", f"relationship {n} {verb} `{end}`, which is not a concept")

        # 4. orphan concepts
        for cid in concepts:
            if cid not in named:
                issue("warning", "orphan-concept", f"concept `{cid}` is named by no entry")

        # 5 and 6. the vocabularies
        for n, rel in enumerate(relationships, 1):
            if rel.type and rel.type not in RELATIONSHIP_TYPES:
                issue("warning", "relationship-type", f"relationship {n} uses `{rel.type}`")
        for n, rel in enumerate(relationships, 1):
            if rel.origin and rel.origin not in ORIGINS:
                issue("warning", "origin", f"relationship {n} has origin `{rel.origin}`")

        return GraphReport(len(concepts), len(relationships), tuple(issues),
                           not any(i.severity == "error" for i in issues))

    def add_concept(self, label: str, description: str, tags: Sequence[str], entry_ids: Sequence[str]) -> GraphWrite:
        """Add the concept `slug(label)` with the entries `entry_ids` as members, each keeping its concepts, in one
        write that adds no error to the graph."""
        from agent_tools.records import Operation

        from .records import guarded_apply

        concept_id = slug(label)
        if not concept_id:
            return GraphWrite(ok=False, reason="the label has no letters or digits")
        entries = {e.id: e for e in self._entries()}
        operations = [Operation("create", "graph.concepts", concept_id,
                                {"label": label, "description": description, "tags": list(tags)})]
        members = tuple(dict.fromkeys(entry_ids))
        for entry_id in members:
            had = tuple(entries[entry_id].concepts or ()) if entry_id in entries else ()
            if concept_id not in had:   # an absent entry is refused by the store
                operations.append(Operation("update", "index.entries", entry_id, {"concepts": [*had, concept_id]}))
        applied, issues, added = guarded_apply(self._corpus, operations)
        if not applied.ok:
            return GraphWrite(ok=False, reason=applied.reason, errors=added)
        return GraphWrite(ok=True, concepts=(concept_id,), members=members, issues=issues)

    def add_relationships(self, relationships: Sequence[Mapping[str, str]]) -> GraphWrite:
        """Add each `{from, type, to, evidence?}` with origin `manual` in one write that adds no error to the graph.
        Every item is checked first: an end that is not a concept, or a type outside the vocabulary, refuses them all;
        one the graph has already is reported in `existing`."""
        from agent_tools.records import Operation

        from .records import guarded_apply

        graph = self._load() if self.exists() else Graph(schema_version=2)
        concepts = graph.concepts or {}
        have = {(r.from_, r.type, r.to) for r in graph.relationships or ()}
        new: dict[tuple[str, str, str], str | None] = {}
        existing: dict[tuple[str, str, str], None] = {}
        for item in relationships:
            key = (str(item.get("from")), str(item.get("type")), str(item.get("to")))
            for end in (key[0], key[2]):
                if end not in concepts:
                    return GraphWrite(ok=False, reason=f"{end} is not a concept of this corpus")
            if key[1] not in RELATIONSHIP_TYPES:
                return GraphWrite(ok=False, reason=f"{key[1]} is not a relationship type: {', '.join(RELATIONSHIP_TYPES)}")
            if key in have:
                existing[key] = None
            else:
                new.setdefault(key, item.get("evidence"))
        if not new:
            return GraphWrite(ok=True, existing=tuple(existing), issues=self.report(graph).issues)
        operations = [Operation("create", "graph.relationships", list(key), {"evidence": evidence} if evidence else {})
                      for key, evidence in new.items()]
        applied, issues, added = guarded_apply(self._corpus, operations)
        if not applied.ok:
            return GraphWrite(ok=False, reason=applied.reason, errors=added)
        return GraphWrite(ok=True, relationships=tuple(new), existing=tuple(existing), issues=issues)

    def relationship_candidates(self) -> tuple[Candidate, ...]:
        """Each pair of concepts with no relationship either way that share two tags or more, or whose entries link
        to each other; reasons: the shared tags, then the links from the first's entries, then from the second's."""
        graph = self._load()
        concepts = graph.concepts or {}
        related = {frozenset((r.from_, r.to)) for r in graph.relationships or ()}
        members: dict[str, set[str]] = {cid: set() for cid in concepts}
        entries = self._entries()
        for entry in entries:
            for cid in entry.concepts or ():
                members.get(cid, set()).add(entry.id)
        ids = list(concepts)
        found = []
        for n, first in enumerate(ids):
            for second in ids[n + 1:]:
                if frozenset((first, second)) in related:
                    continue
                reasons: list[str] = []
                shared = [t for t in concepts[first].tags or () if t in (concepts[second].tags or ())]
                if len(shared) >= 2:
                    reasons.append(f"shared tags: {', '.join(shared)}")
                for source, target in ((first, second), (second, first)):
                    reasons += [f"{e.id} links to {to}" for e in entries if e.id in members[source]
                                for to in e.links_to or () if to in members[target] and to != e.id]
                if reasons:
                    found.append(Candidate(first, second, tuple(reasons)))
        return tuple(found)

    def remove_entries(self, ids: Iterable[str]) -> None:
        if not self.exists():
            return
        graph = self._load()
        updated = graph.without_entries(set(ids))
        if updated == graph:
            return
        write_set(self._corpus.path, {FILE: updated.dumps()})
