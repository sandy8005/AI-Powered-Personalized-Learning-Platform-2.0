# myapp/forms.py

from django import forms

class RegistrationForm(forms.Form):
    #user_id = forms.IntegerField(label='User ID')
    email = forms.EmailField(label='Email')
    password = forms.CharField(label='Password', widget=forms.PasswordInput)
    full_name = forms.CharField(label='Full Name')
    dob = forms.DateField(label='Date of Birth', widget=forms.DateInput(attrs={'type': 'date'}))
