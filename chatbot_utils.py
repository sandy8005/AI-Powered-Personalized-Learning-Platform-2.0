

import logging
import re
from typing import Any, Dict, Optional, List, Union

from django.db.models import Q
from django.http import HttpRequest
from django.utils import timezone

from .models import (
    CoursePlan,
    CourseTopic,
    LearningProgress,
    TopicCompletion,
    AssignmentSubmission,
    User,
 )


logger = logging.getLogger(__name__)




def _get_user_courses(user_id: int) -> List[CoursePlan]:
    """Returns a list of all courses for a given user."""
    return list(CoursePlan.objects.filter(user_id=user_id).order_by("created_at"))


def _is_clarification_request(message: str) -> bool:
    """Detects if the user is asking for a simpler explanation."""
    msg_lower = message.lower()
    keywords = ["explain simply", "simple terms", "clarify", "easier", "simplify", "eli5"]
    return any(kw in msg_lower for kw in keywords)


def _get_sentiment_subject(message: str, user_courses: List[CoursePlan]) -> Union[bool, str]:
    """
    Detects if the user is expressing frustration or confusion.
    If a specific course is mentioned, it returns the course name.
    Otherwise, it returns True if negative sentiment is found, and False otherwise.
    *** FINAL FIX: Added 'demotivated' and 'stressed' to the keyword list. ***
    """
    msg_lower = message.lower()
    
    
    negative_keywords = [
        "stuck", "confused", "frustrated", "hard", "difficult", 
        "lost", "struggling", "demotivated", "stressed"
    ]
    
    has_negative_sentiment = any(kw in msg_lower for kw in negative_keywords)
    
    if not has_negative_sentiment:
        return False

    
    for course in user_courses:
        if course.course_plan_name.lower() in msg_lower:
            return course.course_plan_name 

    return True  


def _build_progress_feedback(user_id: int, course: CoursePlan) -> str:
    """
    Builds a human-readable progress report for the user for a specific course.
    """
    progress, _ = LearningProgress.objects.get_or_create(user_id=user_id, course_plan=course)
    
    total_topics = CourseTopic.objects.filter(course_plan=course).count()
    
    
    progress.update_progress()
    completed_topics = progress.completed_topics.count()
    
    msg_lines = [
        f"Here's your progress for **{course.course_plan_name}**:",
        f"- Overall progress: **{progress.progress_percentage:.1f}%**",
        f"- Topics completed: **{completed_topics}** / {total_topics}"
    ]

    if total_topics > 0:
        if progress.progress_percentage < 10:
            msg_lines.append("\nYou're just getting started. A great first step is to complete one topic!")
        elif progress.progress_percentage < 70:
            msg_lines.append("\nNice work so far! Keep up the consistent effort.")
        else:
            msg_lines.append("\nYou're getting close to the finish line! This is a great time to review earlier topics.")
            
    return "\n".join(msg_lines)




def find_course_in_message(message: str, user_id: int, request: HttpRequest) -> Optional[CoursePlan]:
    """
    Dynamically finds the best matching course from the user's message.
    If a course is found, it is saved to the user's session.
    """
    if not message:
        return None

    message_lower = message.lower().strip()
    courses = _get_user_courses(user_id)
    if not courses:
        return None

    
    for course in courses:
        if message_lower == course.course_plan_name.lower():
            request.session[f"active_course_{user_id}"] = course.id
            return course

    
    best_match = None
    for course in courses:
        if course.course_plan_name.lower() in message_lower:
            if not best_match or len(course.course_plan_name) > len(best_match.course_plan_name):
                best_match = course
    
    if best_match:
        request.session[f"active_course_{user_id}"] = best_match.id
        return best_match

    return None


def handle_command(message: str, user_id: int, request: HttpRequest, active_course: Optional[CoursePlan]) -> Optional[str]:
    """
    Detects and handles specific user commands for state management.
    """
    msg_lower = message.lower().strip()
    session_key = f"active_course_{user_id}"

    
    if msg_lower in ["bye", "goodbye", "exit"]:
        if session_key in request.session:
            del request.session[session_key]
        return "It was great helping you today! If you have more questions later, just say hi. Happy learning!"

    
    change_match = re.search(r"(change|switch|set)\s+(course|to)\s+(.+)", msg_lower)
    if change_match:
        course_name = change_match.group(3).strip()
        found_course = find_course_in_message(course_name, user_id, request)
        
        if found_course:
            progress, _ = LearningProgress.objects.get_or_create(user_id=user_id, course_plan=found_course)
            if progress.current_topic:
                return (
                    f"Got it! We'll focus on **{found_course.course_plan_name}** from now on.\n"
                    f"Your current topic is: **{progress.current_topic.main_topic} – {progress.current_topic.sub_topic}**."
                )
            else:
                return f"Got it! We'll focus on **{found_course.course_plan_name}** from now on. What would you like to discuss?"
        else:
            return f"I'm sorry, I couldn't find a course named '{course_name}'."

    
    if msg_lower in ["hi", "hello", "hey"] and not active_course:
        if session_key in request.session:
            del request.session[session_key]

        user_courses = _get_user_courses(user_id)
        if user_courses:
            course_lines = [f"{idx}. {cp.course_plan_name}" for idx, cp in enumerate(user_courses, start=1)]
            return "Hello! I’m your AI tutor. Here are your courses:\n" + "\n".join(course_lines) + "\n\nType the course name or number to continue."
        else:
            return "Hello! I’m your AI tutor. It looks like you don’t have any course plans yet."

    return None


