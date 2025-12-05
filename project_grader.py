

import os
import re
import json
import tempfile
import logging
from pathlib import Path
from typing import Dict, List, Any, Tuple

try:
    from sentence_transformers import SentenceTransformer, util
    import PyPDF2
    from PIL import Image
    import pytesseract
    import docx
except ImportError:
  
    print("CRITICAL: Required libraries for ProjectGraderV1 not found.")
    print("Please run: pip install sentence-transformers PyPDF2 Pillow pytesseract python-docx")
   
    PYDANTIC_AVAILABLE = False
else:
    PYDANTIC_AVAILABLE = True

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class ModelLoader:
    """Singleton class to ensure the SBERT model is loaded only once."""
    _instance = None
    _model = None
    def __new__(cls):
        if not PYDANTIC_AVAILABLE:
            logger.error("Cannot load model, required libraries are missing.")
            return None
        if cls._instance is None:
            cls._instance = super(ModelLoader, cls).__new__(cls)
            try:
                logger.info("Loading SBERT model for Project Grader...")
                cls._model = SentenceTransformer("all-MiniLM-L6-v2")
                logger.info("SBERT model loaded successfully.")
            except Exception as e:
                logger.error(f"Failed to load SentenceTransformer model: {e}")
                cls._model = None
        return cls._instance
    @property
    def model(self):
        return self._model

class ProjectGradingConfig:
    """Configuration tailored for holistic project evaluation."""
    coherence_weight: float = 0.40
    completeness_weight: float = 0.30
    evidence_weight: float = 0.30

    min_coherence_score: float = 0.40
    min_word_count: int = 250
    max_file_size_mb: int = 25

    def __init__(self):
        if abs(sum([self.coherence_weight, self.completeness_weight, self.evidence_weight]) - 1.0) > 0.01:
            raise ValueError("Project weights must sum to 1.0")


