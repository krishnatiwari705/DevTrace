
"""Bounded chunking for curated CI/CD knowledge documents."""

from __future__ import annotations

from dataclasses import dataclass

from devtrace.knowledge.ci_cd_guides import KnowledgeDocument


MAX_CHUNK_CHARACTERS = 1_200
CHUNK_OVERLAP_CHARACTERS = 150


@dataclass(frozen=True)
class KnowledgeChunk:
    """A bounded knowledge chunk with its original document metadata."""

    chunk_id: str
    document_id: str
    category: str
    title: str
    source: str
    content: str


class KnowledgeChunker:
    """Split curated knowledge into bounded, metadata-preserving chunks."""

    def __init__(
        self,
        *,
        chunk_size: int = MAX_CHUNK_CHARACTERS,
        overlap: int = CHUNK_OVERLAP_CHARACTERS,
    ) -> None:
        if chunk_size < 1:
            raise ValueError("chunk_size must be positive")
        if overlap < 0 or overlap >= chunk_size:
            raise ValueError("overlap must be non-negative and smaller than chunk_size")

        self._chunk_size = chunk_size
        self._overlap = overlap

    def split(
        self,
        documents: tuple[KnowledgeDocument, ...],
    ) -> list[KnowledgeChunk]:
        """Split documents without losing category or source metadata."""
        chunks: list[KnowledgeChunk] = []

        for document in documents:
            self._validate_document(document)

            content = document["content"].strip()
            start = 0
            chunk_index = 0

            while start < len(content):
                end = min(start + self._chunk_size, len(content))

                if end < len(content):
                    boundary = content.rfind(" ", start, end)
                    if boundary > start:
                        end = boundary

                chunk_content = content[start:end].strip()

                if chunk_content:
                    chunks.append(
                        KnowledgeChunk(
                            chunk_id=f"{document['document_id']}:{chunk_index}",
                            document_id=document["document_id"],
                            category=document["category"],
                            title=document["title"],
                            source=document["source"],
                            content=chunk_content,
                        )
                    )
                    chunk_index += 1

                if end >= len(content):
                    break

                start = max(start + 1, end - self._overlap)

        return chunks

    @staticmethod
    def _validate_document(document: KnowledgeDocument) -> None:
        """Reject malformed source documents before indexing."""
        required = ("document_id", "category", "title", "content", "source")

        if not isinstance(document, dict):
            raise ValueError("Knowledge document must be a dictionary")

        if any(
            not isinstance(document.get(field), str)
            or not document[field].strip()
            for field in required
        ):
            raise ValueError("Knowledge document contains missing or invalid fields")
