import logging
from datetime import datetime, timezone
from functools import wraps

import cloudinary
import cloudinary.uploader
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_mail import Mail, Message
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from config import Config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config.from_object(Config)

db = SQLAlchemy(app)
mail = Mail(app)

LOCATIONS = [
    "Block 1",
    "Block 2",
    "Block 3",
    "CSE Lab",
    "AI&DS Lab",
    "ECE Lab",
    "Library",
    "Seminar Hall",
    "Auditorium",
    "Girls Hostel",
    "Boys Hostel",
    "Canteen",
    "Parking Area",
    "Girls Restroom",
    "Boys Restroom",
    "Staffroom",
    "Office Room",
    "Principal Office",
    "Dean Office",
    "Corridor",
    "Drinking Water Area",
]

COMPLAINT_STATUSES = ["Pending", "In-Progress", "Resolved"]


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="student")

    complaints = db.relationship("Complaint", backref="user", lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Complaint(db.Model):
    __tablename__ = "complaints"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    location = db.Column(db.String(100), nullable=False)
    image_url = db.Column(db.String(500), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="Pending")
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)


def get_student_alias(user_id: int) -> str:
    """
    Return a privacy-safe alias like 'Student 1', 'Student 2' …
    based on the chronological order of user IDs (excluding the admin).
    The alias is stable: same user_id always gets the same label.
    """
    # Get all non-admin user IDs ordered by id (ascending = registration order)
    student_ids = [
        row.id
        for row in db.session.query(User.id)
        .filter(User.role != "admin")
        .order_by(User.id)
        .all()
    ]
    try:
        index = student_ids.index(user_id) + 1  # 1-based
    except ValueError:
        index = user_id  # fallback (shouldn't happen)
    return f"Student {index}"


def init_cloudinary():
    if (
        app.config["CLOUDINARY_CLOUD_NAME"]
        and app.config["CLOUDINARY_API_KEY"]
        and app.config["CLOUDINARY_API_SECRET"]
    ):
        cloudinary.config(
            cloud_name=app.config["CLOUDINARY_CLOUD_NAME"],
            api_key=app.config["CLOUDINARY_API_KEY"],
            api_secret=app.config["CLOUDINARY_API_SECRET"],
            secure=True,
        )
        return True
    return False


def cloudinary_configured():
    return bool(
        app.config["CLOUDINARY_CLOUD_NAME"]
        and app.config["CLOUDINARY_API_KEY"]
        and app.config["CLOUDINARY_API_SECRET"]
    )


def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in app.config["ALLOWED_EXTENSIONS"]
    )


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            flash("Access denied. Admin privileges required.", "danger")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)

    return wrapped


def send_complaint_submitted_emails(complaint, user):
    """
    Send two emails on new complaint:
      - Admin gets full details (with privacy alias instead of real name/email)
      - Student gets a confirmation (addressed personally, status info only)
    """
    if not app.config.get("MAIL_USERNAME") or not app.config.get("MAIL_PASSWORD"):
        logger.warning("Mail credentials not configured; skipping notification emails.")
        return

    admin_email = app.config["ADMIN_EMAIL"]
    timestamp = complaint.created_at.strftime("%Y-%m-%d %H:%M UTC")
    alias = get_student_alias(user.id)

    # --- Email to Admin ---
    # Use alias only; never expose real username or email to the admin view
    admin_body = (
        f"A new campus infrastructure complaint has been submitted.\n\n"
        f"Complaint ID : #{complaint.id}\n"
        f"Title        : {complaint.title}\n"
        f"Location     : {complaint.location}\n"
        f"Submitted By : {alias}\n"
        f"Date         : {timestamp}\n\n"
        f"Description:\n{complaint.description}\n"
    )
    if complaint.image_url:
        admin_body += f"\nProof Image: {complaint.image_url}\n"

    # --- Confirmation Email to Student ---
    # Addressed generically; no alias label needed here
    user_body = (
        f"Hello,\n\n"
        f"Your complaint has been received and is currently marked as Pending.\n\n"
        f"Complaint ID : #{complaint.id}\n"
        f"Title        : {complaint.title}\n"
        f"Location     : {complaint.location}\n"
        f"Status       : {complaint.status}\n\n"
        f"You will receive an email when the status is updated.\n"
    )

    try:
        mail.send(
            Message(
                subject=f"New Complaint #{complaint.id}: {complaint.title}",
                recipients=[admin_email],
                body=admin_body,
            )
        )
        mail.send(
            Message(
                subject="Complaint Submitted Successfully",
                recipients=[user.email],
                body=user_body,
            )
        )
    except Exception as exc:
        logger.exception("Failed to send complaint submission emails: %s", exc)
        flash(
            "Complaint saved, but email notifications could not be sent.",
            "warning",
        )


def send_status_update_email(complaint, user, old_status):
    """Notify the student (by their real email) when their complaint status changes."""
    if not app.config.get("MAIL_USERNAME") or not app.config.get("MAIL_PASSWORD"):
        logger.warning("Mail credentials not configured; skipping status update email.")
        return

    body = (
        f"Hello,\n\n"
        f"The status of your complaint has been updated.\n\n"
        f"Complaint ID    : #{complaint.id}\n"
        f"Title           : {complaint.title}\n"
        f"Location        : {complaint.location}\n"
        f"Previous Status : {old_status}\n"
        f"New Status      : {complaint.status}\n\n"
        f"Thank you for helping us maintain campus infrastructure.\n"
    )

    try:
        mail.send(
            Message(
                subject="Complaint Status Updated",
                recipients=[user.email],
                body=body,
            )
        )
    except Exception as exc:
        logger.exception("Failed to send status update email: %s", exc)
        flash(
            "Status updated, but the notification email could not be sent.",
            "warning",
        )


