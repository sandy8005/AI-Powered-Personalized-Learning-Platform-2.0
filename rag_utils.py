import os
import json
import logging
import numpy as np
import faiss

logger = logging.getLogger(__name__)

INDEX_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "knowledge_base.index")
CORPUS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "knowledge_base_corpus.json")


class RagRetriever:
    """
    Proper retriever class compatible with apps.py
    """

    def __init__(self):
        self.index = None
        self.corpus = None
        self.initialized = False

    def initialize(self):
        """
        Called by AppConfig.ready() when Django starts.
        Loads FAISS index + corpus into memory.
        """
        try:
            if not os.path.exists(INDEX_PATH) or not os.path.exists(CORPUS_PATH):
                logger.warning("RAG index or corpus file missing. RAG disabled.")
                return

            
            self.index = faiss.read_index(INDEX_PATH)

        
            with open(CORPUS_PATH, "r", encoding="utf-8") as f:
                self.corpus = json.load(f)

            if len(self.corpus) != self.index.ntotal:
                logger.error("Corpus and FAISS index sizes do not match. RAG disabled.")
                return

            self.initialized = True
            logger.info("RAG initialized successfully.")

        except Exception as e:
            logger.error(f"Failed to initialize RAG: {e}", exc_info=True)
            self.initialized = False

    def retrieve_relevant_context(self, query: str, top_k: int = 5):
        """
        Retrieves the top K relevant text chunks for the query.
        """
        if not self.initialized:
            logger.warning("RAG is disabled or not initialized. Returning no context.")
            return ""

        try:
            from sentence_transformers import SentenceTransformer
            model = SentenceTransformer("all-MiniLM-L6-v2")
            embedding = model.encode([query], convert_to_tensor=False).astype("float32")

            distances, indices = self.index.search(np.array(embedding), top_k)

            retrieved_chunks = []
            for idx in indices[0]:
                if idx < len(self.corpus):
                    retrieved_chunks.append(self.corpus[idx])

            return "\n\n".join(retrieved_chunks)

        except Exception as e:
            logger.error(f"RAG retrieval error: {e}", exc_info=True)
            return ""



rag_retriever = RagRetriever()



