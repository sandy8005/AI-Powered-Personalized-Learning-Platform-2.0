import openai
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, field_validator
import os
from dotenv import load_dotenv
from datetime import datetime, timedelta
import json
import re
import httpx
from fastapi.middleware.cors import CORSMiddleware
import logging
from typing import Dict, Any, Optional, List
import asyncio
from pathlib import Path


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

load_dotenv()


OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")
DJANGO_API_BASE = os.getenv("DJANGO_API_BASE", "http://localhost:8000")
STATS_FILE = os.getenv("STATS_FILE", "course_generator_stats.json")

if not OPENAI_API_KEY:
    raise ValueError("OPENAI_API_KEY environment variable is required")

if not YOUTUBE_API_KEY:
    logger.warning("YOUTUBE_API_KEY not found - YouTube video features will be disabled")


client = openai.OpenAI(api_key=OPENAI_API_KEY)


YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"

class YouTubeVideo(BaseModel):
    """Model for YouTube video data"""
    video_id: str
    title: str
    channel_title: str
    description: str
    thumbnail_url: str
    published_at: str
    duration: Optional[str] = None
    view_count: Optional[int] = None

async def search_youtube_videos(
    query: str, 
    max_results: int = 5,
    video_duration: str = "medium"
) -> List[YouTubeVideo]:
    """Search for YouTube videos related to the query."""
    if not YOUTUBE_API_KEY:
        logger.warning("YouTube API key not configured - skipping video search")
        return []
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as http_client:
            search_params = {
                "part": "snippet",
                "q": query,
                "type": "video",
                "maxResults": max_results,
                "videoDuration": video_duration,
                "relevanceLanguage": "en",
                "order": "relevance",
                "key": YOUTUBE_API_KEY
            }
            
            logger.info(f"Searching YouTube for: {query}")
            search_url = f"{YOUTUBE_API_BASE}/search"
            search_response = await http_client.get(search_url, params=search_params)
            search_response.raise_for_status()
            search_data = search_response.json()
            
            if not search_data.get("items"):
                logger.warning(f"No YouTube videos found for query: {query}")
                return []
            
            video_ids = [item["id"]["videoId"] for item in search_data["items"]]
            
            video_params = {
                "part": "snippet,contentDetails,statistics",
                "id": ",".join(video_ids),
                "key": YOUTUBE_API_KEY
            }
            
            video_url = f"{YOUTUBE_API_BASE}/videos"
            video_response = await http_client.get(video_url, params=video_params)
            video_response.raise_for_status()
            video_data = video_response.json()
            
            videos = []
            for item in video_data.get("items", []):
                try:
                    video = YouTubeVideo(
                        video_id=item["id"],
                        title=item["snippet"]["title"],
                        channel_title=item["snippet"]["channelTitle"],
                        description=item["snippet"]["description"],
                        thumbnail_url=item["snippet"]["thumbnails"]["high"]["url"],
                        published_at=item["snippet"]["publishedAt"],
                        duration=item["contentDetails"]["duration"],
                        view_count=int(item["statistics"].get("viewCount", 0))
                    )
                    videos.append(video)
                except Exception as e:
                    logger.error(f"Error parsing video data: {str(e)}")
                    continue
            
            logger.info(f"Found {len(videos)} YouTube videos for: {query}")
            return videos
            
    except httpx.HTTPStatusError as e:
        logger.error(f"YouTube API HTTP error: {e.response.status_code} - {e.response.text}")
        return []
    except httpx.RequestError as e:
        logger.error(f"YouTube API request error: {str(e)}")
        return []
    except Exception as e:
        logger.error(f"Error searching YouTube videos: {str(e)}")
        return []

def format_youtube_search_query(main_topic: str, sub_topic: str, course_name: str, learning_goal: str) -> str:
    """Create an optimized search query for YouTube."""
    query = f"{course_name} {sub_topic} tutorial"
    
    if learning_goal and learning_goal.lower() not in query.lower():
        query += f" {learning_goal}"
    
    logger.debug(f"YouTube search query: {query}")
    return query

