
import httpx
import pytest

from devtrace.providers.embeddings import (
    EmbeddingProviderError,
    GeminiEmbeddingProvider,
)


def make_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_embeds_document_with_document_format():
    captured = {}

    def handler(request):
        captured["body"] = request.read().decode()
        return httpx.Response(
            200,
            json={"embedding": {"values": [0.1] * 768}},
        )

    provider = GeminiEmbeddingProvider(
        "test-key",
        client=make_client(handler),
    )

    result = provider.embed_documents(["Docker build failed"])

    assert len(result) == 1
    assert len(result[0]) == 768
    assert "title: none | text: Docker build failed" in captured["body"]


def test_embeds_query_with_search_format():
    captured = {}

    def handler(request):
        captured["body"] = request.read().decode()
        return httpx.Response(
            200,
            json={"embedding": {"values": [0.2] * 768}},
        )

    provider = GeminiEmbeddingProvider(
        "test-key",
        client=make_client(handler),
    )

    result = provider.embed_query("Why did Docker build fail?")

    assert len(result) == 768
    assert "task: search result | query:" in captured["body"]


def test_empty_document_list_returns_empty_list():
    provider = GeminiEmbeddingProvider(
        "test-key",
        client=make_client(
            lambda request: httpx.Response(500)
        ),
    )

    assert provider.embed_documents([]) == []


@pytest.mark.parametrize("text", ["", "   ", None])
def test_rejects_empty_input(text):
    provider = GeminiEmbeddingProvider(
        "test-key",
        client=make_client(
            lambda request: httpx.Response(500)
        ),
    )

    with pytest.raises(EmbeddingProviderError):
        provider.embed_query(text)


def test_rejects_invalid_embedding_dimension():
    provider = GeminiEmbeddingProvider(
        "test-key",
        client=make_client(
            lambda request: httpx.Response(
                200,
                json={"embedding": {"values": [0.1] * 10}},
            )
        ),
    )

    with pytest.raises(EmbeddingProviderError):
        provider.embed_query("Docker build failure")


def test_does_not_expose_api_error_body():
    provider = GeminiEmbeddingProvider(
        "test-key",
        client=make_client(
            lambda request: httpx.Response(
                500,
                text="secret-provider-error",
            )
        ),
    )

    with pytest.raises(EmbeddingProviderError) as error:
        provider.embed_query("Docker build failure")

    assert "secret-provider-error" not in str(error.value)
