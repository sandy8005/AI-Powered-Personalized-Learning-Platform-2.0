from datetime import timedelta
from django.shortcuts import render, redirect
from rest_framework import status, generics
from rest_framework.response import Response
from .models import User, CoursePlan, LearningProgress, AssignmentSubmission, ProjectSubmission, ChatContext
from .serializers import UserSerializer, CoursePlanSerializer, CourseTopicSerializer, CourseProjectSerializer
from .forms import RegistrationForm
import re
from django.urls import reverse
from django.http import HttpResponseRedirect
from .models import CourseTopic, LearningProgress, TopicCompletion
import logging
from datetime import datetime
from django.views.decorators.http import require_POST
import json, re, os, tempfile, logging, requests, traceback
import logging
from urllib.parse import urlparse, parse_qs
from .models import CourseMapper  # Add this import
#from .gemini_utils import process_user_message, find_course_in_message
import traceback
from .models import User, CoursePlan, CourseTopic, CourseProject, ChatContext, LearningProgress, TopicCompletion
from django.contrib import messages
from django.contrib.auth import logout
import requests 
from django.http import JsonResponse
from django.conf import settings
from rest_framework.decorators import api_view
from django.db import IntegrityError
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth import authenticate, login
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from .models import CoursePlan, CourseTopic, CourseAssignment, CourseProject, User
from django.utils import timezone
from django.shortcuts import get_object_or_404
from rest_framework import generics
from rest_framework.pagination import PageNumberPagination
from rest_framework.filters import OrderingFilter
from .models import CoursePlan
from .serializers import CoursePlanSerializer
from .models import AssignmentSubmission
from .models import ProjectSubmission
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
from .assignment_grader_v5 import AssignmentGraderV5, GradingConfig
from .project_grader import ProjectGraderV1, ProjectGradingConfig
import logging
import sys
import codecs
#from .chatbot_utils import process_user_message
from django.db import transaction
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.utils.module_loading import import_string
from .gemini_utils import get_gemini_response
from django.db import OperationalError
from myapp.models import (
    ChatContext, CoursePlan, CourseAssignment,
    AssignmentSubmission, LearningProgress
)


if sys.platform == 'win32':
    
    if sys.stdout.encoding != 'utf-8':
        sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'strict')
    if sys.stderr.encoding != 'utf-8':
        sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, 'strict')


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)
@csrf_exempt

def register_user(request):
    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            try:
                
                user = User.objects.create(
                    email=form.cleaned_data['email'],
                    password=form.cleaned_data['password'],  
                    full_name=form.cleaned_data['full_name'],
                    dob=form.cleaned_data['dob']
                )
                
                
                messages.success(request, 'Registration successful! Please log in.')
                
                return redirect('login')
            
            except IntegrityError:
                
                return render(request, 'register.html', {
                    'form': form, 
                    'error': 'An account with this email already exists.'
                })
            except Exception as e:
                
                print(f"Registration error: {str(e)}")
                return render(request, 'register.html', {
                    'form': form, 
                    'error': 'An unexpected error occurred. Please try again.'
                })
    else:
        form = RegistrationForm()

    return render(request, 'register.html', {'form': form})

def contains_whole_word(text, word):
    return re.search(r'\b' + re.escape(word) + r'\b', text) is not None

class UserListCreateAPIView(generics.ListCreateAPIView):
    queryset = User.objects.all()
    serializer_class = UserSerializer


class UserDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    queryset = User.objects.all()
    serializer_class = UserSerializer
    lookup_field = 'user_id'

def login_user(request):
    error = None
    if request.method == 'POST':
        email = request.POST.get('email')
        password = request.POST.get('password')

        try:
            user = User.objects.get(email=email)
            if user.password == password:
                request.session['user_id'] = user.user_id
                print(request.session.get('user_id'))
        
                request.session.save() 
                
                
                return redirect('dashboard') 
            else:
                error = "Invalid credentials. Please try again."
        except User.DoesNotExist:
            error = "User does not exist. Please register first."

    return render(request, 'login.html', {'error': error})

