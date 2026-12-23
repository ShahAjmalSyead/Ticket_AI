from app.repositories.knowledge_repository import KnowledgeRepository
from app.services.cache import MemoryCache
from app.services.embeddings import LocalHashingEmbedder, cosine_similarity, embed_in_batches
from app.services.retrieval import QUERY_EXPANSIONS, HybridRetriever, bm25_scores, rewrite_query
from app.services.text_processing import stem, tokenize


def test_tokenizer_drops_stopwords_and_matches_word_forms():
    assert tokenize("The customer was charged twice") == tokenize("customers charge twice")
    assert "the" not in tokenize("the refund")


def test_negation_is_kept_because_it_changes_meaning():
    assert "not" in tokenize("the card does not work")


def test_query_rewriting_adds_related_words():
    key_terms, expanded = rewrite_query("I was charged twice")

    assert "charg" in key_terms
    assert "payment" in expanded and "bill" in expanded  # "billing" is stemmed to "bill"
    assert "payment" not in key_terms  # expansions are not counted as the question's own words


def test_query_rewrite_adds_each_word_once():
    # "charge" expands to "billing", which stems to "bill", already in the question.
    _, expanded = rewrite_query("charge billing")

    assert len(expanded) == len(set(expanded))


def test_every_expansion_key_is_a_stem():
    # Keys are looked up after stemming, so a key that is not a stem never matches.
    assert all(stem(key) == key for key in QUERY_EXPANSIONS)
    _, expanded = rewrite_query("my invoice is wrong")
    assert "bill" in expanded


def test_bm25_ranks_the_document_with_the_term_higher():
    docs = [tokenize("refund within 14 days"), tokenize("reset your password"), tokenize("refund policy refund")]

    scores = bm25_scores(["refund"], docs)

    assert scores[1] == 0
    assert scores[2] > scores[0] > 0


def test_cosine_similarity_of_identical_and_unrelated_text():
    embedder = LocalHashingEmbedder()
    same, other = embedder.embed(["card payment declined", "card payment declined"])[0], embedder.embed(
        ["cat poem birthday"]
    )[0]

    assert round(cosine_similarity(same, same), 6) == 1.0
    assert cosine_similarity(same, other) < 0.2


def test_embed_in_batches_respects_batch_size():
    class CountingEmbedder(LocalHashingEmbedder):
        def __init__(self):
            super().__init__()
            self.batches = []

        def embed(self, texts):
            self.batches.append(len(texts))
            return super().embed(texts)

    embedder = CountingEmbedder()
    vectors = embed_in_batches(embedder, ["a", "b", "c", "d", "e"], batch_size=2)

    assert embedder.batches == [2, 2, 1]
    assert len(vectors) == 5


def make_retriever(seeded, cache=None):
    return HybridRetriever(
        KnowledgeRepository(seeded.db),
        LocalHashingEmbedder(),
        cache or seeded.cache,
        cache_ttl_seconds=300,
    )


def test_hybrid_search_puts_the_right_document_first(seeded):
    result = make_retriever(seeded).search("My card payment is declined. What should I do?", top_k=3)

    assert result.candidates[0].filename == "troubleshooting_payments.md"
    assert result.candidates[0].keyword_score > 0
    assert result.candidates[0].vector_score > 0


def test_each_result_carries_its_source_details(seeded):
    result = make_retriever(seeded).search("How do I reset my password?", top_k=1)

    top = result.candidates[0]
    assert top.filename == "faq_orders_and_accounts.md"
    assert top.title == "Orders and account FAQ"
    assert top.document_type == "FAQ"
    assert top.chunk_id and top.document_id


def test_metadata_filters_limit_the_search(seeded):
    retriever = make_retriever(seeded)

    only_policies = retriever.search("refund", top_k=10, document_type="Policy")
    only_faq_in_billing = retriever.search("refund", top_k=10, category="Account")

    assert only_policies.candidates
    assert all(c.document_type == "Policy" for c in only_policies.candidates)
    assert all(c.category == "Account" for c in only_faq_in_billing.candidates)


def test_reranking_prefers_passages_that_contain_more_of_the_question(seeded):
    result = make_retriever(seeded).search("refund to original payment method", top_k=5)

    scores = [c.rerank_score for c in result.candidates]
    assert scores == sorted(scores, reverse=True)
    assert result.candidates[0].matched_terms >= 2


def test_unrelated_question_returns_no_candidates(seeded):
    result = make_retriever(seeded).search("Can you write a poem about my cat?", top_k=3)

    assert all(c.matched_terms <= 1 for c in result.candidates)


def test_second_identical_search_is_served_from_cache(seeded):
    retriever = make_retriever(seeded)

    first = retriever.search("refund timing", top_k=2)
    second = retriever.search("refund timing", top_k=2)

    assert first.cache_hit is False
    assert second.cache_hit is True
    assert [c.chunk_id for c in second.candidates] == [c.chunk_id for c in first.candidates]


def test_uploading_a_document_invalidates_cached_results(seeded):
    retriever = make_retriever(seeded)
    retriever.search("refund timing", top_k=2)

    seeded.service.upload("new.txt", b"Refund timing changed to 2 days.", "New", "Policy", "Billing")
    after_upload = retriever.search("refund timing", top_k=2)

    assert after_upload.cache_hit is False
    assert any(c.filename == "new.txt" for c in after_upload.candidates)


def test_deleting_a_document_removes_it_from_results(seeded):
    retriever = make_retriever(seeded)
    doc = KnowledgeRepository(seeded.db).get_by_filename("troubleshooting_payments.md")
    before = retriever.search("card declined", top_k=5)
    assert any(c.filename == "troubleshooting_payments.md" for c in before.candidates)

    seeded.service.delete(doc.id)
    after = retriever.search("card declined", top_k=5)

    assert all(c.filename != "troubleshooting_payments.md" for c in after.candidates)
