from django.urls import path
from django.views.generic import TemplateView
from rest_framework.urlpatterns import format_suffix_patterns
from .views import (
    home, about, register_user, login_user, logout_user,
    dashboard_view, course_plan_detail_view, create_course_plan_view,
    delete_course_plan, submit_assignment, submit_project, view_submissions,
    UserListCreateAPIView, UserDetailAPIView,
    CoursePlanCreateAPIView, CoursePlanListAPIView,
    CourseTopicCreateAPIView, CourseAssignmentCreateAPIView,
    CourseProjectCreateAPIView, chatbot_view,mark_topic_complete,
)

urlpatterns = [
    # Web UI
    path('', home, name='home'),
    path('about/', about, name='about'),
    path('register/', register_user, name='register'),
    path('login/', login_user, name='login'),
    path('dashboard/', dashboard_view, name='dashboard'),
    path('logout/', logout_user, name='logout'),
    
    # Chatbot
    path("chatbot/", chatbot_view, name="chatbot"),
    path("api/chatbot/", chatbot_view, name="chatbot_api"),



    path('course-plans/<int:course_plan_id>/', course_plan_detail_view, name='course-plan-detail'),
    path('topics/<int:topic_id>/complete/', mark_topic_complete, name='mark-topic-complete'),
    path('create-course-plan/', create_course_plan_view, name='create-course-plan-form'),
    path('course-plans/<int:course_plan_id>/delete/', delete_course_plan, name='delete-course-plan'),

    # Submission
    path('assignments/<int:assignment_id>/submit/', submit_assignment, name='submit-assignment'),
    path('projects/<int:project_id>/submit/', submit_project, name='submit-project'),
    path('course-plans/<int:course_plan_id>/submissions/', view_submissions, name='view-submissions'),

    # API
    path('api/users/', UserListCreateAPIView.as_view(), name='user-list-create'),
    path('api/users/<int:pk>/', UserDetailAPIView.as_view(), name='user-detail'),

    path('api/course-plans/', CoursePlanCreateAPIView.as_view(), name='create-course-plan'),
    path('api/course-plans/list/', CoursePlanListAPIView.as_view(), name='list-course-plans'),

    path('api/course-topics/', CourseTopicCreateAPIView.as_view(), name='create-course-topic'),
    path('api/course-assignments/', CourseAssignmentCreateAPIView.as_view(), name='create-course-assignment'),
    path('api/course-projects/', CourseProjectCreateAPIView.as_view(), name='create-course-project'),
]

urlpatterns = format_suffix_patterns(urlpatterns)