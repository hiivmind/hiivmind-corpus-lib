"""Graph writes for the authoring nodes (backlog 46): a write adds no error to the graph, or is put back."""

from dataclasses import replace

from agent_tools.records import Operation
from support import open_corpus

from hiivmind_corpus_lib.graph import Candidate, GraphWrite, Issue
from hiivmind_corpus_lib.index import Index
from hiivmind_corpus_lib.records import guarded_apply

WRITTEN = ("graph.yaml", "index.yaml", "index.md")


def files(corpus):
    return {name: (corpus.path / name).read_bytes() for name in WRITTEN if (corpus.path / name).is_file()}


def concepts_of(corpus, entry_id):
    return next(e.concepts for e in corpus.index.load().entries if e.id == entry_id)


def name(corpus, entry_id, concepts):
    index = corpus.index.load()
    entries = tuple(replace(e, concepts=tuple(concepts)) if e.id == entry_id else e for e in index.entries)
    (corpus.path / "index.yaml").write_text(replace(index, entries=entries).dumps(), encoding="utf-8")


def test_add_concept_writes_the_concept_and_its_members(tmp_path):
    corpus = open_corpus(tmp_path)
    result = corpus.graph.add_concept("Lazy API", "Deferred execution with LazyFrame", ["lazy"], ["polars:b.md"])
    assert result == GraphWrite(ok=True, concepts=("lazy-api",), members=("polars:b.md",), issues=result.issues)
    concept = corpus.graph._load().concepts["lazy-api"]
    assert (concept.label, concept.description, concept.tags) == ("Lazy API", "Deferred execution with LazyFrame", ("lazy",))
    assert "lazy-api" in concepts_of(corpus, "polars:b.md")
    assert corpus.graph.validate().valid


def test_a_member_keeps_the_concepts_it_had(tmp_path):
    corpus = open_corpus(tmp_path)
    assert concepts_of(corpus, "polars:a.md") == ("expressions",)
    assert corpus.graph.add_concept("Lazy API", "D", [], ["polars:a.md"]).ok
    assert concepts_of(corpus, "polars:a.md") == ("expressions", "lazy-api")


def test_an_existing_concept_is_refused(tmp_path):
    corpus = open_corpus(tmp_path)
    before = files(corpus)
    assert corpus.graph.add_concept("Expressions", "E", [], []) == GraphWrite(
        ok=False, reason="graph.concepts: expressions exists")
    assert files(corpus) == before


def test_a_label_with_no_letters_or_digits_is_refused(tmp_path):
    assert open_corpus(tmp_path).graph.add_concept("--", "D", [], []) == GraphWrite(
        ok=False, reason="the label has no letters or digits")


def test_an_unknown_member_is_refused_and_nothing_is_written(tmp_path):
    corpus = open_corpus(tmp_path)
    before = files(corpus)
    result = corpus.graph.add_concept("Lazy API", "D", [], ["polars:b.md", "polars:none.md"])
    assert result == GraphWrite(ok=False, reason="index.entries: polars:none.md is absent")
    assert files(corpus) == before


def test_a_graph_with_errors_can_be_written_and_its_errors_are_reported(tmp_path):
    corpus = open_corpus(tmp_path)
    name(corpus, "polars:c.md", ["streaming"])
    error = Issue("error", "dangling-concept", "entry polars:c.md names concept `streaming`, which graph.yaml lacks")
    lazy = corpus.graph.add_concept("Lazy API", "D", [], ["polars:b.md"])
    assert lazy.ok and error in lazy.issues
    streaming = corpus.graph.add_concept("Streaming", "S", [], ["polars:c.md"])
    assert streaming.ok and error not in streaming.issues
    assert corpus.graph.validate().valid


def test_the_first_concept_creates_graph_yaml(tmp_path):
    corpus = open_corpus(tmp_path)
    (corpus.path / "graph.yaml").unlink()
    result = corpus.graph.add_concept("Lazy API", "D", [], ["polars:b.md"])
    assert result.ok   # the entries' dangling `expressions` were there before: they are reported, not blamed on the write
    assert any(i.rule == "dangling-concept" and "expressions" in i.detail for i in result.issues)
    graph = corpus.graph._load()
    assert (graph.schema_version, list(graph.concepts), graph.meta.concept_count) == (2, ["lazy-api"], 1)


