

import os
import sys
import django
import numpy as np
import faiss
from sentence_transformers import SentenceTransformer
import json
import logging


logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def build_and_save_knowledge_base():
    """
    Reads all course topics from the database, creates vector embeddings using
    a sentence-transformer model, and saves a FAISS index along with the
    original content for fast and accurate retrieval.
    """
    logger.info("Starting the knowledge base build process...")

    
    try:
        
        current_path = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(current_path)
        sys.path.append(project_root)
        
        os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'mysite.settings')
        django.setup()
        
        from myapp.models import CourseTopic
    except Exception as e:
        logger.error(f"Failed to set up Django environment: {e}. Ensure you are running this script from the project root or have configured the environment correctly.")
        return
    

    try:
       
        model = SentenceTransformer('all-MiniLM-L6-v2')
        logger.info("SentenceTransformer model loaded successfully.")

        
        topics = CourseTopic.objects.exclude(explanation__isnull=True).exclude(explanation__exact='').select_related('course_plan')
        
        if not topics:
            logger.warning("No course topics with explanations were found in the database. Aborting build process.")
            return

        logger.info(f"Found {len(topics)} topics with explanations to process.")

        
        content_corpus = []
        for topic in topics:
            text_block = (
                f"Course Name: {topic.course_plan.course_plan_name}\n"
                f"Topic: {topic.main_topic} - {topic.sub_topic}\n"
                f"Explanation: {topic.explanation}"
            )
            content_corpus.append(text_block)

        
        logger.info("Creating vector embeddings for all content. This may take a few moments...")
        embeddings = model.encode(content_corpus, convert_to_tensor=False, show_progress_bar=True)

        
        embedding_dimension = embeddings.shape[1]  
        index = faiss.IndexFlatL2(embedding_dimension)  
        index.add(np.array(embeddings).astype('float32'))  
        logger.info(f"FAISS index created successfully with {index.ntotal} vectors.")

       
        index_path = os.path.join(project_root, 'knowledge_base.index')
        corpus_path = os.path.join(project_root, 'knowledge_base_corpus.json')

        faiss.write_index(index, index_path)
        
        with open(corpus_path, 'w', encoding='utf-8') as f:
            json.dump(content_corpus, f, ensure_ascii=False, indent=4)

        logger.info("Knowledge base build complete!")
        logger.info(f"Files created at: '{index_path}' and '{corpus_path}'")

    except Exception as e:
        logger.error(f"An unexpected error occurred during the build process: {e}", exc_info=True)

if __name__ == "__main__":
    build_and_save_knowledge_base()







