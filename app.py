import os
import sqlite3
from datetime import datetime
from functools import wraps

from flask import (
    Flask, render_template, request, redirect,
    url_for, session, jsonify, send_from_directory
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename


# ==================================================
# FLASK CONFIGURATION
# ==================================================

app = Flask(__name__)

app.secret_key = os.environ.get(
    "CAMPUSFLOW_SECRET_KEY",
    "campusflow-demo-secret-key-change-before-production"
)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "campus.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}


# ==================================================
# DATABASE
# ==================================================

def get_db():
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def column_exists(db, table, column):
    columns = db.execute(
        f"PRAGMA table_info({table})"
    ).fetchall()

    return any(item["name"] == column for item in columns)


def init_db():
    db = get_db()

    db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'student',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS rooms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            building TEXT NOT NULL,
            floor INTEGER NOT NULL,
            capacity INTEGER NOT NULL,
            facilities TEXT DEFAULT '',
            status TEXT DEFAULT 'Available'
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id INTEGER NOT NULL,
            organizer TEXT NOT NULL,
            purpose TEXT NOT NULL,
            date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            status TEXT DEFAULT 'Pending',
            user_id INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(room_id) REFERENCES rooms(id),
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS issues (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            room TEXT NOT NULL,
            category TEXT NOT NULL,
            priority TEXT NOT NULL,
            description TEXT NOT NULL,
            image TEXT,
            staff TEXT,
            status TEXT DEFAULT 'Reported',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            user_id INTEGER,
            assigned_staff_id INTEGER,
            remarks TEXT DEFAULT '',
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(assigned_staff_id) REFERENCES users(id)
        )
    """)

    # Existing database migration.
    migrations = {
        "bookings": {
            "user_id": "INTEGER",
            "created_at": "TEXT"
        },
        "issues": {
            "user_id": "INTEGER",
            "assigned_staff_id": "INTEGER",
            "remarks": "TEXT DEFAULT ''"
        },
        "users": {
            "staff_code": "TEXT",
            "is_online": "INTEGER DEFAULT 0",
            "last_login": "TEXT"
        }
    }

    for table, columns in migrations.items():
        for column, definition in columns.items():
            if not column_exists(db, table, column):
                db.execute(
                    f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                )

    # Generate Staff IDs for existing staff accounts.
    existing_staff = db.execute("""
        SELECT id, staff_code
        FROM users
        WHERE role = 'staff'
        ORDER BY id
    """).fetchall()

    next_staff_number = 1

    for staff_row in existing_staff:
        if not staff_row["staff_code"]:
            db.execute(
                "UPDATE users SET staff_code = ? WHERE id = ?",
                (
                    f"STAFF{next_staff_number:03d}",
                    staff_row["id"]
                )
            )

        next_staff_number += 1

    # Create Admin account if missing.
    admin = db.execute(
        "SELECT id FROM users WHERE email = ?",
        ("admin@campusflow.com",)
    ).fetchone()

    if not admin:
        db.execute("""
            INSERT INTO users
            (name, email, password_hash, role)
            VALUES (?, ?, ?, 'admin')
        """, (
            "Campus Admin",
            "admin@campusflow.com",
            generate_password_hash("Admin@123")
        ))

    # Add sample classrooms only if no rooms exist.
    room_count = db.execute(
        "SELECT COUNT(*) AS total FROM rooms"
    ).fetchone()["total"]

    if room_count == 0:
        db.executemany("""
            INSERT INTO rooms
            (name, building, floor, capacity, facilities)
            VALUES (?, ?, ?, ?, ?)
        """, [
            ("A-101", "Block A", 1, 60, "Projector, AC, Wi-Fi"),
            ("A-102", "Block A", 1, 40, "Projector, Wi-Fi"),
            ("A-201", "Block A", 2, 80, "Projector, AC"),
            ("B-101", "Block B", 1, 50, "Smart Board, Wi-Fi"),
            ("B-202", "Block B", 2, 100, "Projector, AC, Wi-Fi"),
            ("C-301", "Block C", 3, 35, "Projector")
        ])

    db.commit()
    db.close()


# ==================================================
# AUTHENTICATION
# ==================================================

def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            if request.path.startswith("/api/"):
                return jsonify({
                    "error": "Please login first"
                }), 401

            return redirect(url_for("login"))

        return function(*args, **kwargs)

    return wrapper


def role_required(role):
    def decorator(function):
        @wraps(function)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                if request.path.startswith("/api/"):
                    return jsonify({
                        "error": "Please login first"
                    }), 401

                return redirect(url_for("login"))

            if session.get("role") != role:
                if request.path.startswith("/api/"):
                    return jsonify({
                        "error": "Access denied"
                    }), 403

                return redirect(url_for("dashboard"))

            return function(*args, **kwargs)

        return wrapper

    return decorator


def admin_required(function):
    return role_required("admin")(function)


def student_required(function):
    return role_required("student")(function)


def staff_required(function):
    return role_required("staff")(function)


# ==================================================
# HELPERS
# ==================================================

def get_json():
    return request.get_json(silent=True) or {}


def allowed_file(filename):
    return (
        "." in filename and
        filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def valid_time_range(start_time, end_time):
    try:
        start = datetime.strptime(start_time, "%H:%M")
        end = datetime.strptime(end_time, "%H:%M")

        return end > start

    except (ValueError, TypeError):
        return False


def generate_staff_code(db):
    """
    Generate unique Staff IDs:
    STAFF001, STAFF002, STAFF003...
    """

    existing_codes = db.execute("""
        SELECT staff_code
        FROM users
        WHERE role = 'staff'
        AND staff_code IS NOT NULL
    """).fetchall()

    highest_number = 0

    for row in existing_codes:
        code = row["staff_code"] or ""

        if code.startswith("STAFF"):
            try:
                number = int(code[5:])
                highest_number = max(highest_number, number)
            except ValueError:
                continue

    next_number = highest_number + 1

    while True:
        staff_code = f"STAFF{next_number:03d}"

        existing = db.execute(
            "SELECT id FROM users WHERE staff_code = ?",
            (staff_code,)
        ).fetchone()

        if not existing:
            return staff_code

        next_number += 1


# ==================================================
# PAGE ROUTES
# ==================================================

@app.route("/")
def home():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    allowed_roles = ["student", "admin", "staff"]
    selected_role = request.args.get("role", "").strip().lower()

    if request.method == "POST":
        selected_role = request.form.get("role", "").strip().lower()

        if selected_role not in allowed_roles:
            return redirect(url_for("login"))

        login_id = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        db = get_db()

        # Each login page accepts only the matching account role.
        if selected_role == "staff":
            user = db.execute("""
                SELECT *
                FROM users
                WHERE role = 'staff'
                AND lower(email) = lower(?)
            """, (login_id,)).fetchone()
        else:
            user = db.execute("""
                SELECT *
                FROM users
                WHERE role = ?
                AND lower(email) = lower(?)
            """, (selected_role, login_id)).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["email"] = user["email"]
            session["role"] = user["role"]

            if user["role"] == "staff":
                login_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                db.execute("""
                    UPDATE users
                    SET is_online = 1,
                        last_login = ?
                    WHERE id = ?
                """, (login_time, user["id"]))
                db.commit()

            db.close()
            return redirect(url_for("dashboard"))

        db.close()

        role_names = {
            "student": "Student",
            "admin": "Admin",
            "staff": "Maintenance Staff"
        }

        return render_template(
            "login.html",
            selected_role=selected_role,
            error=f"Invalid {role_names[selected_role]} email or password"
        )

    if selected_role not in allowed_roles:
        selected_role = ""

    return render_template(
        "login.html",
        selected_role=selected_role
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        if not name or not email or not password:
            return render_template(
                "register.html",
                error="Please fill in all fields"
            )

        if password != confirm:
            return render_template(
                "register.html",
                error="Passwords do not match"
            )

        if len(password) < 8:
            return render_template(
                "register.html",
                error="Password must contain at least 8 characters"
            )

        db = get_db()

        existing = db.execute(
            "SELECT id FROM users WHERE lower(email) = lower(?)",
            (email,)
        ).fetchone()

        if existing:
            db.close()

            return render_template(
                "register.html",
                error="Email already registered"
            )

        # Public registration is Student-only.
        db.execute("""
            INSERT INTO users
            (name, email, password_hash, role)
            VALUES (?, ?, ?, 'student')
        """, (
            name,
            email,
            generate_password_hash(password)
        ))

        db.commit()
        db.close()

        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/dashboard")
@login_required
def dashboard():

    role = session.get("role")

    if role == "admin":
        return redirect(url_for("admin_dashboard"))

    if role == "staff":
        return redirect(url_for("staff_dashboard"))

    return redirect(url_for("student_dashboard"))


@app.route("/student")
@student_required
def student_dashboard():
    return render_template("student.html")


@app.route("/admin")
@admin_required
def admin_dashboard():
    return render_template("admin.html")


@app.route("/staff")
@staff_required
def staff_dashboard():
    return render_template("staff.html")


@app.route("/logout")
@login_required
def logout():

    if session.get("role") == "staff":

        db = get_db()

        db.execute("""
            UPDATE users
            SET is_online = 0
            WHERE id = ?
        """, (session.get("user_id"),))

        db.commit()
        db.close()

    session.clear()

    return redirect(url_for("login"))


# ==================================================
# API: DASHBOARD DATA
# ==================================================

@app.route("/api/data")
@login_required
def get_data():

    db = get_db()

    rooms = db.execute("""
        SELECT *
        FROM rooms
        ORDER BY building, floor, name
    """).fetchall()

    if session["role"] == "admin":

        bookings = db.execute("""
            SELECT bookings.*,
                   rooms.name AS room_name
            FROM bookings
            LEFT JOIN rooms
                ON bookings.room_id = rooms.id
            ORDER BY bookings.date DESC,
                     bookings.start_time
        """).fetchall()

        issues = db.execute("""
            SELECT issues.*,
                   reporter.name AS reporter,
                   assigned.name AS assigned_staff_name
            FROM issues
            LEFT JOIN users AS reporter
                ON issues.user_id = reporter.id
            LEFT JOIN users AS assigned
                ON issues.assigned_staff_id = assigned.id
            ORDER BY issues.created_at DESC
        """).fetchall()

    elif session["role"] == "student":

        bookings = db.execute("""
            SELECT bookings.*,
                   rooms.name AS room_name
            FROM bookings
            LEFT JOIN rooms
                ON bookings.room_id = rooms.id
            WHERE bookings.user_id = ?
            ORDER BY bookings.date DESC,
                     bookings.start_time
        """, (session["user_id"],)).fetchall()

        issues = db.execute("""
            SELECT *
            FROM issues
            WHERE user_id = ?
            ORDER BY created_at DESC
        """, (session["user_id"],)).fetchall()

    else:

        bookings = []

        issues = db.execute("""
            SELECT issues.*,
                   reporter.name AS reporter,
                   assigned.name AS assigned_staff_name
            FROM issues
            LEFT JOIN users AS reporter
                ON issues.user_id = reporter.id
            LEFT JOIN users AS assigned
                ON issues.assigned_staff_id = assigned.id
            WHERE issues.assigned_staff_id = ?
            ORDER BY issues.created_at DESC
        """, (session["user_id"],)).fetchall()

    staff_members = db.execute("""
        SELECT id,
               staff_code,
               name,
               email,
               is_online,
               last_login,
               created_at
        FROM users
        WHERE role = 'staff'
        ORDER BY id
    """).fetchall()

    db.close()

    return jsonify({
        "user": {
            "id": session["user_id"],
            "name": session["name"],
            "email": session["email"],
            "role": session["role"]
        },
        "rooms": [dict(row) for row in rooms],
        "bookings": [dict(row) for row in bookings],
        "issues": [dict(row) for row in issues],
        "staff_members": [dict(row) for row in staff_members],
        "staff": [row["name"] for row in staff_members]
    })


# ==================================================
# API: ADMIN CREATES STAFF ACCOUNT
# ==================================================

@app.route("/api/staff", methods=["GET", "POST"])
@admin_required
def manage_staff():

    db = get_db()

    if request.method == "GET":

        staff = db.execute("""
            SELECT id,
                   staff_code,
                   name,
                   email,
                   is_online,
                   last_login,
                   created_at
            FROM users
            WHERE role = 'staff'
            ORDER BY id
        """).fetchall()

        db.close()

        return jsonify([dict(row) for row in staff])

    data = get_json()

    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    if not name or not email or not password:
        db.close()

        return jsonify({
            "error": "Name, email and password are required"
        }), 400

    if len(password) < 8:
        db.close()

        return jsonify({
            "error": "Password must contain at least 8 characters"
        }), 400

    existing = db.execute("""
        SELECT id
        FROM users
        WHERE lower(email) = lower(?)
    """, (email,)).fetchone()

    if existing:
        db.close()

        return jsonify({
            "error": "This email is already registered"
        }), 409

    # Generate STAFF001, STAFF002, STAFF003...
    staff_code = generate_staff_code(db)

    cursor = db.execute("""
        INSERT INTO users
        (
            name,
            email,
            password_hash,
            role,
            staff_code,
            is_online
        )
        VALUES (?, ?, ?, 'staff', ?, 0)
    """, (
        name,
        email,
        generate_password_hash(password),
        staff_code
    ))

    db.commit()

    staff_db_id = cursor.lastrowid

    db.close()

    # Plain temporary password is returned only once.
    return jsonify({
        "message": "Maintenance staff account created successfully",
        "staff_id": staff_db_id,
        "staff_code": staff_code,
        "name": name,
        "email": email,
        "temporary_password": password
    }), 201


# ==================================================
# API: ADMIN DELETES STAFF ACCOUNT
# ==================================================

@app.route("/api/staff/<int:staff_id>", methods=["DELETE"])
@admin_required
def delete_staff(staff_id):

    db = get_db()

    staff = db.execute("""
        SELECT id
        FROM users
        WHERE id = ? AND role = 'staff'
    """, (staff_id,)).fetchone()

    if not staff:
        db.close()

        return jsonify({
            "error": "Staff account not found"
        }), 404

    assigned = db.execute("""
        SELECT id
        FROM issues
        WHERE assigned_staff_id = ?
        LIMIT 1
    """, (staff_id,)).fetchone()

    if assigned:
        db.close()

        return jsonify({
            "error": "This staff member has assigned issues. Reassign them before deleting."
        }), 400

    db.execute("""
        DELETE FROM users
        WHERE id = ? AND role = 'staff'
    """, (staff_id,))

    db.commit()
    db.close()

    return jsonify({
        "message": "Staff account deleted successfully"
    })


# ==================================================
# API: CLASSROOM MANAGEMENT
# ==================================================

@app.route("/api/rooms", methods=["POST"])
@admin_required
def add_room():

    data = get_json()

    name = str(data.get("name", "")).strip()
    building = str(data.get("building", "")).strip()
    facilities = str(data.get("facilities", "")).strip()

    try:
        floor = int(data.get("floor"))
        capacity = int(data.get("capacity"))

    except (ValueError, TypeError):
        return jsonify({
            "error": "Floor and capacity must be numbers"
        }), 400

    if not name or not building or floor < 0 or capacity < 1:
        return jsonify({
            "error": "Enter valid classroom details"
        }), 400

    db = get_db()

    cursor = db.execute("""
        INSERT INTO rooms
        (name, building, floor, capacity, facilities)
        VALUES (?, ?, ?, ?, ?)
    """, (
        name,
        building,
        floor,
        capacity,
        facilities
    ))

    db.commit()

    room_id = cursor.lastrowid

    db.close()

    return jsonify({
        "message": "Classroom added successfully",
        "id": room_id
    }), 201


@app.route("/api/rooms/<int:room_id>", methods=["PUT"])
@admin_required
def update_room(room_id):

    data = get_json()

    name = str(data.get("name", "")).strip()
    building = str(data.get("building", "")).strip()
    facilities = str(data.get("facilities", "")).strip()

    try:
        floor = int(data.get("floor"))
        capacity = int(data.get("capacity"))

    except (ValueError, TypeError):
        return jsonify({
            "error": "Floor and capacity must be numbers"
        }), 400

    if not name or not building or floor < 0 or capacity < 1:
        return jsonify({
            "error": "Enter valid classroom details"
        }), 400

    db = get_db()

    result = db.execute("""
        UPDATE rooms
        SET name = ?,
            building = ?,
            floor = ?,
            capacity = ?,
            facilities = ?
        WHERE id = ?
    """, (
        name,
        building,
        floor,
        capacity,
        facilities,
        room_id
    ))

    db.commit()
    db.close()

    if result.rowcount == 0:
        return jsonify({
            "error": "Classroom not found"
        }), 404

    return jsonify({
        "message": "Classroom updated successfully"
    })


@app.route("/api/rooms/<int:room_id>", methods=["DELETE"])
@admin_required
def delete_room(room_id):

    db = get_db()

    existing = db.execute("""
        SELECT id
        FROM bookings
        WHERE room_id = ?
        LIMIT 1
    """, (room_id,)).fetchone()

    if existing:
        db.close()

        return jsonify({
            "error": "This classroom has booking records and cannot be deleted"
        }), 400

    result = db.execute(
        "DELETE FROM rooms WHERE id = ?",
        (room_id,)
    )

    db.commit()
    db.close()

    if result.rowcount == 0:
        return jsonify({
            "error": "Classroom not found"
        }), 404

    return jsonify({
        "message": "Classroom deleted successfully"
    })


# ==================================================
# API: STUDENT BOOKING
# ==================================================

@app.route("/api/bookings", methods=["POST"])
@student_required
def create_booking():

    data = get_json()

    try:
        room_id = int(data.get("room_id"))

    except (ValueError, TypeError):
        return jsonify({
            "error": "Select a valid classroom"
        }), 400

    purpose = str(data.get("purpose", "")).strip()
    booking_date = str(data.get("date", "")).strip()
    start_time = str(data.get("start_time", "")).strip()
    end_time = str(data.get("end_time", "")).strip()

    if not purpose or not booking_date:
        return jsonify({
            "error": "Purpose and date are required"
        }), 400

    # Validate booking date format.
    try:
        selected_date = datetime.strptime(
            booking_date, "%Y-%m-%d"
        ).date()

    except ValueError:
        return jsonify({
            "error": "Invalid booking date"
        }), 400

    # Prevent past-date bookings.
    today = datetime.now().date()

    if selected_date < today:
        return jsonify({
            "error": "Past date booking is not allowed. Please select today or a future date."
        }), 400

    # Validate time range.
    if not valid_time_range(start_time, end_time):
        return jsonify({
            "error": "Enter a valid time range"
        }), 400

    db = get_db()

    room = db.execute(
        "SELECT id FROM rooms WHERE id = ?",
        (room_id,)
    ).fetchone()

    if not room:
        db.close()

        return jsonify({
            "error": "Classroom not found"
        }), 404

    # Check classroom booking conflicts.
    conflict = db.execute("""
        SELECT id
        FROM bookings
        WHERE room_id = ?
        AND date = ?
        AND status IN ('Pending', 'Approved')
        AND start_time < ?
        AND end_time > ?
        LIMIT 1
    """, (
        room_id,
        booking_date,
        end_time,
        start_time
    )).fetchone()

    if conflict:
        db.close()

        return jsonify({
            "error": "This classroom is already requested or booked during that time"
        }), 409

    # Save booking only after all validations pass.
    cursor = db.execute("""
        INSERT INTO bookings
        (
            room_id,
            organizer,
            purpose,
            date,
            start_time,
            end_time,
            status,
            user_id
        )
        VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?)
    """, (
        room_id,
        session["name"],
        purpose,
        booking_date,
        start_time,
        end_time,
        session["user_id"]
    ))

    db.commit()

    booking_id = cursor.lastrowid

    db.close()

    return jsonify({
        "message": "Booking request submitted. Waiting for Admin approval.",
        "booking_id": booking_id,
        "status": "Pending"
    }), 201


# ==================================================
# API: ADMIN APPROVES OR REJECTS BOOKINGS
# ==================================================

@app.route("/api/bookings/<int:booking_id>/decision", methods=["PATCH"])
@admin_required
def decide_booking(booking_id):

    data = get_json()

    decision = str(
        data.get("status", "")
    ).strip().title()

    if decision not in ["Approved", "Rejected"]:
        return jsonify({
            "error": "Decision must be Approved or Rejected"
        }), 400

    db = get_db()

    booking = db.execute(
        "SELECT * FROM bookings WHERE id = ?",
        (booking_id,)
    ).fetchone()

    if not booking:
        db.close()

        return jsonify({
            "error": "Booking not found"
        }), 404

    if booking["status"] != "Pending":
        db.close()

        return jsonify({
            "error": "Booking is no longer pending"
        }), 400

    if decision == "Approved":

        conflict = db.execute("""
            SELECT id
            FROM bookings
            WHERE room_id = ?
            AND date = ?
            AND status = 'Approved'
            AND id != ?
            AND start_time < ?
            AND end_time > ?
            LIMIT 1
        """, (
            booking["room_id"],
            booking["date"],
            booking_id,
            booking["end_time"],
            booking["start_time"]
        )).fetchone()

        if conflict:
            db.close()

            return jsonify({
                "error": "Another approved booking already occupies this time"
            }), 409

    db.execute("""
        UPDATE bookings
        SET status = ?
        WHERE id = ?
    """, (decision, booking_id))

    db.commit()
    db.close()

    return jsonify({
        "message": f"Booking {decision.lower()} successfully",
        "status": decision
    })


@app.route("/api/bookings/<int:booking_id>", methods=["PATCH"])
@login_required
def cancel_booking(booking_id):

    db = get_db()

    booking = db.execute(
        "SELECT * FROM bookings WHERE id = ?",
        (booking_id,)
    ).fetchone()

    if not booking:
        db.close()

        return jsonify({
            "error": "Booking not found"
        }), 404

    if session["role"] == "student":

        if booking["user_id"] != session["user_id"]:
            db.close()

            return jsonify({
                "error": "Access denied"
            }), 403

    elif session["role"] != "admin":
        db.close()

        return jsonify({
            "error": "Access denied"
        }), 403

    if booking["status"] not in ["Pending", "Approved"]:
        db.close()

        return jsonify({
            "error": "Booking cannot be cancelled"
        }), 400

    db.execute("""
        UPDATE bookings
        SET status = 'Cancelled'
        WHERE id = ?
    """, (booking_id,))

    db.commit()
    db.close()

    return jsonify({
        "message": "Booking cancelled successfully"
    })


# ==================================================
# API: STUDENT REPORTS MAINTENANCE ISSUE
# ==================================================

@app.route("/api/issues", methods=["POST"])
@student_required
def create_issue():

    title = request.form.get("title", "").strip()
    room = request.form.get("room", "").strip()
    category = request.form.get("category", "").strip()
    priority = request.form.get("priority", "Medium").strip()
    description = request.form.get("description", "").strip()

    if not title or not room or not category or not description:
        return jsonify({
            "error": "Please fill in all required fields"
        }), 400

    if priority not in ["Low", "Medium", "High", "Urgent"]:
        return jsonify({
            "error": "Invalid priority"
        }), 400

    image_name = None

    image_file = request.files.get("image")

    if image_file and image_file.filename:

        if not allowed_file(image_file.filename):
            return jsonify({
                "error": "Invalid image format"
            }), 400

        safe_name = secure_filename(image_file.filename)

        unique_name = (
            datetime.now().strftime("%Y%m%d%H%M%S%f")
            + "_"
            + safe_name
        )

        image_file.save(
            os.path.join(UPLOAD_FOLDER, unique_name)
        )

        image_name = unique_name

    db = get_db()

    # Explicit created_at supports older database schema.
    created_at = datetime.now().strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    cursor = db.execute("""
        INSERT INTO issues
        (
            title,
            room,
            category,
            priority,
            description,
            image,
            status,
            created_at,
            user_id,
            remarks
        )
        VALUES (?, ?, ?, ?, ?, ?, 'Reported', ?, ?, '')
    """, (
        title,
        room,
        category,
        priority,
        description,
        image_name,
        created_at,
        session["user_id"]
    ))

    db.commit()

    issue_id = cursor.lastrowid

    db.close()

    return jsonify({
        "message": "Maintenance issue reported successfully",
        "issue_id": issue_id
    }), 201


# ==================================================
# API: ADMIN ASSIGNS MAINTENANCE ISSUE TO STAFF
# ==================================================

@app.route("/api/issues/<int:issue_id>", methods=["PATCH"])
@admin_required
def update_issue(issue_id):

    data = get_json()

    staff_id = data.get("staff_id")
    staff_name = str(data.get("staff", "")).strip()
    status = str(data.get("status", "")).strip()

    allowed_statuses = [
        "Reported",
        "Assigned",
        "In Progress",
        "Resolved"
    ]

    if status and status not in allowed_statuses:
        return jsonify({
            "error": "Invalid maintenance status"
        }), 400

    db = get_db()

    issue = db.execute(
        "SELECT * FROM issues WHERE id = ?",
        (issue_id,)
    ).fetchone()

    if not issue:
        db.close()

        return jsonify({
            "error": "Issue not found"
        }), 404

    assigned_id = issue["assigned_staff_id"]
    assigned_name = issue["staff"]

    if staff_id not in (None, ""):

        try:
            staff_id = int(staff_id)

        except (ValueError, TypeError):
            db.close()

            return jsonify({
                "error": "Invalid staff selection"
            }), 400

        staff_user = db.execute("""
            SELECT id, name
            FROM users
            WHERE id = ? AND role = 'staff'
        """, (staff_id,)).fetchone()

        if not staff_user:
            db.close()

            return jsonify({
                "error": "Selected staff account not found"
            }), 404

        assigned_id = staff_user["id"]
        assigned_name = staff_user["name"]

    elif staff_name:
        assigned_name = staff_name
        assigned_id = None

    new_status = status if status else issue["status"]

    if assigned_id and new_status == "Reported":
        new_status = "Assigned"

    db.execute("""
        UPDATE issues
        SET staff = ?,
            assigned_staff_id = ?,
            status = ?
        WHERE id = ?
    """, (
        assigned_name,
        assigned_id,
        new_status,
        issue_id
    ))

    db.commit()
    db.close()

    return jsonify({
        "message": "Maintenance issue updated successfully",
        "status": new_status,
        "staff": assigned_name
    })


# ==================================================
# API: STAFF VIEWS ONLY THEIR ASSIGNED ISSUES
# ==================================================

@app.route("/api/staff/issues")
@staff_required
def staff_issues():

    db = get_db()

    issues = db.execute("""
        SELECT issues.*,
               reporter.name AS reporter
        FROM issues
        LEFT JOIN users AS reporter
            ON issues.user_id = reporter.id
        WHERE issues.assigned_staff_id = ?
        ORDER BY
            CASE issues.status
                WHEN 'Assigned' THEN 1
                WHEN 'In Progress' THEN 2
                WHEN 'Reported' THEN 3
                WHEN 'Resolved' THEN 4
                ELSE 5
            END,
            issues.created_at DESC
    """, (session["user_id"],)).fetchall()

    db.close()

    return jsonify([dict(row) for row in issues])


# ==================================================
# API: STAFF UPDATES THEIR ASSIGNED ISSUE
# ==================================================

@app.route("/api/staff/issues/<int:issue_id>", methods=["PATCH"])
@staff_required
def staff_update_issue(issue_id):

    data = get_json()

    status = str(data.get("status", "")).strip()
    remarks = str(data.get("remarks", "")).strip()

    allowed_statuses = [
        "In Progress",
        "Resolved"
    ]

    if status not in allowed_statuses:
        return jsonify({
            "error": "Staff can update status to In Progress or Resolved"
        }), 400

    db = get_db()

    issue = db.execute("""
        SELECT id
        FROM issues
        WHERE id = ?
        AND assigned_staff_id = ?
    """, (
        issue_id,
        session["user_id"]
    )).fetchone()

    if not issue:
        db.close()

        return jsonify({
            "error": "This issue is not assigned to your account"
        }), 403

    db.execute("""
        UPDATE issues
        SET status = ?,
            remarks = ?
        WHERE id = ?
        AND assigned_staff_id = ?
    """, (
        status,
        remarks,
        issue_id,
        session["user_id"]
    ))

    db.commit()
    db.close()

    return jsonify({
        "message": "Work status updated successfully",
        "status": status
    })


# ==================================================
# SERVE UPLOADED IMAGES
# ==================================================

@app.route("/uploads/<path:filename>")
@login_required
def uploaded_file(filename):
    return send_from_directory(
        UPLOAD_FOLDER,
        filename
    )


# ==================================================
# ERROR HANDLERS
# ==================================================

@app.errorhandler(413)
def file_too_large(error):

    if request.path.startswith("/api/"):
        return jsonify({
            "error": "Image size must not exceed 5 MB"
        }), 413

    return "File too large. Maximum allowed size is 5 MB.", 413


# ==================================================
# START APPLICATION
# ==================================================

if __name__ == "__main__":

    init_db()

    print("--------------------------------------")
    print("       CAMPUSFLOW STARTED")
    print("--------------------------------------")
    print("Open: http://127.0.0.1:5000")
    print("Admin Email: admin@campusflow.com")
    print("Admin Password: Admin@123")
    print("--------------------------------------")

    app.run(debug=True)