async def fetch_videos_for_topic(
    main_topic: str,
    sub_topic: str,
    course_name: str,
    learning_goal: str,
    max_videos: int = 3
) -> List[Dict[str, Any]]:
    """Fetch relevant YouTube videos for a specific topic."""
    try:
        search_query = format_youtube_search_query(main_topic, sub_topic, course_name, learning_goal)
        videos = await search_youtube_videos(search_query, max_results=max_videos)
        
        video_list = []
        for video in videos:
            video_list.append({
                "video_id": video.video_id,
                "title": video.title,
                "channel": video.channel_title,
                "description": video.description[:500],
                "thumbnail_url": video.thumbnail_url,
                "youtube_url": f"https://www.youtube.com/watch?v={video.video_id}",
                "duration": video.duration,
                "view_count": video.view_count,
                "published_at": video.published_at
            })
        
        return video_list
        
    except Exception as e:
        logger.error(f"Error fetching videos for topic {sub_topic}: {str(e)}")
        return []

class CourseGeneratorStats:
    def __init__(self, stats_file: str = STATS_FILE):
        self.stats_file = Path(stats_file)
        self.stats = self._load_stats()
    
    def _load_stats(self) -> Dict[str, Any]:
        try:
            if self.stats_file.exists():
                with open(self.stats_file, 'r') as f:
                    stats = json.load(f)
                    default_stats = {
                        "total_courses_generated": 0,
                        "courses_by_type": {
                            "course": 0,
                            "course_assignment": 0,
                            "course_assignment_project": 0
                        },
                        "first_generation": None,
                        "last_generation": None,
                        "generations_by_date": {},
                        "successful_generations": 0,
                        "failed_generations": 0,
                        "total_videos_fetched": 0
                    }
                    for key, value in default_stats.items():
                        if key not in stats:
                            stats[key] = value
                    return stats
            else:
                return {
                    "total_courses_generated": 0,
                    "courses_by_type": {"course": 0, "course_assignment": 0, "course_assignment_project": 0},
                    "first_generation": None,
                    "last_generation": None,
                    "generations_by_date": {},
                    "successful_generations": 0,
                    "failed_generations": 0,
                    "total_videos_fetched": 0
                }
        except Exception as e:
            logger.error(f"Error loading stats: {str(e)}")
            return {
                "total_courses_generated": 0,
                "courses_by_type": {"course": 0, "course_assignment": 0, "course_assignment_project": 0},
                "first_generation": None,
                "last_generation": None,
                "generations_by_date": {},
                "successful_generations": 0,
                "failed_generations": 0,
                "total_videos_fetched": 0
            }
    
    def _save_stats(self):
        try:
            with open(self.stats_file, 'w') as f:
                json.dump(self.stats, f, indent=2, default=str)
            logger.debug("Statistics saved successfully")
        except Exception as e:
            logger.error(f"Error saving stats: {str(e)}")
    
    def increment_generation(self, course_type: str, course_name: str, success: bool = True):
        try:
            current_time = datetime.utcnow().isoformat()
            today = datetime.utcnow().date().isoformat()
            
            self.stats["total_courses_generated"] += 1
            
            if course_type in self.stats["courses_by_type"]:
                self.stats["courses_by_type"][course_type] += 1
            
            if success:
                self.stats["successful_generations"] += 1
            else:
                self.stats["failed_generations"] += 1
            
            if self.stats["first_generation"] is None:
                self.stats["first_generation"] = current_time
            self.stats["last_generation"] = current_time
            
            if today not in self.stats["generations_by_date"]:
                self.stats["generations_by_date"][today] = []
            
            self.stats["generations_by_date"][today].append({
                "timestamp": current_time,
                "course_name": course_name,
                "course_type": course_type,
                "success": success
            })
            
            self._save_stats()
            
            logger.info(f"Course generation recorded: {course_name} ({course_type}) - Total: {self.stats['total_courses_generated']}")
            
        except Exception as e:
            logger.error(f"Error recording course generation: {str(e)}")
    
    def increment_video_count(self, count: int):
        self.stats["total_videos_fetched"] = self.stats.get("total_videos_fetched", 0) + count
        self._save_stats()
    
    def get_stats(self) -> Dict[str, Any]:
        total_generations = self.stats["total_courses_generated"]
        success_rate = 0
        if total_generations > 0:
            success_rate = (self.stats["successful_generations"] / total_generations) * 100
        
        recent_activity = {}
        today = datetime.utcnow().date()
        for i in range(7):
            date_key = (today - timedelta(days=i)).isoformat()
            if date_key in self.stats["generations_by_date"]:
                recent_activity[date_key] = len(self.stats["generations_by_date"][date_key])
            else:
                recent_activity[date_key] = 0
        
        return {
            **self.stats,
            "success_rate_percentage": round(success_rate, 2),
            "recent_activity_7_days": recent_activity,
            "server_uptime_since": datetime.utcnow().isoformat(),
            "stats_file_path": str(self.stats_file)
        }
    
    def reset_stats(self):
        self.stats = {
            "total_courses_generated": 0,
            "courses_by_type": {"course": 0, "course_assignment": 0, "course_assignment_project": 0},
            "first_generation": None,
            "last_generation": None,
            "generations_by_date": {},
            "successful_generations": 0,
            "failed_generations": 0,
            "total_videos_fetched": 0
        }
        self._save_stats()
        logger.info("Statistics reset")