def _build_student_profile(user_id: int, course: Optional[CoursePlan]) -> Dict[str, Any]:
    """Builds a JSON-serializable profile for the AI, including progress and submissions."""
    profile: Dict[str, Any] = {"user_id": user_id}
    if not course:
        return profile

    profile["active_course"] = {
        "id": course.id, "name": course.course_plan_name, "learning_goal": course.learning_goal,
        "course_type": course.course_type
    }
    
    progress, _ = LearningProgress.objects.get_or_create(user_id=user_id, course_plan=course)
    
    profile["progress"] = {
        "percentage": progress.progress_percentage,
        "completed_topics": progress.completed_topics.count(),
        "total_topics": CourseTopic.objects.filter(course_plan=course).count(),
        "current_topic": {
            "main_topic": progress.current_topic.main_topic,
            "sub_topic": progress.current_topic.sub_topic
        } if progress.current_topic else None
    }
    
    assignments = AssignmentSubmission.objects.filter(user_id=user_id, assignment__course_plan=course).order_by("-submitted_at")[:3]
    profile["recent_assignments"] = [{"grade": a.grade, "status": a.status} for a in assignments]
    
    return profile




def process_user_message(message: str,
                         user_id: int,
                         request: HttpRequest,
                         context: Optional[Dict[str, Any]] = None) -> str:
    """
    Main router for the AI tutor.
    """
    from .gemini_utils import get_gemini_response

    context = context or {}
    raw_msg = (message or "").strip()
    if not raw_msg:
        return "Please type a question or message so I can help you."

    
    active_course = None
    session_key = f"active_course_{user_id}"
    active_course_id = request.session.get(session_key)
    if active_course_id:
        try:
            active_course = CoursePlan.objects.get(pk=active_course_id, user_id=user_id)
        except CoursePlan.DoesNotExist:
            del request.session[session_key]

    
    command_response = handle_command(raw_msg, user_id, request, active_course)
    if command_response:
        return command_response

    
    if not active_course:
        active_course = find_course_in_message(raw_msg, user_id, request)

    
    if active_course:
        LearningProgress.objects.filter(user_id=user_id, course_plan=active_course).update(last_accessed=timezone.now())
        context["course_plan"] = active_course
    else:
        return "I'm not sure which course you're referring to. Please select a course first by typing its name."

    
    msg_lower = raw_msg.lower()
    
    if "next topic" in msg_lower or "move on" in msg_lower:
        progress, _ = LearningProgress.objects.get_or_create(user_id=user_id, course_plan=active_course)
        all_topics = list(CourseTopic.objects.filter(course_plan=active_course).order_by("week", "id"))
        
        if not all_topics:
            return f"The course **{active_course.course_plan_name}** has no topics defined yet."

        current_topic = progress.current_topic
        if current_topic:
            try:
                current_index = all_topics.index(current_topic)
                next_index = current_index + 1
                if next_index < len(all_topics):
                    next_topic = all_topics[next_index]
                    progress.current_topic = next_topic; progress.save()
                    return f"Great! The next topic is:\n**{next_topic.main_topic} – {next_topic.sub_topic}**."
                else:
                    return f"Congratulations! You have completed all topics in **{active_course.course_plan_name}**."
            except ValueError:
                pass
        
        first_topic = all_topics[0]
        progress.current_topic = first_topic; progress.save()
        return f"Let's get started! The first topic is:\n**{first_topic.main_topic} – {first_topic.sub_topic}**."

    if "review my progress" in msg_lower:
        return _build_progress_feedback(user_id, active_course)

    # 6. Fallback to AI for a conversational response
    user_profile = _build_student_profile(user_id, active_course)
    
    user_courses = _get_user_courses(user_id)
    sentiment_subject = _get_sentiment_subject(raw_msg, user_courses)
    
    user_profile["is_clarification_request"] = _is_clarification_request(raw_msg)
    user_profile["has_negative_sentiment"] = sentiment_subject
    
    context["user_profile"] = user_profile
    
    return get_gemini_response(raw_msg, context=context)

