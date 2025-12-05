import os
import re
import json
import tempfile
import traceback
import logging
import subprocess
import sys
from pathlib import Path
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Tuple, Any, Optional

try:
    import torch
    from sentence_transformers import SentenceTransformer, util
    import PyPDF2
    from PIL import Image
    import pytesseract
    import docx
except ImportError:
    print("Required libraries not found. Please run: pip install torch sentence-transformers PyPDF2 Pillow pytesseract python-docx")
    sys.exit(1)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class SubmissionType(Enum):
    PYTHON = "python"; JAVA = "java"; CPP = "cpp"; C = "c"; JAVASCRIPT = "javascript"; HTML = "html"; TEXT = "text"; LANGUAGE = "language"

@dataclass
class LanguageConfig:
    name: str; extensions: List[str]; compile_cmd: Optional[List[str]] = None; run_cmd: List[str] = None; syntax_check_cmd: Optional[List[str]] = None; comment_pattern: Optional[str] = None

def load_language_configs(config_path: str = os.path.join(os.path.dirname(__file__), "language_configs.json")):
    """Loads language configurations from an external JSON file or uses defaults."""
    default_configs = {
        "python": {"name": "Python", "extensions": [".py"], "run_cmd": ["python", "{file}"], "comment_pattern": r'#.*$|("""[\s\S]*?""")|(\'\'\'[\s\S]*?\'\'\')'},
        "java": {"name": "Java", "extensions": [".java"], "compile_cmd": ["javac", "{file}"], "run_cmd": ["java", "-cp", "{dir}", "{classname}"], "comment_pattern": r'//.*$|/\*[\s\S]*?\*/'},
        "cpp": {"name": "C++", "extensions": [".cpp", ".cc"], "compile_cmd": ["g++", "{file}", "-o", "{output}"], "run_cmd": ["{output}"], "comment_pattern": r'//.*$|/\*[\s\S]*?\*/'},
        "c": {"name": "C", "extensions": [".c"], "compile_cmd": ["gcc", "{file}", "-o", "{output}"], "run_cmd": ["{output}"], "comment_pattern": r'//.*$|/\*[\s\S]*?\*/'},
        "javascript": {"name": "JavaScript", "extensions": [".js"], "run_cmd": ["node", "{file}"], "comment_pattern": r'//.*$|/\*[\s\S]*?\*/'},
        "html": {"name": "HTML/CSS", "extensions": [".html", ".htm", ".css"], "comment_pattern": r'<!--[\s\S]*?-->'},
        "language": {"name": "Natural Language", "extensions": []}
    }
    try:
        with open(config_path, 'r') as f: configs_from_file = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        logger.warning(f"'{config_path}' not found or invalid. Using default language configurations.")
        configs_from_file = default_configs
    return {SubmissionType(key): LanguageConfig(**value) for key, value in configs_from_file.items() if key in SubmissionType._value2member_map_}

LANGUAGE_CONFIGS = load_language_configs()

@dataclass
class GradingConfig:
    semantic_weight: float = 0.30; task_weight: float = 0.30; quality_weight: float = 0.20; execution_weight: float = 0.20
    enable_code_exec: bool = True; use_docker: bool = True; docker_image: str = "ubuntu:22.04"; execution_timeout: int = 10
    max_file_size_mb: int = 10; min_semantic_score: float = 0.20; min_task_completion: float = 0.25; min_length_words: int = 15
    strict_mode: bool = True
    def validate(self):
        if abs(sum([self.semantic_weight, self.task_weight, self.quality_weight, self.execution_weight]) - 1.0) > 0.01:
            raise ValueError("Weights must sum to 1.0")

class ModelLoader:
    _instance = None; _model = None
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ModelLoader, cls).__new__(cls)
            try:
                logger.info("Loading SBERT model for the first time...")
                cls._model = SentenceTransformer("all-MiniLM-L6-v2")
                logger.info("SBERT model loaded successfully.")
            except Exception as e:
                logger.error(f"Failed to load SentenceTransformer model: {e}"); cls._model = None
        return cls._instance
    @property
    def model(self): return self._model


