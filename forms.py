from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileAllowed
from wtforms import StringField, PasswordField, SelectField, SubmitField
from wtforms.validators import InputRequired, Email, Length

class RegisterForm(FlaskForm):
    email = StringField(
        'Email',
        description="Your school email address",
        validators=[InputRequired(), Email(), Length(max=50)]
    )
    password = PasswordField('Password', validators=[InputRequired(), Length(min=4)])
    # Exercise 1: Role selection upon registration
    role = SelectField(
        'Role',
        choices=[('viewer', 'Viewer (Read-Only)'), ('admin', 'Admin (Full Access)')],
        default='viewer'
    )
    submit = SubmitField('Register')

class LoginForm(FlaskForm):
    email = StringField('Email', validators=[InputRequired(), Email()])
    password = PasswordField('Password', validators=[InputRequired()])
    submit = SubmitField('Login')

# Exercise 2: Profile Management Form
class ProfileForm(FlaskForm):
    display_name = StringField('Display Name', validators=[InputRequired(), Length(max=150)])
    profile_pic = FileField(
        'Profile Picture (.jpg, .png, .jpeg)',
        validators=[FileAllowed(['jpg', 'png', 'jpeg'], 'Only .jpg, .png, and .jpeg images are allowed!')]
    )
    submit = SubmitField('Update Profile')