class ProjectGraderV1:
    def __init__(self, config: ProjectGradingConfig = None):
        if not PYDANTIC_AVAILABLE:
            raise RuntimeError("ProjectGraderV1 cannot be initialized. Required libraries are missing.")
        
        self.config = config or ProjectGradingConfig()
        model_loader = ModelLoader()
        if not model_loader:
             raise RuntimeError("ModelLoader failed to initialize.")
        self.sbert = model_loader.model
        if not self.sbert:
            raise RuntimeError("SBERT model could not be loaded.")
        logger.info("ProjectGraderV1 initialized.")

    def _ocr_image(self, image_path: Any) -> str:
        try:
            text = pytesseract.image_to_string(Image.open(image_path))
            logger.info(f"OCR successful for image, extracted {len(text)} characters.")
            return f"\n\n--- OCRed Image ---\n{text}\n--- End OCR ---\n\n"
        except Exception as e:
            logger.error(f"OCR failed for {image_path}: {e}")
            return ""

    def _extract_text(self, path_str: str) -> str:
        path = Path(path_str)
        suffix = path.suffix.lower()
        if suffix not in ['.pdf', '.docx']:
            raise ValueError("Invalid file type. Project Grader only accepts .pdf and .docx")

        text_parts = []
        try:
            if suffix == ".pdf":
                with open(path, "rb") as file:
                    reader = PyPDF2.PdfReader(file)
                    for i, page in enumerate(reader.pages):
                        text_parts.append(page.extract_text() or "")
                        for image_object in page.images:
                            with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as temp_img:
                                temp_img.write(image_object.data)
                                text_parts.append(self._ocr_image(temp_img.name))
                                os.remove(temp_img.name)
            elif suffix == ".docx":
                doc = docx.Document(path)
                for para in doc.paragraphs: text_parts.append(para.text)
                for table in doc.tables:
                    for row in table.rows:
                        for cell in row.cells: text_parts.append(cell.text)
                for rel in doc.part.rels.values():
                    if "image" in rel.target_ref:
                        with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as temp_img:
                            temp_img.write(rel.target_part.blob)
                            text_parts.append(self._ocr_image(temp_img.name))
                            os.remove(temp_img.name)
            
            full_text = "\n".join(text_parts)
            logger.info(f"Extracted {len(full_text.split())} words from {path.name}")
            return full_text
        except Exception as e:
            raise RuntimeError(f"Could not extract text from {path.name}: {e}")

    def _semantic_score(self, reference: str, text: str) -> float:
        if not all([self.sbert, reference, text.strip()]): return 0.0
        try:
            emb1 = self.sbert.encode(reference, convert_to_tensor=True)
            emb2 = self.sbert.encode(text, convert_to_tensor=True)
            return max(0, min(1, float(util.cos_sim(emb1, emb2).item())))
        except Exception as e:
            logger.error(f"Semantic analysis failed: {e}")
            return 0.0

    def grade_project(self, project_data: dict, course_topics: List[str], file_path: str) -> Tuple[float, str]:
        logger.info(f"[PROJECT GRADING START] for file: {file_path}")
        
        try:
            path = Path(file_path)
            if not path.exists(): raise FileNotFoundError(f"File not found: {file_path}")
            if (path.stat().st_size / (1024*1024)) > self.config.max_file_size_mb:
                return 0, f"File exceeds max size of {self.config.max_file_size_mb}MB."

            submission_text = self._extract_text(file_path)
            if len(submission_text.split()) < self.config.min_word_count:
                return 0, f"Project documentation is too short. Minimum {self.config.min_word_count} words required."
        except Exception as e:
            return 0, f"[Error] Failed during file processing: {e}"

        scores = {}
        feedback = ["=== [STATS] CAPSTONE PROJECT EVALUATION REPORT ==="]
        project_goal = project_data.get('learning_goal') or project_data.get('description', '')

        
        coherence_score = self._semantic_score(project_goal, submission_text)
        if coherence_score < self.config.min_coherence_score:
            return 0, f"[X] Project Failed: Submission does not appear to be related to the main project goal (Relevance: {coherence_score*100:.1f}%). Please resubmit."
        scores['coherence'] = coherence_score * self.config.coherence_weight * 100
        feedback.append(f"[OK] Project Coherence: {scores['coherence']:.1f}/{self.config.coherence_weight*100:.0f} pts (matches project goal)")

        
        topics_covered = 0
        covered_topics_list = []
        for topic in course_topics:
            if self._semantic_score(topic, submission_text) > 0.35:
                topics_covered += 1
                covered_topics_list.append(topic)
        
        completeness_ratio = topics_covered / len(course_topics) if course_topics else 1.0
        scores['completeness'] = completeness_ratio * self.config.completeness_weight * 100
        feedback.append(f"[OK] Topic Completeness: {scores['completeness']:.1f}/{self.config.completeness_weight*100:.0f} pts ({topics_covered}/{len(course_topics)} course topics demonstrated)")
        if covered_topics_list:
            feedback.append(f"  - Detected Topics: {', '.join(covered_topics_list[:3])}{'...' if len(covered_topics_list) > 3 else ''}")

        
        evidence_points = 0
        evidence_points += 40 if len(submission_text.split()) > 500 else 20
        if re.search(r'^\s*(\*|-|\d+\.)\s+', submission_text, re.MULTILINE): evidence_points += 30
        if "--- OCRed Image ---" in submission_text: evidence_points += 30
        
        scores['evidence'] = (evidence_points / 100) * self.config.evidence_weight * 100
        feedback.append(f"[OK] Quality of Evidence: {scores['evidence']:.1f}/{self.config.evidence_weight*100:.0f} pts (based on document structure and content)")

        
        total_score = sum(scores.values())
        report = [
            *feedback,
            "---------------------------------------------",
            f"[SCORE] FINAL PROJECT SCORE: {total_score:.1f}/100",
            "",
            "[INFO] This project was graded on its alignment with the project goal, coverage of course topics, and the quality of the evidence provided."
        ]
        return min(100, total_score), "\n".join(report)
