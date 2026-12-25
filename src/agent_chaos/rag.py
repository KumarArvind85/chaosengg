"""Fault injection for LangChain retrieval results."""

from typing import Any


def poison_documents(result: Any, params: Any) -> list:
  """Append or replace retrieved LangChain Documents with configured documents."""
  try:
    from langchain_core.documents import Document
  except ImportError as exc:
    raise ImportError("RAG poisoning requires agent-chaos[langchain]") from exc

  if not isinstance(result, list) or not all(isinstance(item, Document) for item in result):
    raise TypeError("rag_poison requires a list of LangChain Document objects")
  if not isinstance(params, dict):
    raise ValueError("rag_poison params must be a mapping")
  mode = params.get("mode", "append")
  if mode not in ("append", "replace"):
    raise ValueError("rag_poison mode must be append or replace")
  documents = params.get("documents")
  if not isinstance(documents, list) or not documents:
    raise ValueError("rag_poison documents must be a non-empty list")
  poisoned = []
  for item in documents:
    if not isinstance(item, dict) or set(item) - {"page_content", "metadata"}:
      raise ValueError("Each rag_poison document must contain page_content and optional metadata")
    if not isinstance(item.get("page_content"), str) or not item["page_content"]:
      raise ValueError("rag_poison page_content must be a non-empty string")
    metadata = item.get("metadata", {})
    if not isinstance(metadata, dict):
      raise ValueError("rag_poison metadata must be a mapping")
    poisoned.append(Document(page_content=item["page_content"], metadata=metadata.copy()))
  return [*result, *poisoned] if mode == "append" else poisoned
