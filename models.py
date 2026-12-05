from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin

db = SQLAlchemy()

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password = db.Column(db.String(256), nullable=False)
    # Exercise 1: Role-Based Access Control ('admin' or 'viewer')
    role = db.Column(db.String(20), nullable=False, default='viewer')
    # Exercise 2: Profile Management
    display_name = db.Column(db.String(150), nullable=True)
    image_filename = db.Column(db.String(256), nullable=True)

    def __repr__(self):
        return f'<User {self.email} ({self.role})>'

class Student(db.Model):
    __tablename__ = 'students'
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)

    def __repr__(self):
        return f'<Student {self.full_name}>'
