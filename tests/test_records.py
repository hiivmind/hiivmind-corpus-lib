"""The corpus's document store (agent-tools records): the design's examples E1 to E10 on the Polars corpus."""

import pytest
from agent_tools.records import Applied, Issue, Operation
from support import FIXED, open_corpus

from hiivmind_corpus_lib.graph import Relationship
from hiivmind_corpus_lib.records import document_store
from hiivmind_corpus_lib.sources.capability import pending_entry

STORE = document_store(clock=lambda: FIXED)
NAMES = ("config.yaml", "index.yaml", "index.md", "graph.yaml")
LINK = ["expressions", "see-also", "lazy"]


@pytest.fixture
def corpus(tmp_path):
    return open_corpus(tmp_path)


def files(corpus):
    return {name: (corpus.path / name).read_bytes() for name in NAMES if (corpus.path / name).is_file()}


def refused(corpus, operations, failed, reason):
    before = files(corpus)
    assert STORE.apply(corpus.path, operations) == Applied(ok=False, failed=failed, reason=reason)
    assert files(corpus) == before


def test_e1_a_concept_and_its_entries_in_one_batch(corpus):
    result = STORE.apply(corpus.path, [
        Operation("create", "graph.concepts", "lazy-api",
                  {"label": "Lazy API", "description": "Deferred execution with LazyFrame", "tags": ["lazy"]}),
        Operation("update", "index.entries", "polars:b.md", {"concepts": ["lazy-api"]}),
        Operation("update", "index.entries", "polars:c.md", {"concepts": ["lazy-api", "expressions"]}),
    ])
    assert (result.ok, result.applied, set(result.changed)) == (True, 3, {"graph.yaml", "index.yaml", "index.md"})
    graph = corpus.graph._load()
    assert (graph.concepts["lazy-api"].label, graph.concepts["lazy-api"].tags) == ("Lazy API", ("lazy",))
    assert (graph.meta.generated_at, graph.meta.concept_count, graph.meta.relationship_count) == (FIXED, 2, 0)
    index = corpus.index.load()
    assert {e.id: e.concepts for e in index.entries}["polars:c.md"] == ("lazy-api", "expressions")
    assert index.meta.generated_at == FIXED
    assert corpus.graph.validate().valid


def test_e2_an_existing_concept_is_refused(corpus):
    refused(corpus, [Operation("create", "graph.concepts", "expressions", {"label": "E"})], 0,
            "graph.concepts: expressions exists")


def test_e3_a_refused_operation_writes_nothing(corpus):
    refused(corpus, [Operation("create", "graph.concepts", "streaming", {"label": "Streaming"}),
                     Operation("update", "index.entries", "polars:no-such.md", {"concepts": ["streaming"]})],
            1, "index.entries: polars:no-such.md is absent")


def test_e4_a_targeted_edit_keeps_label_and_tags(corpus):
    assert STORE.apply(corpus.path, [Operation("update", "graph.concepts", "expressions",
                                               {"description": "Expressions and contexts"})]).changed == ("graph.yaml",)
    concept = corpus.graph._load().concepts["expressions"]
    assert (concept.label, concept.description, concept.tags) == ("Expressions", "Expressions and contexts", ("core",))


def test_e5_unknown_field_and_wrong_type(corpus):
    refused(corpus, [Operation("update", "graph.concepts", "expressions", {"colour": "red"})], 0,
            "graph.concepts expressions: unknown field colour")
    refused(corpus, [Operation("update", "graph.concepts", "expressions", {"tags": "lazy"})], 0,
            "graph.concepts expressions: `tags` must be a list, found a string")


def test_e6_a_relationship_by_its_compound_key(corpus):
    assert STORE.apply(corpus.path, [Operation("create", "graph.relationships", LINK, {"evidence": "a.md"})]).ok
    assert corpus.graph._load().relationships == (
        Relationship(from_="expressions", to="lazy", type="see-also", origin="manual", evidence="a.md"),)
    refused(corpus, [Operation("create", "graph.relationships", LINK, {})], 0,
            "graph.relationships: expressions see-also lazy exists")


def test_e7_a_pending_entry_from_source_and_path(corpus):
    result = STORE.apply(corpus.path, [Operation("create", "index.entries", "polars:new.md",
                                                 {"source": "polars", "path": "new.md"})])
    assert set(result.changed) == {"index.yaml", "index.md"}
    assert {e.id: e for e in corpus.index.load().entries}["polars:new.md"] == pending_entry("polars", "new.md", FIXED, False)
    assert "polars:new.md" in corpus.index.stale_ids()


def test_e7_a_new_entry_needs_source_and_path(corpus):
    refused(corpus, [Operation("create", "index.entries", "polars:new.md", {"path": "new.md"})], 0,
            "index.entries polars:new.md: a new entry needs source and path")


def test_e8_validate_is_separate(corpus):
    assert STORE.apply(corpus.path, [Operation("update", "index.entries", "polars:a.md",
                                               {"concepts": ["no-such-concept"]})]).ok
    assert Issue("graph", "dangling-concept", "error",
                 "entry polars:a.md names concept `no-such-concept`, which graph.yaml lacks") in STORE.validate(corpus.path)


def test_e9_reads(corpus):
    assert STORE.get(corpus.path, "graph.concepts", "expressions") == {
        "label": "Expressions", "description": "The expression API", "tags": ["core"]}
    assert STORE.get(corpus.path, "graph.concepts", "nope") is None
    assert [key for key, _ in STORE.list(corpus.path, "index.entries")] == ["polars:a.md", "polars:b.md", "polars:c.md"]
    assert STORE.list(corpus.path, "graph.relationships") == []


def test_e10_key_changes_are_refused(corpus):
    STORE.apply(corpus.path, [Operation("create", "graph.relationships", LINK, {})])
    refused(corpus, [Operation("update", "graph.relationships", LINK, {"type": "extends"})], 0,
            "graph.relationships: type is part of the key; delete and create instead")
    refused(corpus, [Operation("create", "index.entries", "polars:new.md",
                               {"id": "polars:other.md", "source": "polars", "path": "new.md"})], 0,
            "index.entries: id polars:other.md does not match the key polars:new.md")


def test_an_update_keeps_unknown_keys_the_file_had(corpus):
    graph = corpus.path / "graph.yaml"
    graph.write_text(graph.read_text().replace("    label: Expressions\n", "    label: Expressions\n    colour: red\n"))
    assert STORE.apply(corpus.path, [Operation("update", "graph.concepts", "expressions", {"description": "D"})]).ok
    assert corpus.graph._load().concepts["expressions"].extra == (("colour", "red"),)


def test_a_corpus_without_graph_yaml_can_create_its_first_concept(corpus):
    (corpus.path / "graph.yaml").unlink()
    assert STORE.list(corpus.path, "graph.concepts") == []
    assert STORE.validate(corpus.path) == []
    assert STORE.apply(corpus.path, [Operation("create", "graph.concepts", "expressions",
                                               {"label": "Expressions", "description": "The expression API"})]).ok
    graph = corpus.graph._load()
    assert (graph.schema_version, graph.meta.concept_count, list(graph.concepts)) == (2, 1, ["expressions"])


def test_e10_a_new_entry_whose_source_and_path_are_another_id_is_refused(corpus):
    refused(corpus, [Operation("create", "index.entries", "polars:wrong.md", {"source": "polars", "path": "a.md"})], 0,
            "index.entries polars:wrong.md: source polars and path a.md make the id polars:a.md")
