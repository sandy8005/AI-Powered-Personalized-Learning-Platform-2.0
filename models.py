from django.db import models
import re
from django.core.exceptions import ValidationError
from datetime import datetime
from django.utils import timezone


class User(models.Model):
    user_id = models.AutoField(primary_key=True) 
    email = models.EmailField(unique=True)
    password = models.CharField(max_length=128)
    full_name = models.CharField(max_length=255)
    dob = models.DateField()

    def __str__(self):
        return self.email

    
    def clean(self):
        password = self.password
        if len(password) < 8:
            raise ValidationError("Password must be at least 8 characters long.")
        if not any(char.isdigit() for char in password):
            raise ValidationError("Password must contain at least one number.")
        if not any(char.islower() for char in password):
            raise ValidationError("Password must contain at least one lowercase letter.")
        if not any(char.isupper() for char in password):
            raise ValidationError("Password must contain at least one uppercase letter.")
        if not any(char in "!@#$%^&*()-_=+[]{}|;:'\",.<>?/`~" for char in password):
            raise ValidationError("Password must contain at least one special character.")
        
        super().clean()

class CourseType(models.TextChoices):
    COURSE = 'course', 'Course'
    COURSE_ASSIGNMENT = 'course_assignment', 'Course & Assignment'
    COURSE_ASSIGNMENT_PROJECT = 'course_assignment_project', 'Course, Assignment & Project'


class CoursePlan(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)  # Reference to User model
    course_plan_name = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)  
    learning_goal = models.TextField()
    course_type = models.CharField(max_length=30, choices=CourseType.choices)
    number_of_weeks = models.IntegerField(null=True,blank=True)

    def __str__(self):
        return self.course_plan_name


class CourseTopic(models.Model):
    main_topic = models.TextField()
    sub_topic = models.TextField()
    explanation = models.TextField(null=True,blank=True)
    course_plan = models.ForeignKey(CoursePlan, on_delete=models.CASCADE, related_name='topics')
    week = models.TextField(null=True,blank=True)
    #week = models.IntegerField(null=True,blank=True)
    videos = models.JSONField(default=list, blank=True, null=True)
    def __str__(self):
        return f"{self.main_topic} - {self.sub_topic}"


class CourseProject(models.Model):
    course_plan = models.ForeignKey(CoursePlan, on_delete=models.CASCADE, related_name='projects')
    project = models.TextField()

    def __str__(self):
        return f"Project for: {self.course_plan.course_plan_name}"


class CourseAssignment(models.Model):
    id = models.AutoField(primary_key=True)
    course_plan = models.ForeignKey(CoursePlan, on_delete=models.CASCADE, related_name='assignments')
    assignment = models.TextField()
    week = models.TextField()

    def __str__(self):
        return f"Assignment for: {self.course_plan.course_plan_name} (Week {self.week})"