def test_a_write_that_adds_an_error_is_put_back(tmp_path):
    corpus = open_corpus(tmp_path)
    before = files(corpus)
    applied, issues, new = guarded_apply(corpus, [
        Operation("create", "graph.concepts", "lazy-api", {"label": "Lazy API", "description": "D"}),
        Operation("update", "index.entries", "polars:c.md", {"concepts": ["ghost"]}),
    ])
    assert (applied.ok, applied.reason) == (False, "the write would add errors to the graph")
    assert [i.detail for i in new] == ["entry polars:c.md names concept `ghost`, which graph.yaml lacks"]
    assert files(corpus) == before


def test_a_refused_first_write_leaves_no_graph_yaml(tmp_path):
    corpus = open_corpus(tmp_path)
    (corpus.path / "graph.yaml").unlink()
    applied, _, new = guarded_apply(corpus, [
        Operation("create", "graph.concepts", "lazy-api", {"label": "Lazy API", "description": "D"}),
        Operation("update", "index.entries", "polars:c.md", {"concepts": ["ghost"]}),
    ])
    assert not applied.ok and new
    assert not (corpus.path / "graph.yaml").exists()
    assert Index.loads((corpus.path / "index.yaml").read_text()).entries[2].concepts == ("expressions",)


SEE_ALSO = {"from": "expressions", "type": "see-also", "to": "lazy-api"}


def with_lazy(tmp_path):
    corpus = open_corpus(tmp_path)
    assert corpus.graph.add_concept("Lazy API", "D", ["lazy"], ["polars:b.md"]).ok
    return corpus


def test_add_relationships_writes_them_with_origin_manual(tmp_path):
    corpus = with_lazy(tmp_path)
    result = corpus.graph.add_relationships([{**SEE_ALSO, "evidence": "polars:a.md"}])
    assert (result.ok, result.relationships, result.existing) == (True, (("expressions", "see-also", "lazy-api"),), ())
    graph = corpus.graph._load()
    [rel] = graph.relationships
    assert (rel.origin, rel.evidence, graph.meta.relationship_count) == ("manual", "polars:a.md", 1)


def test_an_unknown_concept_or_type_is_refused_and_nothing_is_written(tmp_path):
    corpus = with_lazy(tmp_path)
    before = files(corpus)
    assert corpus.graph.add_relationships([SEE_ALSO, {**SEE_ALSO, "to": "streaming"}]) == GraphWrite(
        ok=False, reason="streaming is not a concept of this corpus")
    assert corpus.graph.add_relationships([{**SEE_ALSO, "type": "uses"}]) == GraphWrite(
        ok=False, reason="uses is not a relationship type: includes, depends-on, see-also, extends, contrast-with")
    assert files(corpus) == before


def test_a_relationship_already_there_is_skipped(tmp_path):
    corpus = with_lazy(tmp_path)
    assert corpus.graph.add_relationships([SEE_ALSO]).ok
    before = files(corpus)
    result = corpus.graph.add_relationships([SEE_ALSO])
    assert (result.ok, result.relationships, result.existing) == (True, (), (("expressions", "see-also", "lazy-api"),))
    assert files(corpus) == before


def test_candidates_from_links_between_members(tmp_path):
    corpus = with_lazy(tmp_path)
    assert corpus.graph.relationship_candidates() == (
        Candidate("expressions", "lazy-api", ("polars:a.md links to polars:b.md", "polars:b.md links to polars:a.md")),)


def test_candidates_from_two_shared_tags_and_none_for_related_pairs(tmp_path):
    corpus = open_corpus(tmp_path)
    assert corpus.graph.add_concept("Lazy API", "D", ["core", "fast"], []).ok
    assert corpus.graph.add_concept("Streaming", "S", ["core", "fast"], []).ok
    assert Candidate("lazy-api", "streaming", ("shared tags: core, fast",)) in corpus.graph.relationship_candidates()
    assert corpus.graph.add_relationships([{"from": "streaming", "type": "extends", "to": "lazy-api"}]).ok
    assert [c for c in corpus.graph.relationship_candidates() if {c.from_, c.to} == {"lazy-api", "streaming"}] == []