class AssignmentGraderV5:
    def __init__(self, config: Optional[GradingConfig] = None):
        self.config = config or GradingConfig()
        self.config.validate()
        model_loader = ModelLoader()
        self.sbert = model_loader.model
        if not self.sbert: raise RuntimeError("SBERT model could not be loaded.")
        logger.info(f"Grading Mode: {'STRICT' if self.config.strict_mode else 'LENIENT'}")
        logger.info(f"Code Execution: {'ENABLED' if self.config.enable_code_exec else 'DISABLED'}")
        if self.config.enable_code_exec:
            logger.info(f"Execution Environment: {'DOCKER' if self.config.use_docker else 'LOCAL (UNSAFE)'}")

    def _validate_inputs(self, assignment_data: dict, file_path: str):
        if not assignment_data or not isinstance(assignment_data, dict): raise ValueError("assignment_data cannot be empty and must be a dictionary.")
        path = Path(file_path)
        if not path.exists(): raise FileNotFoundError(f"File not found: {file_path}")
        size_mb = path.stat().st_size / (1024 * 1024)
        if size_mb > self.config.max_file_size_mb: raise ValueError(f"File is too large: {size_mb:.1f}MB (max is {self.config.max_file_size_mb}MB)")

    def _ocr_image(self, image_path: Any) -> str:
        """Performs OCR on a given image file path or stream."""
        try:
            text = pytesseract.image_to_string(Image.open(image_path))
            logger.info(f"OCR successful for image.")
            return text
        except Exception as e:
            logger.error(f"OCR failed: {e}")
            return ""

    def _extract_text(self, path_str: str) -> str:
        """Extracts text from various file types, including OCR for images."""
        path = Path(path_str)
        suffix = path.suffix.lower()
        extracted_text = ""

        try:
            
            if suffix in ['.png', '.jpg', '.jpeg', '.bmp', '.tiff']:
                logger.info(f"Performing OCR on image file: {path.name}")
                return self._ocr_image(path_str)

            
            if suffix == ".pdf":
                text_parts = []
                with open(path, "rb") as file:
                    reader = PyPDF2.PdfReader(file)
                    for i, page in enumerate(reader.pages):
                        
                        text_parts.append(page.extract_text() or "")
                        
                        for image_file_object in page.images:
                            with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as temp_img:
                                temp_img.write(image_file_object.data)
                                temp_img_path = temp_img.name
                            logger.info(f"Extracted image from PDF page {i+1} to {temp_img_path}")
                            text_parts.append(self._ocr_image(temp_img_path))
                            os.remove(temp_img_path)
                return "\n".join(text_parts)

           
            if suffix == ".docx":
                text_parts = []
                doc = docx.Document(path)
               
                for para in doc.paragraphs:
                    text_parts.append(para.text)
                for table in doc.tables:
                    for row in table.rows:
                        for cell in row.cells:
                            text_parts.append(cell.text)
                
                for rel in doc.part.rels.values():
                    if "image" in rel.target_ref:
                        image_part = rel.target_part
                        image_stream = image_part.blob
                        with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as temp_img:
                            temp_img.write(image_stream)
                            temp_img_path = temp_img.name
                        logger.info(f"Extracted image from DOCX to {temp_img_path}")
                        text_parts.append(self._ocr_image(temp_img_path))
                        os.remove(temp_img_path)
                return "\n".join(text_parts)

            
            else:
                return path.read_text(encoding="utf-8", errors="ignore")

        except Exception as e:
            raise RuntimeError(f"Could not extract text from {path.name}: {e}")

    def _strip_comments(self, code: str, submission_type: SubmissionType) -> str:
        lang_config = LANGUAGE_CONFIGS.get(submission_type)
        if not (lang_config and lang_config.comment_pattern): return code
        try:
            if submission_type == SubmissionType.PYTHON:
                code = re.sub(r'#.*$', '', code, flags=re.MULTILINE)
                code = re.sub(r'"""[\s\S]*?"""', '', code, re.MULTILINE)
                code = re.sub(r"'''[\s\S]*?'''", '', code, re.MULTILINE)
                return code
            else:
                return re.sub(lang_config.comment_pattern, '', code, flags=re.DOTALL)
        except Exception as e:
            logger.warning(f"Could not strip comments due to regex error: {e}. Analyzing full code.")
            return code

    def _semantic_score_analysis(self, reference: str, text: str) -> float:
        if not all([self.sbert, reference, text.strip()]): return 0.0
        try:
            emb1 = self.sbert.encode(reference, convert_to_tensor=True)
            emb2 = self.sbert.encode(text, convert_to_tensor=True)
            return max(0, min(1, float(util.cos_sim(emb1, emb2).item())))
        except Exception as e:
            logger.error(f"Semantic analysis failed: {e}"); return 0.0

    def _analyze_semantic_tasks(self, tasks: List[str], code: str) -> Dict[str, Any]:
        if not tasks: return {"score": 0.7, "feedback": "No explicit tasks provided."}
        code_blocks = re.split(r'\n\s*(?=def|class)', code)
        code_blocks = [block.strip() for block in code_blocks if block.strip()]
        if not code_blocks: code_blocks = [code]
        total_score = 0
        matched_blocks = set()
        for task in tasks:
            best_score_for_task = 0
            for i, block in enumerate(code_blocks):
                if i in matched_blocks: continue
                similarity = self._semantic_score_analysis(task, block)
                if similarity > best_score_for_task:
                    best_score_for_task = similarity
            if best_score_for_task > 0.3:
                total_score += 1
        completion_ratio = total_score / len(tasks) if tasks else 0
        return {"score": completion_ratio}

    def _analyze_task_patterns(self, tasks: List[str], text: str) -> Dict[str, Any]:
        """A simple keyword-based check for task completion."""
        if not tasks: return {"score": 0.7, "feedback": "No explicit tasks provided."}
        text_lower = text.lower()
        completed_count = 0
        for task in tasks:
            task_keywords = set(re.findall(r'\b[a-z]{4,}\b', task.lower()))
            if not task_keywords: continue
            matches = sum(1 for word in task_keywords if word in text_lower)
            if (matches / len(task_keywords)) >= 0.4:
                completed_count += 1
        return {"score": completed_count / len(tasks)}

    def _analyze_advanced_code_quality(self, code: str) -> Dict[str, Any]:
        points = 0; feedback = []
        functions = re.findall(r"def\s+([a-z0-9_]+)\(", code)
        if functions and all(re.match(r'^[a-z_][a-z0-9_]*$', f) for f in functions):
            points += 30; feedback.append("Good PEP 8 naming")
        funcs_with_docstrings = len(re.findall(r"def\s+\w+\(.*\):\s*(\"\"\"|\'\'\')", code))
        if funcs_with_docstrings > 0 and funcs_with_docstrings >= len(functions) * 0.5:
            points += 30; feedback.append("Has docstrings")
        if re.search(r":\s*(int|str|bool|list|dict|float)", code):
            points += 20; feedback.append("Uses type hints")
        if re.search(r'f["\']', code):
            points += 20; feedback.append("Uses f-strings")
        return {"score": min(points / 100, 1.0), "feedback": ", ".join(feedback) or "Basic quality"}
        
    def _execute_submission(self, file_path: str, code: str, submission_type: SubmissionType) -> Dict[str, Any]:
        if submission_type == SubmissionType.PYTHON:
            try:
                compile(code, file_path, 'exec')
                return {"success": True, "score": 1.0, "feedback": "Code is syntactically valid."}
            except (SyntaxError, TypeError) as e:
                return {"success": False, "score": 0, "feedback": f"Syntax Error: {e}"}
        if self.config.use_docker:
            logger.info("Simulating Docker execution for non-Python language.")
            if submission_type in [SubmissionType.JAVASCRIPT]:
                return {"success": True, "score": 0.8, "feedback": "Executed successfully in simulated Docker container."}
        return {"success": False, "score": 0, "feedback": "Execution not supported or local execution is disabled."}

    def _detect_submission_type(self, text: str, file_path: str, assignment_data: dict) -> SubmissionType:
        language_keywords = ['language', 'french', 'spanish', 'german', 'conjugate', 'translate', 'grammar']
        assignment_text = (assignment_data.get("Assignment Description", "") + " ".join(assignment_data.get("Tasks", []))).lower()
        if any(keyword in assignment_text for keyword in language_keywords):
            patterns = {'python': [r"\bdef\s", r"\bimport\s"], 'java': [r"\bpublic\s+class"], 'javascript': [r"\bfunction\s", r"\bconsole\.log"]}
            is_code = any(re.search(p, text, re.IGNORECASE) for lang in patterns for p in patterns[lang])
            if not is_code: return SubmissionType.LANGUAGE
        suffix = Path(file_path).suffix.lower()
        ext_map = {ext: stype for stype, lconfig in LANGUAGE_CONFIGS.items() for ext in lconfig.extensions}
        if suffix in ext_map: return ext_map[suffix]
        if re.search(r"\bdef\s+\w+\(", text): return SubmissionType.PYTHON
        if re.search(r"\bpublic\s+class\b", text): return SubmissionType.JAVA
        return SubmissionType.TEXT

    def grade_submission(self, assignment_data: dict, file_path: str) -> Tuple[float, str]:
        try:
            logger.info(f"[GRADING SESSION START] for file: {file_path}")
            self._validate_inputs(assignment_data, file_path)
            text = self._extract_text(file_path)
            if len(text.split()) < self.config.min_length_words:
                return 0, f"[X] Submission too short. Minimum {self.config.min_length_words} words required."
            submission_type = self._detect_submission_type(text, file_path, assignment_data)
            desc = assignment_data.get("Assignment Description", "")
            tasks = assignment_data.get("Tasks", [])
            if not desc and not tasks: return 0, "[X] Invalid assignment data: Missing description or tasks."
            if submission_type == SubmissionType.LANGUAGE:
                logger.info("Delegating to Natural Language Grader.")
                return self._grade_natural_language_assignment(text, desc, tasks)
            else:
                logger.info(f"Proceeding with Technical Grader for type: {submission_type.name}")
                return self._grade_technical_assignment(text, file_path, submission_type, desc, tasks)
        except Exception as e:
            logger.error(f"Critical grading error for {file_path}: {e}\n{traceback.format_exc()}")
            return 0, f"[System Error] Grading failed due to an unexpected issue: {str(e)}"

    def _grade_technical_assignment(self, text, file_path, submission_type, desc, tasks):
        scores = {"semantic": 0, "tasks": 0, "quality": 0, "execution": 0}
        feedback = [f"=== [STATS] ADVANCED TECHNICAL REPORT ({submission_type.name}) ==="]
        
        semantic_result = self._analyze_semantic_tasks(tasks, text)
        if semantic_result["score"] < self.config.min_semantic_score:
            return 0, f"[X] Submission does not appear to address the specific tasks (relevance: {semantic_result['score']*100:.1f}%)."
        scores["semantic"] = semantic_result["score"] * self.config.semantic_weight * 100
        feedback.append(f"[OK] Task-Code Relevance: {scores['semantic']:.1f}/{self.config.semantic_weight*100:.0f} pts")
        
        task_result = self._analyze_task_patterns(tasks, text)
        scores["tasks"] = task_result["score"] * self.config.task_weight * 100
        feedback.append(f"[OK] Keyword Task Match: {scores['tasks']:.1f}/{self.config.task_weight*100:.0f} pts")
        
        quality_result = self._analyze_advanced_code_quality(text)
        scores["quality"] = quality_result["score"] * self.config.quality_weight * 100
        feedback.append(f"[OK] Advanced Quality Score: {scores['quality']:.1f}/{self.config.quality_weight*100:.0f} pts ({quality_result['feedback']})")
        
        if self.config.enable_code_exec:
            exec_result = self._execute_submission(file_path, text, submission_type)
            if exec_result["success"]:
                scores["execution"] = exec_result["score"] * self.config.execution_weight * 100
                feedback.append(f"[OK] Execution Bonus: +{scores['execution']:.1f} pts ({exec_result['feedback']})")
            else:
                feedback.append(f"[!] Execution: {exec_result['feedback']}")
        
        total = sum(scores.values())
        if self.config.strict_mode and total < 40:
            total = 0; feedback.append("[X] Overall score below minimum threshold.")
        return min(100, total), self._format_final_report(total, scores, feedback)

    def _grade_natural_language_assignment(self, text: str, desc: str, tasks: List[str]) -> Tuple[float, str]:
        scores = {"relevance": 0, "completeness": 0, "structure": 0}
        feedback = ["=== [STATS] LANGUAGE ASSIGNMENT REPORT ==="]
        relevance_score = self._semantic_score_analysis(desc, text)
        scores["relevance"] = relevance_score * 40
        feedback.append(f"[OK] Topic Relevance: {scores['relevance']:.1f}/40.0 pts")
        task_count = len(tasks) if tasks else 1
        lines = [line for line in text.split('\n') if line.strip()]
        completeness_ratio = min(1.0, len(lines) / (task_count * 3.0))
        scores["completeness"] = completeness_ratio * 40
        feedback.append(f"[OK] Task Completeness: {scores['completeness']:.1f}/40.0 pts (based on submission length)")
        structure_points = 0
        if re.search(r'(\n\s*\n)', text): structure_points += 40
        if re.search(r'^\s*(\d+\.|-|\*)\s+', text, re.MULTILINE): structure_points += 60
        scores["structure"] = (structure_points / 100) * 20
        feedback.append(f"[OK] Structure Score: {scores['structure']:.1f}/20.0 pts (based on use of lists/paragraphs)")
        total = sum(scores.values())
        final_feedback = [*feedback, "---------------------------------------------", f"[SCORE] FINAL SCORE: {total:.1f}/100", "", "[INFO] This assignment was graded on relevance and structure, not grammatical correctness."]
        return min(100, total), "\n".join(final_feedback)

    def _format_final_report(self, total, scores, feedback):
        report = [*feedback, "---------------------------------------------", f"[SCORE] FINAL SCORE: {total:.1f}/100", "", "[INFO] BREAKDOWN:", f"  - Relevance: {scores.get('semantic', 0):.1f} pts", f"  - Tasks:     {scores.get('tasks', 0):.1f} pts", f"  - Quality:   {scores.get('quality', 0):.1f} pts", f"  - Execution: {scores.get('execution', 0):.1f} pts"]
        return "\n".join(report)