class ChatContext(models.Model):
    user = models.OneToOneField(
        User, on_delete=models.CASCADE,
        primary_key=True,
        related_name='chat_context'
    )

    
    current_topic = models.CharField(max_length=255, blank=True, null=True)

   
    last_question = models.TextField(blank=True, null=True)

    
    conversation_state = models.CharField(max_length=50, default='general')

   
    conversation_history = models.JSONField(default=list, blank=True)

    
    conversation_json = models.JSONField(default=list, blank=True)

    active_course = models.ForeignKey(
        CoursePlan,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='chat_contexts'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    last_updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Chat context for {self.user.email}"

    def clear_history(self):
        self.conversation_history = []
        self.conversation_json = []
        self.save()

    


class LearningProgress(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="learning_progress")
    course_plan = models.ForeignKey(
        CoursePlan, on_delete=models.CASCADE, related_name="learning_progress"
    )
    current_topic = models.ForeignKey(
        CourseTopic,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="current_in_progress",
    )
    completed_topics = models.ManyToManyField(
        CourseTopic,
        through="TopicCompletion",
        related_name="learning_progress_records",
        blank=True,
    )
    progress_percentage = models.FloatField(default=0.0)
    last_updated = models.DateTimeField(auto_now=True)
    last_accessed = models.DateTimeField(auto_now=True)
    ...
    def update_progress(self):
        total_topics = CourseTopic.objects.filter(course_plan=self.course_plan).count()
        completed_topics_count = TopicCompletion.objects.filter(
            learning_progress=self, topic__course_plan=self.course_plan
        ).count()

        if total_topics > 0:
            self.progress_percentage = (completed_topics_count / total_topics) * 100.0
        else:
            self.progress_percentage = 0.0

        self.last_updated = timezone.now()
        self.save()



class TopicCompletion(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    learning_progress = models.ForeignKey('LearningProgress', on_delete=models.CASCADE,null=True)  # Add this line
    topic = models.ForeignKey(CourseTopic, on_delete=models.CASCADE)
    completed_at = models.DateTimeField(auto_now_add=True)
    comprehension_level = models.IntegerField(default=0)  
    
    class Meta:
        unique_together = ('user', 'topic')



class CourseCategory(models.Model):
    """Categories of courses (e.g., Programming, Gardening, Languages, etc.)"""
    name = models.CharField(max_length=100)
    keywords = models.TextField(help_text="Comma-separated keywords associated with this category")
    
    def __str__(self):
        return self.name

class TopicTemplate(models.Model):
    """Templates for topic explanations based on category"""
    course_category = models.ForeignKey(CourseCategory, on_delete=models.CASCADE, related_name='templates')
    keyword = models.CharField(max_length=100, help_text="Keyword to match in topic names")
    explanation = models.TextField(blank=True, null=True)
    analogy = models.TextField(blank=True, null=True)
    example = models.TextField(blank=True, null=True)
    metaphor = models.TextField(blank=True, null=True)
    resources = models.TextField(blank=True, null=True, help_text="Comma-separated resource suggestions")
    practice_questions = models.TextField(blank=True, null=True, help_text="Semicolon-separated practice questions")
    
    def __str__(self):
        return f"{self.course_category.name}: {self.keyword}"

class CourseMapper(models.Model):
    course_plan = models.OneToOneField(CoursePlan, on_delete=models.CASCADE)
    category = models.ForeignKey(CourseCategory, on_delete=models.SET_NULL, null=True)
    auto_categorized = models.BooleanField(default=True)
    last_updated = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.course_plan.course_plan_name} -> {self.category.name if self.category else 'Uncategorized'}"
    


class AssignmentSubmission(models.Model):
    """Model to track assignment submissions by users"""
    STATUS_CHOICES = [
        ('pending', 'Pending Review'),
        ('submitted', 'Submitted'),
        ('reviewed', 'Reviewed'),
        ('graded', 'Graded'),
    ]
    
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='assignment_submissions')
    assignment = models.ForeignKey(CourseAssignment, on_delete=models.CASCADE, related_name='submissions')
    submission_file = models.FileField(upload_to='assignments/%Y/%m/%d/', null=True, blank=True)
    submission_text = models.TextField(blank=True, null=True, help_text="Text submission or notes")
    submission_url = models.URLField(blank=True, null=True, help_text="Link to external submission (GitHub, etc.)")
    submitted_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='submitted')
    grade = models.FloatField(null=True, blank=True)
    feedback = models.TextField(blank=True, null=True)
    assignment_json = models.JSONField(default=dict, blank=True, null=True)

    
    class Meta:
        unique_together = ('user', 'assignment')
        ordering = ['-submitted_at']
    
    def __str__(self):
        return f"{self.user.full_name} - {self.assignment.course_plan.course_plan_name} Week {self.assignment.week}"


class ProjectSubmission(models.Model):
    """
    Model to track project submissions by users.
    This model is designed to work with the ProjectGraderV1.
    """
    STATUS_CHOICES = [
        ('submitted', 'Submitted'),
        ('grading', 'Grading'),
        ('graded', 'Graded'),
        ('error', 'Error during Grading'),
    ]
    
    
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='project_submissions')
    
   
    project = models.ForeignKey(CourseProject, on_delete=models.CASCADE, related_name='submissions')
    

    submission_file = models.FileField(upload_to='projects/%Y/%m/%d/', null=True, blank=True)
    
   
    submission_text = models.TextField(blank=True, null=True, help_text="Optional notes from the user")
    
    
    submitted_at = models.DateTimeField(auto_now_add=True)
    
    
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='submitted')
    
   
    grade = models.FloatField(null=True, blank=True)
    
    
    feedback = models.TextField(blank=True, null=True)
    
    class Meta:
        
        unique_together = ('user', 'project')
        
        
        ordering = ['-submitted_at']
    
    def __str__(self):
        """
        String representation for the Django admin panel.
        """
        return f"{self.user.full_name} - {self.project.course_plan.course_plan_name} Project"