def init_db():
    db.create_all()
    admin = User.query.filter_by(email=app.config["ADMIN_EMAIL"]).first()
    if not admin:
        admin = User(
            username="admin",
            email=app.config["ADMIN_EMAIL"],
            role="admin",
        )
        admin.set_password(app.config["ADMIN_PASSWORD"])
        db.session.add(admin)
        db.session.commit()
        logger.info("Default admin account created: %s", app.config["ADMIN_EMAIL"])


@app.context_processor
def inject_globals():
    return {
        "current_user_id": session.get("user_id"),
        "current_user_role": session.get("role"),
        "current_username": session.get("username"),
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not email or not password or not confirm_password:
            flash("All fields are required.", "danger")
            return render_template("register.html")

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("register.html")

        if User.query.filter_by(email=email).first():
            flash("An account with this email already exists.", "danger")
            return render_template("register.html")

        user = User(username=username, email=email, role="student")
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        flash("Registration successful. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        if session.get("role") == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Email and password are required.", "danger")
            return render_template("login.html")

        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            session["user_id"] = user.id
            session["role"] = user.role
            session["username"] = user.username
            flash(f"Welcome back, {user.username}!", "success")

            if user.role == "admin":
                return redirect(url_for("admin_dashboard"))
            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.route("/dashboard")
@login_required
def dashboard():
    if session.get("role") == "admin":
        return redirect(url_for("admin_dashboard"))

    complaints = (
        Complaint.query.filter_by(user_id=session["user_id"])
        .order_by(Complaint.created_at.desc())
        .all()
    )
    return render_template("dashboard.html", complaints=complaints)


@app.route("/admin/dashboard", methods=["GET", "POST"])
@admin_required
def admin_dashboard():
    if request.method == "POST":
        complaint_id = request.form.get("complaint_id", type=int)
        new_status = request.form.get("status", "").strip()

        if not complaint_id or new_status not in COMPLAINT_STATUSES:
            flash("Invalid status update request.", "danger")
            return redirect(url_for("admin_dashboard"))

        complaint = Complaint.query.get_or_404(complaint_id)
        old_status = complaint.status

        if old_status != new_status:
            complaint.status = new_status
            db.session.commit()
            send_status_update_email(complaint, complaint.user, old_status)
            flash(f"Complaint #{complaint.id} status updated to {new_status}.", "success")
        else:
            flash("No change in status.", "info")

        return redirect(url_for("admin_dashboard"))

    complaints = Complaint.query.order_by(Complaint.created_at.desc()).all()

    # Build privacy aliases for every complaint's user
    aliases = {c.id: get_student_alias(c.user_id) for c in complaints}

    return render_template(
        "admin_dashboard.html",
        complaints=complaints,
        statuses=COMPLAINT_STATUSES,
        aliases=aliases,
    )


@app.route("/complaint/new", methods=["GET", "POST"])
@login_required
def file_complaint():
    try:
        if session.get("role") == "admin":
            flash("Admins cannot file complaints from this form.", "info")
            return redirect(url_for("admin_dashboard"))

        if request.method == "POST":
            title = request.form.get("title", "").strip()
            description = request.form.get("description", "").strip()
            location = request.form.get("location", "").strip()
            image_file = request.files.get("image")

            if not title or not description or not location:
                flash("Title, description, and location are required.", "danger")
                return render_template("file_complaint.html", locations=LOCATIONS)

            if location not in LOCATIONS:
                flash("Please select a valid location.", "danger")
                return render_template("file_complaint.html", locations=LOCATIONS)
            image_url = None
            if image_file and image_file.filename:
                if not allowed_file(image_file.filename):
                    flash(
                        "Invalid image type. Allowed: png, jpg, jpeg, gif, webp.",
                        "danger",
                    )
                    return render_template("file_complaint.html", locations=LOCATIONS)

                if not cloudinary_configured():
                    flash(
                        "Image upload is unavailable (Cloudinary not configured). "
                        "Complaint saved without image.",
                        "warning",
                    )
                else:
                    try:
                        filename = secure_filename(image_file.filename)
                        upload_result = cloudinary.uploader.upload(
                            image_file,
                            folder="campus_complaints",
                            public_id=f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{filename.rsplit('.', 1)[0]}",
                        )
                        image_url = upload_result.get("secure_url")
                    except Exception as exc:
                        logger.exception("Cloudinary upload failed: %s", exc)
                        flash(
                            "Image upload failed. Complaint saved without image.",
                            "warning",
                        )

            user = db.session.get(User, session["user_id"])
            complaint = Complaint(
                title=title,
                description=description,
                location=location,
                image_url=image_url,
                status="Pending",
                user_id=user.id,
            )
            db.session.add(complaint)
            db.session.commit()

            send_complaint_submitted_emails(complaint, user)
            flash("Your complaint has been submitted successfully.", "success")
            return redirect(url_for("dashboard"))
        except Exception as e:
            import traceback
            error_trace = traceback.format_exc()
            return f"<h1>Debug Error</h1><pre>{error_trace}</pre>", 500
        
        return render_template("file_complaint.html", locations=LOCATIONS)


with app.app_context():
    init_cloudinary()
    init_db()


if __name__ == "__main__":
    app.run(debug=True)
