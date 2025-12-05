
import logging
from typing import Any, Dict, Optional, List

import requests
from decouple import config


from .rag_utils import rag_retriever

logger = logging.getLogger(__name__)



GEMINI_API_KEY: Optional[str] = config("GEMINI_API_KEY", default=None)


DEFAULT_MODEL_NAME = "gemini-2.5-flash"
GEMINI_MODEL_NAME = config("GEMINI_MODEL_NAME", default=DEFAULT_MODEL_NAME)


API_ENDPOINT = (
    f"https://generativelanguage.googleapis.com/v1beta/models/"
    f"{GEMINI_MODEL_NAME}:generateContent"
 )




def _build_system_prompt(context: Optional[Dict[str, Any]] = None) -> str:
    """
    Creates a personalized and context-aware system prompt for the AI tutor.
    *** FINAL FIX: Added explicit rule to ignore conflicting RAG context. ***
    """
    context = context or {}
    user_profile = context.get("user_profile", {})
    active_course_data = user_profile.get("active_course")
    active_course_name = active_course_data.get("name") if active_course_data else "your course"
    
    parts = [
        "You are AI Tutor — a friendly, patient, and highly knowledgeable learning assistant.",
        "Your primary goal is to help the user learn effectively by providing clear, relevant, and encouraging information."
    ]

    if active_course_name != "your course":
        parts.append(
            f"**CRITICAL RULE: The user's active course is '{active_course_name}'. "
            f"You MUST tailor all your explanations and examples to this specific course, unless the user explicitly mentions another subject in their message."
        )

    
    is_clarification = user_profile.get("is_clarification_request", False)
    has_negative_sentiment = user_profile.get("has_negative_sentiment", False)

    if has_negative_sentiment:
        
        if isinstance(has_negative_sentiment, str):
            subject_of_stress = has_negative_sentiment
            parts.append(
                f"**IMMEDIATE TASK: MOTIVATIONAL SUPPORT.** The user seems to be struggling specifically with **{subject_of_stress}**. "
                f"Your response MUST start with an empathetic message acknowledging their difficulty with **{subject_of_stress}**. "
                f"Then, offer to help them with that specific subject."
            )
        
        else:
            parts.append(
                "**IMMEDIATE TASK: MOTIVATIONAL SUPPORT.** The user seems to be struggling or feeling demotivated. "
                f"Your response MUST start with an empathetic message. Acknowledge their difficulty and then offer to help, "
                f"focusing on their active course, '{active_course_name}'."
            )
        
        
        parts.append(
            "**ABSOLUTE RULE FOR MOTIVATIONAL SUPPORT:** When providing motivational support, you MUST ignore any RAG context that mentions a course name different from the one you are currently focusing on. Your primary source of context is the user's active course."
        )
        

    elif is_clarification:
        parts.append(
            "**IMMEDIATE TASK: CLARIFY CONCEPT.** The user is asking for a simpler explanation. "
            "Your response MUST be a simplified, easy-to-understand explanation of the last topic discussed, using a real-world analogy."
        )
    
    
    parts.extend([
        "\nYour main abilities:\n"
        "1. Answer Questions about course content.\n"
        "2. Clarify Concepts with simple explanations.\n"
        "3. Provide Resources like videos and articles.\n"
        "4. Offer Personalized Feedback on assignments.\n"
        "5. Support Learning Paths by guiding what to study next.\n"
        "6. Give Motivational Support to keep learners engaged.",
        "Be supportive, structured, and easy to follow.",
    ])

    if not has_negative_sentiment and not is_clarification:
        parts.append("Always end with: 'Would you like another example or practice question?'")

    return "\n\n".join(parts)




def _call_gemini_api(prompt: str, chat_history: List[Dict[str, str]]) -> str:
    """Low-level Gemini HTTP call, including chat history."""
    if not GEMINI_API_KEY:
        logger.error("Gemini API key missing! AI service is not configured.")
        return "AI service is not configured. Please add GEMINI_API_KEY to your environment."

    headers = { "Content-Type": "application/json" }
    params = { "key": GEMINI_API_KEY }

    history_payload = []
    for message in chat_history:
        role = "user" if message.get("role") == "user" else "model"
        history_payload.append({"role": role, "parts": [{"text": message.get("text", "")}]})

    current_message = {"role": "user", "parts": [{"text": prompt}]}
    
    body = { "contents": history_payload + [current_message] }

    try:
        logger.info(f"Calling Gemini API: {API_ENDPOINT}")
        r = requests.post(API_ENDPOINT, headers=headers, params=params, json=body, timeout=40)
        r.raise_for_status()
        data = r.json()

        if not data.get("candidates"):
            logger.warning("Gemini API returned no candidates.")
            return "I couldn't form a response. Please try again."

        parts = data["candidates"][0].get("content", {}).get("parts", [])
        texts = [p.get("text", "") for p in parts if "text" in p]
        return "\n".join(texts).strip()

    except requests.exceptions.HTTPError as e:
        logger.error(f"Gemini API HTTP error {e.response.status_code}: {e.response.text[:500]}")
        return "The AI service is temporarily unavailable. Please try again shortly."
    except requests.exceptions.RequestException as e:
        logger.error(f"Gemini API request error: {e}")
        return "There was a network problem connecting to the AI service."
    except Exception as e:
        logger.error(f"An unexpected error occurred during the Gemini API call: {e}", exc_info=True)
        return "Something went wrong while processing the AI response."




def get_gemini_response(
    message: str,
    context: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Main entry point. Builds the prompt, retrieves RAG context, and calls the Gemini API.
    """
    context = context or {}
    
    system_prompt = _build_system_prompt(context)

    rag_snippets = ""
    if rag_retriever.initialized:
        try:
            rag_snippets = rag_retriever.retrieve_relevant_context(message, top_k=3)
        except Exception as e:
            logger.error(f"RAG retrieval failed: {e}")
    
    rag_block = ""
    if rag_snippets:
        rag_block = f"\n\n---\nHere are some relevant notes from the course material:\n{rag_snippets}\n---"

    full_prompt_for_current_turn = (
        system_prompt
        + rag_block
        + f"\n\nBased on all the instructions above, here is the user's latest message:\n'{message}'"
    )

    chat_history = context.get("chat_history", [])

    return _call_gemini_api(full_prompt_for_current_turn, chat_history)