stats_tracker = CourseGeneratorStats()

app = FastAPI(title="Course Generator API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
async def root():
    return {
        "message": "FastAPI Course Generator is running", 
        "status": "healthy",
        "youtube_api_enabled": YOUTUBE_API_KEY is not None
    }

@app.get("/health")
async def health_check():
    return {
        "status": "healthy", 
        "timestamp": datetime.utcnow().isoformat(),
        "youtube_api_enabled": YOUTUBE_API_KEY is not None
    }

@app.get("/api/stats")
async def get_generation_stats():
    try:
        stats = stats_tracker.get_stats()
        return {"status": "success", "data": stats}
    except Exception as e:
        logger.error(f"Error getting stats: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error retrieving stats: {str(e)}")

@app.post("/api/stats/reset")
async def reset_generation_stats():
    try:
        stats_tracker.reset_stats()
        return {
            "status": "success",
            "message": "Statistics have been reset",
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        logger.error(f"Error resetting stats: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error resetting stats: {str(e)}")

@app.get("/api/stats/summary")
async def get_stats_summary():
    try:
        stats = stats_tracker.get_stats()
        return {
            "total_courses_generated": stats["total_courses_generated"],
            "successful_generations": stats["successful_generations"],
            "failed_generations": stats["failed_generations"],
            "success_rate": stats["success_rate_percentage"],
            "last_generation": stats["last_generation"],
            "total_videos_fetched": stats.get("total_videos_fetched", 0),
            "most_popular_course_type": max(stats["courses_by_type"], key=stats["courses_by_type"].get) if any(stats["courses_by_type"].values()) else None
        }
    except Exception as e:
        logger.error(f"Error getting stats summary: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error retrieving stats summary: {str(e)}")

@app.get("/api/youtube/test")
async def test_youtube_api(query: str = "python programming tutorial"):
    if not YOUTUBE_API_KEY:
        raise HTTPException(status_code=503, detail="YouTube API key not configured")
    
    try:
        videos = await search_youtube_videos(query, max_results=5)
        return {
            "status": "success",
            "query": query,
            "results_count": len(videos),
            "videos": [video.dict() for video in videos]
        }
    except Exception as e:
        logger.error(f"YouTube API test failed: {str(e)}")
        raise HTTPException(status_code=500, detail=f"YouTube API test failed: {str(e)}")

class CoursePlan(BaseModel):
    course_plan_name: str
    learning_goal: str
    course_type: str
    user_id: int
    start_date: str
    end_date: str
    fetch_videos: bool = True
    videos_per_topic: int = 3
    
    @field_validator('course_plan_name', 'learning_goal')
    @classmethod
    def validate_non_empty_strings(cls, v):
        if not v or not v.strip():
            raise ValueError('Field cannot be empty')
        return v.strip()
    
    @field_validator('course_type')
    @classmethod
    def validate_course_type(cls, v):
        valid_types = ['course', 'course_assignment', 'course_assignment_project']
        if v not in valid_types:
            raise ValueError(f'Course type must be one of: {valid_types}')
        return v
    
    @field_validator('user_id')
    @classmethod
    def validate_user_id(cls, v):
        if v <= 0:
            raise ValueError('User ID must be a positive integer')
        return v
    
    @field_validator('start_date', 'end_date')
    @classmethod
    def validate_date_format(cls, v):
        try:
            datetime.strptime(v, "%Y-%m-%d")
            return v
        except ValueError:
            raise ValueError('Date must be in YYYY-MM-DD format')
    
    @field_validator('end_date')
    @classmethod
    def validate_date_range(cls, v, info):
        if info.data.get('start_date'):
            start = datetime.strptime(info.data['start_date'], "%Y-%m-%d")
            end = datetime.strptime(v, "%Y-%m-%d")
            if end <= start:
                raise ValueError('End date must be after start date')
        return v
    
    @field_validator('videos_per_topic')
    @classmethod
    def validate_videos_per_topic(cls, v):
        if v < 0 or v > 10:
            raise ValueError('videos_per_topic must be between 0 and 10')
        return v

def generate_course_content(course_name: str, learning_goal: str, number_of_weeks: int) -> Dict[str, Any]:
    try:
        logger.info(f"Generating course content for {course_name} with goal {learning_goal} for {number_of_weeks} weeks")
        
        prompt = f"""
        Generate a comprehensive course plan that teaches "{course_name}" specifically for the purpose of learning "{learning_goal}".
        
        Course Details:
        - Course Topic: {course_name}
        - Learning Goal: {learning_goal}
        - Duration: {number_of_weeks} weeks
        
        IMPORTANT: 
        - Focus on {course_name} topics and concepts
        - BUT explain and organize them specifically in the context of {learning_goal}
        - Show how {course_name} techniques apply to {learning_goal} problems
        - Include {course_name} fundamentals that are relevant to {learning_goal}
        
        Create a week-by-week breakdown with {course_name} topics and subtopics that support learning {learning_goal}.
        
        Return ONLY valid JSON in this exact format:
        {{
            "Week 1": {{
                "Topic 1": ["Subtopic A", "Subtopic B"],
                "Topic 2": ["Subtopic C"]
            }},
            "Week 2": {{
                "Topic 3": ["Subtopic D"]
            }}
        }}
        """
        
        response = client.chat.completions.create(
            model="gpt-4",
            messages=[
                {
                    "role": "system", 
                    "content": f"You are a course generator. Create educational content about '{course_name}' specifically for students who want to learn '{learning_goal}'. Focus on {course_name} topics but show their relevance to {learning_goal}. Return only valid JSON without any markdown formatting or extra text."
                },
                {"role": "user", "content": prompt}
            ],
            temperature=0.7,
            max_tokens=2000
        )
        
        content = response.choices[0].message.content.strip()
        parsed_content = parse_course_plan(content)
        
        if not parsed_content:
            raise ValueError("Failed to generate valid course content structure")
            
        logger.info(f"Successfully generated course content with {len(parsed_content)} weeks")
        return parsed_content
        
    except openai.OpenAIError as e:
        logger.error(f"OpenAI API error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"OpenAI API error: {str(e)}")
    except Exception as e:
        logger.error(f"Error generating course content: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error generating course content: {str(e)}")

def parse_course_plan(course_structure: str) -> Dict[str, Any]:
    try:
        content = course_structure.replace("```json", "").replace("```", "").strip()
        
        try:
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise ValueError("Course plan must be a dictionary")
            return parsed
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if match:
                parsed = json.loads(match.group(0).strip())
                if not isinstance(parsed, dict):
                    raise ValueError("Course plan must be a dictionary")
                return parsed
            else:
                logger.error(f"No valid JSON found in response: {content}")
                raise ValueError("No valid JSON structure found in response")
                
    except json.JSONDecodeError as e:
        logger.error(f"JSON parsing error: {str(e)}")
        raise ValueError(f"Invalid JSON format: {str(e)}")
    except Exception as e:
        logger.error(f"Error parsing course plan: {str(e)}")
        raise ValueError(f"Error parsing course plan: {str(e)}")

async def post_to_api(url: str, data: Dict[str, Any]) -> Dict[str, Any]:
    full_url = f"{DJANGO_API_BASE.rstrip('/')}/{url.lstrip('/')}"
    
    async with httpx.AsyncClient(timeout=30.0) as http_client:
        try:
            logger.info(f"Posting to {full_url}")
            response = await http_client.post(full_url, json=data)
            response.raise_for_status()
            result = response.json()
            logger.info(f"Successfully posted to {full_url}")
            return result
            
        except httpx.HTTPStatusError as e:
            error_detail = f"HTTP {e.response.status_code}: {e.response.text}"
            logger.error(f"HTTP error from {full_url}: {error_detail}")
            raise HTTPException(
                status_code=e.response.status_code,
                detail=f"Django API error: {error_detail}"
            )
        except httpx.RequestError as e:
            error_detail = f"Request failed: {str(e)}"
            logger.error(f"Request error to {full_url}: {error_detail}")
            raise HTTPException(status_code=503, detail=error_detail)
        except Exception as e:
            error_detail = f"Unexpected error: {str(e)}"
            logger.error(f"Unexpected error with {full_url}: {error_detail}")
            raise HTTPException(status_code=500, detail=error_detail)

async def generate_assignments_for_plan(
    structured_plan: Dict[str, Any], 
    learning_goal: str, 
    course_name: str
) -> Dict[str, Any]:
    max_retries = 3
    
    for attempt in range(max_retries):
        try:
            logger.info(f"Generating assignments (attempt {attempt + 1}/{max_retries})")
            
            prompt = f"""
Generate weekly assignments in valid JSON format for this course about {course_name} in the context of {learning_goal}.

IMPORTANT: 
- Focus on {course_name} practical exercises and projects
- BUT frame them in the context of {learning_goal} applications
- Show how {course_name} techniques solve {learning_goal} problems

Each assignment should include:
- "Assignment Description": brief summary about {course_name} tasks for {learning_goal}
- "Tasks": list of practical {course_name} tasks that demonstrate {learning_goal} concepts

Return ONLY valid JSON without markdown formatting:
{{
    "Week 1": {{
        "Assignment Description": "{course_name} exercises for {learning_goal} applications",
        "Tasks": ["{course_name} Task 1 for {learning_goal}", "{course_name} Task 2 for {learning_goal}"]
    }},
    "Week 2": {{
        "Assignment Description": "{course_name} project for {learning_goal}", 
        "Tasks": ["{course_name} implementation for {learning_goal}", "Analysis of {learning_goal} results"]
    }}
}}

Course plan:
{json.dumps(structured_plan, indent=2)}
"""
            
            response = client.chat.completions.create(
                model="gpt-4",
                messages=[
                    {
                        "role": "system", 
                        "content": f"You are an assignment generator. Create {course_name} assignments that help students learn {learning_goal}. Focus on practical {course_name} tasks but show their application to {learning_goal}. Return only valid JSON without markdown formatting."
                    },
                    {"role": "user", "content": prompt}
                ],
                temperature=0.7,
                max_tokens=2000
            )
            
            content = response.choices[0].message.content.strip()
            content = content.replace("```json", "").replace("```", "").strip()
            
            try:
                parsed = json.loads(content)
                if not isinstance(parsed, dict):
                    raise ValueError("Assignments must be a dictionary")
                logger.info("Successfully generated assignments")
                return parsed
            except json.JSONDecodeError:
                match = re.search(r"\{.*\}", content, re.DOTALL)
                if match:
                    parsed = json.loads(match.group(0).strip())
                    if not isinstance(parsed, dict):
                        raise ValueError("Assignments must be a dictionary")
                    logger.info("Successfully generated assignments (with regex fallback)")
                    return parsed
                raise ValueError("No valid JSON found in assignments response")
                
        except openai.OpenAIError as e:
            logger.error(f"OpenAI API error on attempt {attempt + 1}: {str(e)}")
            if attempt == max_retries - 1:
                raise HTTPException(status_code=500, detail=f"OpenAI API error: {str(e)}")
        except Exception as e:
            logger.error(f"Assignment generation attempt {attempt + 1} failed: {str(e)}")
            if attempt == max_retries - 1:
                raise HTTPException(
                    status_code=500, 
                    detail=f"Failed to generate assignments after {max_retries} attempts: {str(e)}"
                )
    
    raise HTTPException(status_code=500, detail="Unexpected error in assignment generation")

async def generate_project(course_name: str, course_plan: Dict[str, Any], learning_goal: str) -> str:
    try:
        logger.info("Generating capstone project")
        
        all_topics = []
        for week_topics in course_plan.values():
            if isinstance(week_topics, dict):
                for main_topic, subtopics in week_topics.items():
                    if isinstance(subtopics, list):
                        for subtopic in subtopics:
                            all_topics.append(f"{main_topic}: {subtopic}")
        
        if not all_topics:
            raise ValueError("No topics found in course plan for project generation")
        
        prompt = f"""Create a practical capstone project focused on "{learning_goal}" for the course '{course_name}' that incorporates these topics:
{chr(10).join(all_topics)}

IMPORTANT: The project must be directly related to and demonstrate mastery of "{learning_goal}".

Provide a detailed project description including:
- Objectives related to {learning_goal}
- Requirements for demonstrating {learning_goal} skills
- Deliverables that showcase {learning_goal} knowledge
- Timeline and milestones"""
        
        response = client.chat.completions.create(
            model="gpt-4",
            messages=[
                {
                    "role": "system", 
                    "content": f"You are a project generator for educational courses focused on '{learning_goal}'. Create projects that demonstrate mastery of this learning goal."
                },
                {"role": "user", "content": prompt}
            ],
            temperature=0.7,
            max_tokens=1500
        )
        
        project_description = response.choices[0].message.content.strip()
        if not project_description:
            raise ValueError("Empty project description generated")
            
        logger.info("Successfully generated capstone project")
        return project_description
        
    except openai.OpenAIError as e:
        logger.error(f"OpenAI API error generating project: {str(e)}")
        raise HTTPException(status_code=500, detail=f"OpenAI API error: {str(e)}")
    except Exception as e:
        logger.error(f"Error generating project: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error generating project: {str(e)}")

async def generate_subtopic_explanation(
    main_topic: str, 
    sub_topic: str, 
    learning_goal: str, 
    course_name: str
) -> str:
    try:
        logger.debug(f"Generating explanation for {main_topic}/{sub_topic}")
        
        prompt = f"""Provide a clear, educational explanation of the subtopic '{sub_topic}' within the context of '{main_topic}' as it relates to learning {course_name} for {learning_goal} applications. 

IMPORTANT: 
- Focus on explaining {sub_topic} as a {course_name} concept
- Show how this {course_name} technique applies to {learning_goal}
- Include practical {course_name} examples relevant to {learning_goal}

Include:
- Key {course_name} concepts for {sub_topic}
- How {sub_topic} is used in {learning_goal} applications
- Practical examples of {course_name} {sub_topic} in {learning_goal} projects
- Common challenges and solutions"""
        
        response = client.chat.completions.create(
            model="gpt-4",
            messages=[
                {
                    "role": "system", 
                    "content": f"You are an educational content generator. Explain {course_name} concepts and show how they apply to {learning_goal}. Focus on {course_name} techniques but demonstrate their relevance to {learning_goal} applications."
                },
                {"role": "user", "content": prompt}
            ],
            temperature=0.7,
            max_tokens=1000
        )
        
        explanation = response.choices[0].message.content.strip()
        if not explanation:
            raise ValueError("Empty explanation generated")
            
        return explanation
        
    except openai.OpenAIError as e:
        logger.error(f"OpenAI API error generating explanation for {sub_topic}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"OpenAI API error: {str(e)}")
    except Exception as e:
        logger.error(f"Error generating explanation for {sub_topic}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error generating explanation for {sub_topic}: {str(e)}")

def convert_week_to_int(week_label: str) -> int:
    try:
        digits = ''.join(filter(str.isdigit, week_label))
        return int(digits) if digits else 0
    except (ValueError, TypeError):
        logger.warning(f"Could not extract week number from: {week_label}")
        return 0

@app.post("/api/course-plans/")
async def create_course_plan(course: CoursePlan):
    logger.info(f"Creating course plan: {course.course_plan_name} for user {course.user_id}")
    
    generation_success = False
    
    try:
        start_date = datetime.strptime(course.start_date, "%Y-%m-%d")
        end_date = datetime.strptime(course.end_date, "%Y-%m-%d")
        number_of_weeks = max(1, (end_date - start_date).days // 7)
        logger.info(f"Calculated {number_of_weeks} weeks from {course.start_date} to {course.end_date}")

        course_data = {
            "course_plan_name": course.course_plan_name,
            "learning_goal": course.learning_goal,
            "course_type": course.course_type,
            "user_id": course.user_id,
            "number_of_weeks": number_of_weeks
            
        }

        logger.info("Creating course plan in Django API")
        course_plan_response = await post_to_api("/api/course-plans/", course_data)
        
        course_plan_id = course_plan_response.get("course_plan_id")
        if not course_plan_id:
            raise HTTPException(
                status_code=500, 
                detail="course_plan_id not returned from Django API"
            )

        logger.info("Generating course content structure")
        structured_course_content = generate_course_content(
            course.course_plan_name, 
            course.learning_goal, 
            number_of_weeks
        )

        logger.info(f"Processing course type: {course.course_type}")
        
        if course.course_type in ['course', 'course_assignment', 'course_assignment_project']:
            await process_course_topics(
                structured_course_content, 
                course_plan_id, 
                course.learning_goal, 
                course.course_plan_name,
                fetch_videos=course.fetch_videos,
                videos_per_topic=course.videos_per_topic
            )
            
        if course.course_type in ['course_assignment', 'course_assignment_project']:
            await process_course_assignments(
                structured_course_content, 
                course_plan_id, 
                course.learning_goal, 
                course.course_plan_name
            )
            
        if course.course_type == 'course_assignment_project':
            await process_course_project(
                course.course_plan_name, 
                structured_course_content, 
                course_plan_id, 
                course.learning_goal
            )

        generation_success = True
        
        logger.info(f"Successfully created course plan with ID: {course_plan_id}")
        
        stats_tracker.increment_generation(
            course_type=course.course_type,
            course_name=course.course_plan_name,
            success=True
        )
        
        return {
            "message": "Course plan created successfully", 
            "course_plan_id": course_plan_id,
            "number_of_weeks": number_of_weeks,
            "course_type": course.course_type,
            "videos_enabled": course.fetch_videos,
            "generation_number": stats_tracker.get_stats()["total_courses_generated"]
        }

    except HTTPException:
        stats_tracker.increment_generation(
            course_type=course.course_type,
            course_name=course.course_plan_name,
            success=False
        )
        raise
    except Exception as e:
        stats_tracker.increment_generation(
            course_type=course.course_type,
            course_name=course.course_plan_name,
            success=False
        )
        logger.error(f"Unexpected error in create_course_plan: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error creating course plan: {str(e)}")

async def process_course_topics(
    structured_course_content: Dict[str, Any], 
    course_plan_id: int, 
    learning_goal: str, 
    course_name: str,
    fetch_videos: bool = True,
    videos_per_topic: int = 3
):
    logger.info("Processing course topics")
    
    topics_processed = 0
    topics_failed = 0
    total_videos_fetched = 0
    
    for week_label, topics in structured_course_content.items():
        if not isinstance(topics, dict):
            logger.warning(f"Skipping invalid week data for {week_label}")
            continue
            
        week_int = convert_week_to_int(week_label)
        
        for main_topic, subtopics in topics.items():
            if not isinstance(subtopics, list):
                logger.warning(f"Skipping invalid subtopics for {main_topic}")
                continue
                
            for sub_topic in subtopics:
                try:
                    explanation = await generate_subtopic_explanation(
                        main_topic, sub_topic, learning_goal, course_name
                    )
                    
                    videos = []
                    if fetch_videos and YOUTUBE_API_KEY and videos_per_topic > 0:
                        logger.info(f"Fetching {videos_per_topic} videos for {sub_topic}")
                        videos = await fetch_videos_for_topic(
                            main_topic, 
                            sub_topic, 
                            course_name, 
                            learning_goal,
                            max_videos=videos_per_topic
                        )
                        total_videos_fetched += len(videos)
                        logger.info(f"Fetched {len(videos)} videos for {sub_topic}")
                    
                    topic_data = {
                        "main_topic": main_topic,
                        "sub_topic": sub_topic,
                        "explanation": explanation,
                        "course_plan_id": course_plan_id,
                        "week": week_int,
                        "videos": videos
                    }
                    
                    await post_to_api("/api/course-topics/", topic_data)
                    topics_processed += 1
                    logger.debug(f"Successfully posted topic: {main_topic}/{sub_topic} with {len(videos)} videos")
                    
                except Exception as e:
                    topics_failed += 1
                    logger.error(f"Failed to process topic {main_topic}/{sub_topic}: {str(e)}")
                    continue
    
    if total_videos_fetched > 0:
        stats_tracker.increment_video_count(total_videos_fetched)
    
    logger.info(f"Topic processing complete: {topics_processed} successful, {topics_failed} failed, {total_videos_fetched} videos fetched")
    
    if topics_processed == 0 and topics_failed > 0:
        raise HTTPException(
            status_code=500, 
            detail=f"Failed to process all {topics_failed} topics"
        )

async def process_course_assignments(
    structured_course_content: Dict[str, Any], 
    course_plan_id: int, 
    learning_goal: str, 
    course_name: str
):
    logger.info("Processing course assignments")
    
    try:
        assignments = await generate_assignments_for_plan(
            structured_course_content, learning_goal, course_name
        )
        
        assignments_processed = 0
        assignments_failed = 0
        
        for week_label, assignment in assignments.items():
            try:
                week_int = convert_week_to_int(week_label)
                assignment_data = {
                    "assignment": json.dumps(assignment),
                    "course_plan_id": course_plan_id,
                    "week": week_int
                }
                
                await post_to_api("/api/course-assignments/", assignment_data)
                assignments_processed += 1
                logger.debug(f"Successfully posted assignment for {week_label}")
                
            except Exception as e:
                assignments_failed += 1
                logger.error(f"Failed to post assignment for {week_label}: {str(e)}")
                continue
        
        logger.info(f"Assignment processing complete: {assignments_processed} successful, {assignments_failed} failed")
        
        if assignments_processed == 0 and assignments_failed > 0:
            raise HTTPException(
                status_code=500, 
                detail=f"Failed to process all {assignments_failed} assignments"
            )
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing assignments: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error processing assignments: {str(e)}")

async def process_course_project(
    course_name: str, 
    structured_course_content: Dict[str, Any], 
    course_plan_id: int, 
    learning_goal: str
):
    logger.info("Processing course project")
    
    try:
        project_description = await generate_project(
            course_name, structured_course_content, learning_goal
        )
        
        project_data = {
            "project": project_description,
            "course_plan_id": course_plan_id
        }
        
        await post_to_api("/api/course-projects/", project_data)
        logger.info("Successfully posted project")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing project: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error processing project: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    logger.info("Starting Course Generator API server...")
    logger.info(f"Statistics will be saved to: {STATS_FILE}")
    logger.info(f"YouTube API {'ENABLED' if YOUTUBE_API_KEY else 'DISABLED'}")
    
    startup_stats = stats_tracker.get_stats()
    logger.info(f"Total courses generated so far: {startup_stats['total_courses_generated']}")
    logger.info(f"Success rate: {startup_stats['success_rate_percentage']}%")
    logger.info(f"Total videos fetched: {startup_stats.get('total_videos_fetched', 0)}")
    
    uvicorn.run(
        app, 
        host="0.0.0.0", 
        port=8001,
        log_level="info"
    )

print("Loaded DJANGO_API_BASE =", DJANGO_API_BASE)