def logout_user(request):
    if 'user_id' in request.session:
        print(f"Logging out user: {request.session.get('user_id')}")  
        del request.session['user_id']  
    else:
        print("No user session to log out.")  
    return redirect('login')  

def safe_save(instance, fields=None):
    try:
        with transaction.atomic():
            instance.save(update_fields=fields)
    except OperationalError:
        
        instance.refresh_from_db()
        instance.save(update_fields=fields)


@csrf_exempt
def chatbot_view(request):
    """
    Unified chatbot view that correctly handles session state and calls the processing logic.
    """
    
    session_user_id = request.session.get("user_id")
    body_user_id = None
    if request.method == "POST":
        try:
            
            if request.content_type == "application/json":
                data = json.loads(request.body.decode("utf-8") or "{}")
            else:
                data = request.POST
            body_user_id = data.get("user_id")
        except (json.JSONDecodeError, AttributeError):
            data = {}
            body_user_id = request.POST.get("user_id")

    user_id = session_user_id or body_user_id
    if not user_id:
        if request.method == "POST":
            return JsonResponse({"status": "error", "message": "User not authenticated."}, status=401)
        return redirect("login")

    try:
        user = get_object_or_404(User, pk=user_id)
    except Exception:
        if request.method == "POST":
            return JsonResponse({"status": "error", "message": "User not found."}, status=404)
        return redirect("login")


   
    chat_context, _ = ChatContext.objects.get_or_create(user=user)
    conversation_history = chat_context.conversation_history if isinstance(chat_context.conversation_history, list) else []

    
    user_course_plans = CoursePlan.objects.filter(user=user)
    active_course = None
    active_course_id = request.session.get(f"active_course_{user.pk}")
    if active_course_id:
        try:
            active_course = user_course_plans.get(pk=active_course_id)
        except CoursePlan.DoesNotExist:
            active_course = None

    
    if request.method == "POST":
        try:
            if request.content_type == "application/json":
                user_message = (json.loads(request.body.decode("utf-8") or "{}").get("message") or "").strip()
            else:
                user_message = (request.POST.get("message") or "").strip()
        except (json.JSONDecodeError, AttributeError):
            user_message = ""

        if not user_message:
            return JsonResponse({"status": "error", "message": "Message cannot be empty."}, status=400)

        
        context_info = {
            "user_id": user.pk,
            "chat_history": conversation_history[-10:], }
        if active_course:
            context_info["course_plan"] = active_course

        try:
            
            from .chatbot_utils import process_user_message
            
            
            reply = process_user_message(
                message=user_message,
                user_id=user.pk,
                request=request, 
                context=context_info,
            )
            

        except Exception as e:
            logger.exception(f"Error in chatbot_view processing: {e}")
            reply = "Sorry, I ran into an internal error while generating a response. Please try again."

        
        conversation_history.append({"role": "user", "text": user_message})
        conversation_history.append({"role": "assistant", "text": reply})
        chat_context.conversation_history = conversation_history[-100:]
        chat_context.save()

        return JsonResponse({"status": "success", "message": reply, "chat_history": chat_context.conversation_history})

    
    template_context = {
        "chat_history": conversation_history,
        "user_course_plans": user_course_plans,
        "active_course": active_course,
        "user": user,
    }
    return render(request, "chatbot.html", template_context)




