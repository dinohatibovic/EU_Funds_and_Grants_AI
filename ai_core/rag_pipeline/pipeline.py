"""
RAG PIPELINE - Retrieval Augmented Generation
==============================================
"""

from ai_core.embeddings.embedding_client import EmbeddingClient
from ai_core.rag_pipeline.grant_visibility import (
    grant_record_from_metadata,
    is_user_visible_grant,
)
from ai_core.vector_store.grant_store import GrantVectorStore
from backend.app.db.migrate import migrate_catalog
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class RAGPipeline:
    """Complete RAG pipeline for grant search."""
    
    def __init__(self):
        """Initialize RAG pipeline."""
        try:
            self.embedding_client = EmbeddingClient()
            migrate_catalog()
            self.db_client = GrantVectorStore()
            self.collection = self.db_client.collection
            logger.info("✅ RAG Pipeline initialized")
        except Exception as e:
            logger.error(f"❌ Error: {e}")
            raise
    
    def search(self, query: str, n_results: int = 5) -> list[dict]:
        """Search for relevant grants."""
        try:
            logger.info(f"🔍 Searching: {query}")
            
            # Generate query embedding
            query_embedding = self.embedding_client.generate_embeddings([query])[0]
            
            # Search the persistent vector store, then keep only confirmed open calls.
            try:
                doc_count = int(self.collection.count())
            except (TypeError, ValueError):
                doc_count = n_results
            retrieve_n = max(doc_count, n_results, 1)
            results = self.collection.query(
                query_embeddings=[query_embedding],
                n_results=retrieve_n
            )

            raw_ids = list(results.get("ids", [[]])[0] or [])
            raw_documents = list(results["documents"][0] or [])
            raw_metadatas = list(results["metadatas"][0] or [])

            visible_hits = []
            for doc_id, doc_text, metadata in zip(
                raw_ids,
                raw_documents,
                raw_metadatas,
            ):
                if is_user_visible_grant(
                    grant_record_from_metadata(metadata)
                ):
                    visible_hits.append(
                        (doc_id, doc_text, metadata or {})
                    )

            # Format results
            formatted_results = []
            for i, (doc_id, doc_text, metadata) in enumerate(
                visible_hits[:n_results]
            ):
                formatted_results.append({
                    "rank": i + 1,
                    "id": doc_id,
                    "title": metadata.get("title", "N/A"),
                    "category": metadata.get("category", "N/A"),
                    "text": doc_text,
                    "relevance": "High" if i < 3 else "Medium"
                })
            
            logger.info(f"✅ Found {len(formatted_results)} results")
            return formatted_results
            
        except Exception as e:
            logger.error(f"❌ Search error: {e}")
            return []
    
    def get_stats(self) -> dict:
        """Get pipeline statistics."""
        return {
            "total_documents": self.collection.count(),
            "model": self.embedding_client.model_name
        }


if __name__ == "__main__":
    try:
        print("\n" + "=" * 70)
        print("RAG PIPELINE TEST")
        print("=" * 70)
        
        pipeline = RAGPipeline()
        
        # Test queries
        queries = [
            "EU funding for AI projects",
            "Grants for startups in Bosnia",
            "Digital transformation support"
        ]
        
        for query in queries:
            print(f"\n📌 Query: {query}")
            print("-" * 70)
            results = pipeline.search(query, n_results=3)
            for result in results:
                print(f"\n   {result['rank']}. {result['title']}")
                print(f"      Category: {result['category']}")
                print(f"      Text: {result['text'][:60]}...")
        
        # Stats
        print("\n" + "=" * 70)
        print("PIPELINE STATISTICS")
        print("=" * 70)
        stats = pipeline.get_stats()
        for key, value in stats.items():
            print(f"{key}: {value}")
        
    except Exception as e:
        logger.error(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
