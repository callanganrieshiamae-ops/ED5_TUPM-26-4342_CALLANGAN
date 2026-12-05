# Step 1: Import necessary libraries and modules
import os
import json
import time
from flask import Flask, render_template, redirect, url_for, request, flash, send_from_directory
from flask_login import LoginManager, login_user, login_required, logout_user, current_user
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

# Step 2: Import forms, models, and AGR-01 analytics pipeline
from forms import RegisterForm, LoginForm, ProfileForm
from models import db, User, Student
from analytics import run_full_pipeline, PipelineError

# Step 3: Initialize Flask app with instance-relative config
app = Flask(__name__, instance_relative_config=True)
BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Security: Load secret key from environment variable (never hardcoded in source)
app.config['SECRET_KEY'] = os.environ.get('FLASK_SECRET_KEY') or os.urandom(24)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(app.instance_path, 'app.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = os.path.join(app.static_folder, 'uploads')

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg'}
ALLOWED_MIMETYPES = {'image/png', 'image/jpeg'}


def allowed_file(file):
    if not file or '.' not in file.filename:
        return False
    ext = file.filename.rsplit('.', 1)[1].lower()
    return ext in ALLOWED_EXTENSIONS and file.mimetype in ALLOWED_MIMETYPES


# Step 6: Initialize database, CSRF protection, and Login manager
db.init_app(app)
csrf = CSRFProtect(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = "Please sign in to access the protected Research Dashboard and Analytics."


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def get_or_run_analysis(force_refresh: bool = False):
    """Loads cached JSON results or runs the 8-stage AGR-01 pipeline and measures runtime."""
    summary_path = os.path.join(BASE_DIR, "outputs", "tables", "analysis_summary.json")
    start_time = time.perf_counter()

    if force_refresh or not os.path.exists(summary_path):
        results = run_full_pipeline(BASE_DIR)
    else:
        with open(summary_path, "r", encoding="utf-8") as f:
            results = json.load(f)

    elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
    return results, elapsed_ms


# ==============================================================================
# PUBLIC ROUTES (HOME, ABOUT, CONTACT, AUTH)
# ==============================================================================
@app.route('/')
def home():
    return render_template('home.html', name="Rishabien Callangan", section="TUPM-26-4342")


@app.route('/about')
def about():
    return render_template('about.html')


@app.route('/contact')
def contact():
    return render_template('contact.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    form = RegisterForm()
    if form.validate_on_submit():
        existing_user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if existing_user:
            flash("Email already registered.")
            return redirect(url_for('register'))
        hashed_pw = generate_password_hash(form.password.data)
        user = User(email=form.email.data.strip().lower(), password=hashed_pw, role=form.role.data)
        db.session.add(user)
        db.session.commit()
        flash(f"Registration successful as {form.role.data}! Please sign in.")
        return redirect(url_for('login'))
    return render_template('register.html', form=form)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if user and check_password_hash(user.password, form.password.data):
            login_user(user)
            flash("Logged in successfully.")
            return redirect(url_for('dashboard'))
        else:
            flash("Invalid email or password.")
    return render_template('login.html', form=form)


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash("You have been logged out.")
    return redirect(url_for('home'))


# ==============================================================================
# PROTECTED AGR-01 RESEARCH DASHBOARD & ANALYTICS ROUTES
# ==============================================================================
@app.route('/dashboard', methods=['GET', 'POST'])
@login_required
def dashboard():
    force_refresh = request.method == 'POST'
    results = None
    elapsed_ms = 0.0
    try:
        results, elapsed_ms = get_or_run_analysis(force_refresh=force_refresh)
        if force_refresh:
            flash(f"AGR-01 Analysis Pipeline re-executed successfully in {elapsed_ms} ms!")
    except PipelineError as e:
        flash(f"Data Pipeline Error: {str(e)}")
    except Exception as e:
        flash(f"Unexpected Processing Error: {str(e)}")

    return render_template('dashboard.html', results=results, elapsed_ms=elapsed_ms)


@app.route('/dataset')
@login_required
def dataset():
    results = None
    try:
        results, _ = get_or_run_analysis(force_refresh=False)
    except Exception as e:
        flash(f"Error loading dataset view: {str(e)}")
    return render_template('dataset.html', results=results)


@app.route('/protected/static-chart/<path:filename>')
@login_required
def protected_static_chart(filename):
    return send_from_directory(os.path.join(BASE_DIR, "outputs", "static"), filename)


@app.route('/protected/animation/<path:filename>')
@login_required
def protected_animation(filename):
    return send_from_directory(os.path.join(BASE_DIR, "outputs", "animations"), filename)


# ==============================================================================
# ACTIVITY 10 EXISTING ROUTES (STUDENTS & PROFILE)
# ==============================================================================
@app.route('/students')
@login_required
def students():
    student_list = Student.query.order_by(Student.full_name).all()
    return render_template('students.html', students=student_list)


@app.route('/add-student', methods=['POST'])
@login_required
def add_student():
    if current_user.role != 'admin':
        flash("Permission denied: Only admin users can add students.")
        return redirect(url_for('students'))
    name = request.form['name']
    email = request.form['email']
    student = Student(full_name=name, email=email)
    db.session.add(student)
    db.session.commit()
    flash("Student added successfully.")
    return redirect(url_for('students'))


@app.route('/delete-student/<int:id>')
@login_required
def delete_student(id):
    if current_user.role != 'admin':
        flash("Permission denied: Only admin users can delete students.")
        return redirect(url_for('students'))
    student = Student.query.get_or_404(id)
    db.session.delete(student)
    db.session.commit()
    flash("Student deleted.")
    return redirect(url_for('students'))


@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    user = db.session.get(User, current_user.id)
    form = ProfileForm(obj=user)
    if form.validate_on_submit():
        user.display_name = form.display_name.data
        file = form.profile_pic.data
        if file:
            if allowed_file(file):
                os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
                filename = secure_filename(f"user_{user.id}_{file.filename}")
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
                user.image_filename = filename
            else:
                flash("Invalid image file. Only .jpg, .png, and .jpeg are allowed.")
                return redirect(url_for('profile'))
        db.session.commit()
        flash("Profile updated successfully!")
        return redirect(url_for('profile'))
    return render_template('profile.html', form=form)


@app.errorhandler(404)
def page_not_found(e):
    return render_template('404.html'), 404


if __name__ == '__main__':
    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    with app.app_context():
        db.create_all()
    app.run(debug=True)