class CoursePlanCreateAPIView(APIView):
    def post(self, request):
        try:
            data = request.data
            user = get_object_or_404(User, pk=data['user_id'])
            course_plan = CoursePlan.objects.create(
                course_plan_name=data['course_plan_name'],
                learning_goal=data['learning_goal'],
                course_type=data['course_type'],
                user=user,
                number_of_weeks=data.get('number_of_weeks'),
                created_at=data.get('created_at', timezone.now())
            )
            return Response({'course_plan_id': course_plan.id}, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

class CourseTopicCreateAPIView(APIView):
    def post(self, request):
        try:
            data = request.data
            course_plan = get_object_or_404(CoursePlan, pk=data['course_plan_id'])
            topic = CourseTopic.objects.create(
                main_topic=data['main_topic'],
                sub_topic=data['sub_topic'],
                explanation=data.get('explanation'),
                course_plan=course_plan,
                videos=data.get('videos', []),
                week=data.get('week')
            )
            return Response({'topic_id': topic.id}, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

class CourseAssignmentCreateAPIView(APIView):
    def post(self, request):
        try:
            data = request.data
            course_plan = get_object_or_404(CoursePlan, pk=data['course_plan_id'])
            assignment = CourseAssignment.objects.create(
                assignment=data['assignment'],
                course_plan=course_plan,
                week=data['week']
            )
            return Response({'assignment_id': assignment.id}, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

class CourseProjectCreateAPIView(APIView):
    def post(self, request):
        try:
            data = request.data
            course_plan = get_object_or_404(CoursePlan, pk=data['course_plan_id'])
            project = CourseProject.objects.create(
                project=data['project'],
                course_plan=course_plan
            )
            return Response({'project_id': project.id}, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)




class CoursePlanCreateAPIView(APIView):
    def post(self, request):
        
        try:
            data = request.data
            user = get_object_or_404(User, pk=data['user_id'])
            course_plan = CoursePlan.objects.create(
                course_plan_name=data['course_plan_name'],
                learning_goal=data['learning_goal'],
                course_type=data['course_type'],
                user=user,
                number_of_weeks=data.get('number_of_weeks'),
                created_at=data.get('created_at', timezone.now())
            )
            return Response({'course_plan_id': course_plan.id}, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
    
   
    def get(self, request):
        
        user_id = request.query_params.get('user_id')
        
       
        queryset = CoursePlan.objects.all()
        
        
        if user_id:
            queryset = queryset.filter(user_id=user_id)
            
        
        serializer = CoursePlanSerializer(queryset, many=True)
        
        
        return Response(serializer.data)


def dashboard_view(request):
    if 'user_id' not in request.session:
        return redirect('login')
    
    user_id = request.session.get('user_id')
    chat_history_key = f'chat_history_{user_id}'
    chat_history = request.session.get(chat_history_key, [])
    
    
    try:
        user_course_plans = CoursePlan.objects.filter(user_id=user_id)
    except Exception as e:
        print(f"Error fetching course plans: {str(e)}")
        user_course_plans = []
    
    context = {
        'user_id': user_id,
        'chat_history': chat_history,
        'course_plans': user_course_plans
    }
    
    return render(request, "dashboard.html", context)

def home(request):
    return render(request, 'home.html') 

def about(request):
    return render(request, 'about.html')


def course_plan_detail_view(request, course_plan_id):
  
    user_id = request.session.get('user_id')
    if not user_id:
        messages.error(request, "Please log in to view your course plan.")
        return redirect('login')

    try:
        
        user = get_object_or_404(User, pk=user_id)
        course_plan = get_object_or_404(CoursePlan, id=course_plan_id)

       
        if course_plan.user != user:
            messages.error(request, "You don't have permission to view this course plan.")
            return redirect('dashboard')
        
        
        completed_topic_ids = list(TopicCompletion.objects.filter(
            user=user,
            topic__course_plan=course_plan
        ).values_list('topic_id', flat=True))

        
        total_topics = course_plan.topics.count()
        completed_topics_count = len(completed_topic_ids)
        progress_percentage = (completed_topics_count / total_topics * 100) if total_topics > 0 else 0

        progress = {
            "total_topics": total_topics,
            "completed_topics": completed_topics_count,
            "progress_percentage": round(progress_percentage, 1),
        }

        
        parsed_topics = []
        for topic in course_plan.topics.all().order_by('week', 'id'):
            video_data = []
            if topic.videos and isinstance(topic.videos, list):
                for video in topic.videos:
                    if isinstance(video, dict):
                        yt_url = video.get("youtube_url") or video.get("url")
                        video_data.append({
                            "title": video.get("title", "Untitled Video"),
                            "youtube_url": yt_url,
                            "thumbnail": video.get("thumbnail_url") or video.get("thumbnail"),
                            "embed_url": _yt_embed(yt_url),
                        })
            parsed_topics.append({
                "id": topic.id, "week": topic.week, "main_topic": topic.main_topic,
                "sub_topic": topic.sub_topic, "explanation": topic.explanation, "videos": video_data,
            })

        
        submitted_assignment_ids = list(AssignmentSubmission.objects.filter(user=user, assignment__course_plan=course_plan).values_list('assignment_id', flat=True))
        submitted_project_ids = list(ProjectSubmission.objects.filter(user=user, project__course_plan=course_plan).values_list('project_id', flat=True))

        
        assignments_parsed = []
        for assignment in course_plan.assignments.all().order_by('week'):
            try:
                assignment_data = json.loads(assignment.assignment) if isinstance(assignment.assignment, str) else assignment.assignment
                assignments_parsed.append({
                    "id": assignment.id, "week": assignment.week,
                    "description": assignment_data.get("Assignment Description", ""), "tasks": assignment_data.get("Tasks", []),
                })
            except (json.JSONDecodeError, TypeError):
                assignments_parsed.append({
                    "id": assignment.id, "week": assignment.week,
                    "description": assignment.assignment, "tasks": [],
                })

        
        context = {
            "course_plan": course_plan,
            "topics": parsed_topics,
            "assignments_parsed": assignments_parsed,
            "submitted_assignment_ids": submitted_assignment_ids,
            "submitted_project_ids": submitted_project_ids,
            "progress": progress,
            "completed_topic_ids": completed_topic_ids,  
        }

        return render(request, "course_plan_detail.html", context)

    except CoursePlan.DoesNotExist:
        messages.error(request, "Course plan not found.")
        return redirect('dashboard')
    except Exception as e:
       
        logger.error(f"An error occurred in course_plan_detail_view: {e}", exc_info=True)
        messages.error(request, "An unexpected error occurred while trying to load the course.")
        return redirect('dashboard')


def _yt_embed(url: str | None) -> str | None:
    """Return a https://www.youtube.com/embed/<id> URL from a variety of YouTube URL forms."""
    if not url:
        return None
    try:
        u = urlparse(url)
        host = u.netloc.lower()
        path = u.path
        vid = ""

        if "youtu.be" in host:
            vid = path.lstrip("/").split("/")[0]
        elif "youtube.com" in host:
            if path == "/watch":
                vid = parse_qs(u.query).get("v", [""])[0]
            elif path.startswith("/shorts/"):
                vid = path.split("/shorts/")[1].split("/")[0]
            elif path.startswith("/embed/"):
                vid = path.split("/embed/")[1].split("/")[0]

        if not vid:
            return None
        return f"https://www.youtube.com/embed/{vid}"
    except Exception:
        return None


class StandardResultsSetPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = 'page_size'
    max_page_size = 100

class CoursePlanListAPIView(generics.ListAPIView):
    queryset = CoursePlan.objects.all()
    serializer_class = CoursePlanSerializer
    pagination_class = StandardResultsSetPagination
    filter_backends = [OrderingFilter]
    ordering_fields = ['created_at', 'course_plan_name', 'number_of_weeks']
    ordering = ['-created_at']  
    
    def get_queryset(self):
        queryset = CoursePlan.objects.all()
        
        
        user_id = self.request.query_params.get('user_id')
        if user_id:
            queryset = queryset.filter(user_id=user_id)
        
        
        course_type = self.request.query_params.get('course_type')
        if course_type:
            queryset = queryset.filter(course_type=course_type)
            
        
        name = self.request.query_params.get('name')
        if name:
            queryset = queryset.filter(course_plan_name__icontains=name)
            
       
        created_after = self.request.query_params.get('created_after')
        if created_after:
            queryset = queryset.filter(created_at__gte=created_after)
            
        created_before = self.request.query_params.get('created_before')
        if created_before:
            queryset = queryset.filter(created_at__lte=created_before)
        
        return queryset
    
    
def create_course_plan_view(request):
    """View to display the course plan form and handle submissions"""
    
    
    if 'user_id' not in request.session:
        return redirect('login')
    
    if request.method == 'POST':
        
        course_data = {
            'course_plan_name': request.POST.get('course_plan_name'),
            'learning_goal': request.POST.get('learning_goal'),
            'course_type': request.POST.get('course_type'),
            'user_id': request.session.get('user_id'),
            'start_date': request.POST.get('start_date'),
            'end_date': request.POST.get('end_date')
        }
        
        try:
            
            api_response = requests.post('http://localhost:8001/api/course-plans/', json=course_data)
            
            if api_response.status_code == 200:
                
                try:
                    course_plan_id = api_response.json().get('course_plan_id')
                    if course_plan_id:
                        
                        new_course = CoursePlan.objects.get(id=course_plan_id)
                        
                        
                        create_learning_progress(request.session.get('user_id'), new_course)
                        
                        messages.success(request, "Course plan created successfully! Your learning progress has been initialized.")
                    else:
                        messages.success(request, "Course plan created successfully! Please wait while content is generated.")
                except Exception as e:
                    print(f"Error setting up learning progress: {str(e)}")
                    messages.success(request, "Course plan created successfully! Please wait while content is generated.")
                
                return redirect('dashboard')  
            else:
                error_detail = api_response.json().get('detail', 'Unknown error occurred')
                return render(request, 'course_plan_form.html', {'error': error_detail})
                
        except requests.RequestException as e:
            return render(request, 'course_plan_form.html', {'error': f"Service error: {str(e)}"})
    
    
    return render(request, 'course_plan_form.html')


def create_learning_progress(user_id, course_plan):
    """Create a learning progress record for a newly created course"""
    
    first_topic = course_plan.topics.all().order_by('id').first()
    
    if first_topic:
        
        LearningProgress.objects.create(
            user_id=user_id,
            course_plan=course_plan,
            current_topic=first_topic,
            progress_percentage=0
        )
        return True
    return False


def create_learning_progress(user_id, course_plan):
    """Create a learning progress record for a newly created course"""
    
    first_topic = course_plan.topics.all().order_by('id').first()
    
    if first_topic:
        
        LearningProgress.objects.create(
            user_id=user_id,
            course_plan=course_plan,
            current_topic=first_topic,
            progress_percentage=0
        )
        return True
    return False

def delete_course_plan(request, course_plan_id):
    try:
        course_plan = CoursePlan.objects.get(id=course_plan_id)
        
        
        from .models import CourseMapper
        try:
            CourseMapper.objects.filter(course_plan=course_plan).delete()
        except Exception as mapper_error:
            print(f"Error handling CourseMapper: {mapper_error}")
        
        
        LearningProgress.objects.filter(course_plan=course_plan).delete()
        course_plan.topics.all().delete()
        course_plan.assignments.all().delete()
        course_plan.projects.all().delete()
        
        course_plan.delete()
        
        messages.success(request, f"Course '{course_plan.course_plan_name}' has been deleted successfully.")
        return redirect('dashboard')
    
    except Exception as e:
        print(f"Unexpected error deleting course plan: {e}")
        messages.error(request, f"An error occurred: {str(e)}")
        return redirect('dashboard')
    

def submit_assignment(request, assignment_id):
    user_id = request.session.get('user_id')
    if not user_id:
        messages.error(request, "You must be logged in to submit an assignment.")
        return redirect('login')

    try:
        user = get_object_or_404(User, pk=user_id)
        assignment = get_object_or_404(CourseAssignment, id=assignment_id)
    except Exception:
        messages.error(request, "The requested assignment could not be found.")
        return redirect('dashboard')

    
    if assignment.course_plan.user != user:
        messages.error(request, "You do not have permission to submit to this assignment.")
        return redirect('dashboard')

    
    if request.method == 'POST':
        submission_text = request.POST.get('submission_text', '')
        submission_file = request.FILES.get('submission_file')

        if not submission_text and not submission_file:
            messages.error(request, 'Please provide a file or paste your code/answer to submit.')
            return redirect('submit-assignment', assignment_id=assignment_id)

        file_path_for_grader = None
        temp_file_created = False
        
        try:
            
            submission, _ = AssignmentSubmission.objects.update_or_create(
                user=user,
                assignment=assignment,
                defaults={
                    'submission_file': submission_file,
                    'submission_text': submission_text,
                    'submitted_at': timezone.now(),
                    'status': 'submitted',
                    'grade': None,
                    'feedback': "Your submission is being processed..."
                }
            )
            
            
            if submission.submission_file:
                file_path_for_grader = submission.submission_file.path
            else:
                
                with tempfile.NamedTemporaryFile(delete=False, suffix=".txt", mode="w", encoding="utf-8") as tmp:
                    tmp.write(submission_text)
                    file_path_for_grader = tmp.name
                temp_file_created = True

            
            assignment_data = json.loads(assignment.assignment) if isinstance(assignment.assignment, str) else assignment.assignment
            grader = AssignmentGraderV5(GradingConfig(strict_mode=False))
            score, feedback = grader.grade_submission(assignment_data, file_path_for_grader)
            
            
            submission.grade = score
            submission.feedback = feedback
            submission.status = 'graded'
            submission.save()

            messages.success(request, f"Assignment graded! Your score: {score:.1f}/100")

           
            PASSING_GRADE_THRESHOLD = 70
            if score >= PASSING_GRADE_THRESHOLD:
                logger.info(f"Grade is >= {PASSING_GRADE_THRESHOLD}. Updating learning progress for user {user_id}.")
                
                
                learning_progress, _ = LearningProgress.objects.get_or_create(
                    user=user,
                    course_plan=assignment.course_plan
                )

                
                topics_for_week = CourseTopic.objects.filter(
                    course_plan=assignment.course_plan,
                    week=assignment.week
                )

                completed_count = 0
                for topic in topics_for_week:
                    
                    _, created = TopicCompletion.objects.get_or_create(
                        user=user,
                        topic=topic,
                        learning_progress=learning_progress
                    )
                    if created:
                        completed_count += 1
                
                if completed_count > 0:
                    
                    learning_progress.update_progress()
                    messages.success(request, f"Congratulations! You've automatically completed {completed_count} topic(s) for Week {assignment.week} by passing the assignment.")
            

        except Exception as e:
            logger.error(f"An error occurred during submission/grading for assignment {assignment_id}: {e}", exc_info=True)
            messages.error(request, f"An unexpected error occurred during the grading process: {e}")
        finally:
           
            if temp_file_created and file_path_for_grader and os.path.exists(file_path_for_grader):
                try:
                    os.unlink(file_path_for_grader)
                except OSError as unlink_error:
                    logger.error(f"Error deleting temporary file {file_path_for_grader}: {unlink_error}")

        return redirect('course-plan-detail', course_plan_id=assignment.course_plan.id)

  
    else:
        existing_submission = AssignmentSubmission.objects.filter(user=user, assignment=assignment).first()
        try:
            assignment_data_display = json.loads(assignment.assignment) if isinstance(assignment.assignment, str) else assignment.assignment
        except (json.JSONDecodeError, TypeError):
            assignment_data_display = {"Assignment Description": str(assignment.assignment), "Tasks": []}
        
        context = {
            'assignment': assignment,
            'assignment_description': assignment_data_display.get('Assignment Description', str(assignment.assignment)),
            'assignment_tasks': assignment_data_display.get('Tasks', []),
            'existing_submission': existing_submission
        }
        return render(request, 'submit_assignment.html', context)

@csrf_exempt

def submit_project(request, project_id):
    """
    Handles project submission (new or resubmission) and orchestrates
    auto-grading using the ProjectGraderV1 engine.
    """
 
    if 'user_id' not in request.session:
        messages.error(request, "You must be logged in to submit a project.")
        return redirect('login')

    user_id = request.session.get('user_id')
    project = get_object_or_404(CourseProject, id=project_id)
    user = get_object_or_404(User, pk=user_id)

   
    if project.course_plan.user_id != user_id:
        messages.error(request, "You do not have permission to submit to this project.")
        return redirect('dashboard')

    if request.method == 'POST':
        submission_file = request.FILES.get('submission_file')
        submission_text = request.POST.get('submission_text', '')

        
        if not submission_file:
            messages.error(request, 'You must upload a PDF or DOCX file for your project submission.')
            return redirect('submit-project', project_id=project_id)


        submission, created = ProjectSubmission.objects.update_or_create(
            user=user,
            project=project,
            defaults={
                'submission_file': submission_file,
                'submission_text': submission_text,
                'submitted_at': timezone.now(),
                'status': 'grading', 
                'grade': None,         
                'feedback': "Your project is in the queue for grading. Please wait..."
            }
        )
        
        
        try:
            logger.info(f"Preparing to grade project submission ID: {submission.id} for User ID: {user_id}")
            
           
            project_data = {
                "description": project.project,
                "learning_goal": project.course_plan.learning_goal
            }

            
            topics_queryset = CourseTopic.objects.filter(course_plan=project.course_plan)
            course_topics = [f"{topic.main_topic}: {topic.sub_topic}" for topic in topics_queryset]

            if not course_topics:
                raise ValueError("No course topics found for this project's course plan. Cannot grade for completeness.")

            
            grader_config = ProjectGradingConfig()
            project_grader = ProjectGraderV1(config=grader_config)
            
            
            file_path = submission.submission_file.path
            
            score, feedback = project_grader.grade_project(
                project_data=project_data,
                course_topics=course_topics,
                file_path=file_path
            )

           
            submission.grade = score
            submission.feedback = feedback
            submission.status = 'graded'
            submission.save()

            messages.success(request, f"Project graded successfully! Your score is {score:.1f}/100.")
            logger.info(f"[GRADING COMPLETE] Score: {score:.1f} for submission {submission.id}")

        except Exception as e:
            
            logger.error(f"A critical error occurred during project grading for submission {submission.id}: {e}", exc_info=True)
            messages.error(request, f"An unexpected error occurred during grading. Please contact support.")
            
           
            submission.status = 'error'
            submission.feedback = f"A system error occurred during grading. Please contact an administrator.\n\nError Details: {e}"
            submission.save()

    
        return redirect('course-plan-detail', course_plan_id=project.course_plan.id)

   
    else:
       
        existing_submission = ProjectSubmission.objects.filter(user=user, project=project).first()
        
        context = {
            'project': project,
            'existing_submission': existing_submission
        }
        return render(request, 'submit_project.html', context)


@csrf_exempt
def view_submissions(request, course_plan_id):
    """
    Shows all submissions (Assignments and Projects) for a specific user and course plan, 
    grouped by week.
    """
    if 'user_id' not in request.session:
        messages.warning(request, "Please log in to view submissions.")
        return redirect('login')

    user_id = request.session.get('user_id')

    try:
        
        course_plan = get_object_or_404(CoursePlan, id=course_plan_id)
        
        
        assignment_submissions = AssignmentSubmission.objects.filter(
            user_id=user_id,
            assignment__course_plan_id=course_plan_id
        ).select_related('assignment')

        project_submissions = ProjectSubmission.objects.filter(
            user_id=user_id,
            project__course_plan_id=course_plan_id
        ).select_related('project')

        
        submissions_by_week = {}

        
        for sub in assignment_submissions:
            
            week = getattr(sub.assignment, 'week', 'Unknown')
            if not week:
                week = 'Unknown'
                
            if week not in submissions_by_week:
                submissions_by_week[week] = {"assignments": [], "projects": []}
            
            
            if sub.assignment_json:
                try:
                    
                    if isinstance(sub.assignment_json, dict):
                        assignment_data = sub.assignment_json
                    else:
                        assignment_data = json.loads(sub.assignment_json)
                    
                    sub.parsed_description = (
                        assignment_data.get("Assignment Description") or 
                        assignment_data.get("Assignment_Description") or 
                        "No description available"
                    )
                    sub.parsed_tasks = assignment_data.get("Tasks", [])
                except (json.JSONDecodeError, TypeError, AttributeError):
                    sub.parsed_description = "No description available"
                    sub.parsed_tasks = []
            else:
                
                try:
                    if hasattr(sub.assignment, 'assignment') and sub.assignment.assignment:
                        assignment_data = json.loads(sub.assignment.assignment)
                        sub.parsed_description = (
                            assignment_data.get("Assignment Description") or 
                            assignment_data.get("Assignment_Description") or 
                            "No description available"
                        )
                        sub.parsed_tasks = assignment_data.get("Tasks", [])
                    else:
                        sub.parsed_description = "No description available"
                        sub.parsed_tasks = []
                except (json.JSONDecodeError, TypeError, AttributeError):
                    sub.parsed_description = "No description available"
                    sub.parsed_tasks = []
            
            submissions_by_week[week]["assignments"].append(sub)

        
        for sub in project_submissions:
            
            week = getattr(sub.project, 'week', None)
            if not week:
                
                week = "Final Project"
            
            if week not in submissions_by_week:
                submissions_by_week[week] = {"assignments": [], "projects": []}
            submissions_by_week[week]["projects"].append(sub)
        
        def sort_key(item):
            week = item[0]
            
            if week == "Unknown":
                return (2, 0)  
            if week == "Final Project":
                return (1, 999)  
            
            try:
                return (0, int(week))  
            except (ValueError, TypeError):
                return (1, str(week))  
        
        submissions_by_week_sorted = dict(sorted(submissions_by_week.items(), key=sort_key))

        context = {
            'course_plan': course_plan,
            'submissions_by_week': submissions_by_week_sorted,
            'user_id': user_id,
        }

        return render(request, 'view_submissions.html', context)

    except CoursePlan.DoesNotExist:
        messages.error(request, f"Course Plan with ID {course_plan_id} not found.")
        return redirect('dashboard')

    except Exception as e:
        logger.error(f"Error loading submissions: {traceback.format_exc()}")
        messages.error(request, f"Error while loading submissions: {str(e)}")
        
        
        return render(request, "view_submissions.html", {
            "course_plan": None,
            "submissions_by_week": {},
            "error": str(e),
        })
    
def mark_topic_complete(request, topic_id):
    
    if request.method == 'POST':
        
        topic = get_object_or_404(CourseTopic, id=topic_id)
        course_plan = topic.course_plan
        
        
        user_id = request.session.get('user_id')
        user = get_object_or_404(User, pk=user_id)

        
        if course_plan.user != user:
            messages.error(request, "You do not have permission to modify this course.")
            return redirect('dashboard')

        
        learning_progress, _ = LearningProgress.objects.get_or_create(
            user=user,
            course_plan=course_plan
        )

       
        TopicCompletion.objects.get_or_create(
            user=user,
            topic=topic,
            learning_progress=learning_progress
        )
        learning_progress.update_progress()

        messages.success(request, f"Topic '{topic.sub_topic}' marked as complete!")

        return HttpResponseRedirect(reverse('course-plan-detail', args=[course_plan.id]))
    return redirect('dashboard')
