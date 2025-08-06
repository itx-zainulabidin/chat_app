from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_mail import Mail, Message
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from flask_socketio import SocketIO, emit, join_room
from apscheduler.schedulers.background import BackgroundScheduler
from datetime import datetime, timedelta
import random
from models import db, User, Messages,Room,GroupMessage
from config import Config

app = Flask(__name__)
app.config.from_object(Config)

# Initialize extensions
db.init_app(app)
mail = Mail(app)
socketio = SocketIO(app)

# Login Manager
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Helper function for room naming
def get_room_name(id1, id2):
    return f"room_{min(id1, id2)}_{max(id1, id2)}"

# ---------------- ROUTES ---------------- #

@app.route('/')
def home():
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        password = request.form['password']

        existing_user = User.query.filter_by(email=email).first()
        if existing_user:
            flash("Email already registered.", "danger")
            return redirect(url_for('register'))

        otp = str(random.randint(100000, 999999))
        session['otp'] = otp
        session['name'] = name
        session['email'] = email
        session['password'] = generate_password_hash(password)

        msg = Message("Your OTP Code", recipients=[email])
        msg.body = f"Your OTP is: {otp}"
        mail.send(msg)

        flash("OTP sent to your email!", "info")
        return redirect(url_for('verify'))

    return render_template('register.html')
@app.route('/dashboard')
@login_required
def dashboard():
    return render_template('dashboard.html', name=current_user.name)

@app.route('/verify', methods=['GET', 'POST'])
def verify():
    if request.method == 'POST':
        user_otp = request.form['otp']
        if user_otp == session.get('otp'):
            new_user = User(
                name=session.get('name'),
                email=session.get('email'),
                password_hash=session.get('password'),
                is_verified=True
            )
            db.session.add(new_user)
            db.session.commit()
            flash("Registration complete. Please log in.", "success")
            return redirect(url_for('login'))
        else:
            flash("Incorrect OTP.", "danger")
    return render_template('verify.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']

        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password_hash, password):
            if user.is_verified:
                login_user(user)
                return redirect(url_for('dashboard'))
            else:
                flash("Email not verified.", "danger")
        else:
            flash("Invalid credentials.", "danger")
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash("Logged out successfully.", "info")
    return redirect(url_for('login'))

@app.route('/chat-list')
@login_required
def chat_list():
    users = User.query.filter(User.id != current_user.id).all()
    return render_template('chat_list.html', users=users)

@app.route('/chat/<int:user_id>')
@login_required
def private_chat(user_id):
    other_user = User.query.get_or_404(user_id)
    if other_user.id == current_user.id:
        flash("You cannot chat with yourself.", "danger")
        return redirect(url_for('chat_list'))

    room_name = get_room_name(current_user.id, other_user.id)

    # Delete expired messages
    Messages.query.filter(Messages.expires_at < datetime.utcnow()).delete()
    db.session.commit()

    # Fetch active messages
    messages = Messages.query.filter(
        ((Messages.sender_id == current_user.id) & (Messages.receiver_id == other_user.id)) |
        ((Messages.sender_id == other_user.id) & (Messages.receiver_id == current_user.id)),
        (Messages.expires_at > datetime.utcnow())
    ).order_by(Messages.timestamp.asc()).all()

    return render_template('private_chat.html', other_user=other_user, room=room_name, messages=messages)

# ---------------- SOCKET EVENTS ---------------- #

@socketio.on("join_room")
def handle_join_room(data):
    room = data["room"]
    join_room(room)
    print(f"{data['username']} joined room {room}")



@socketio.on("private_message")
def handle_private_message(data):
    message_text = data.get("message")
    room = data.get("room")
    ids = room.replace("room_", "").split("_")
    sender_id = current_user.id
    receiver_id = int(ids[0]) if int(ids[1]) == current_user.id else int(ids[1])
    # Save message in DB
    new_message = Messages(sender_id, receiver_id, message_text, days=10)
    db.session.add(new_message)
    db.session.commit()
    emit("receive_message", data, room=data["room"])





# -------------------- Chat Rooms ----------------------#
@app.route('/rooms')
@login_required
def room_list():
    rooms = Room.query.all()
    return render_template('room_list.html', rooms=rooms)

@app.route('/rooms/create', methods=['GET', 'POST'])
@login_required
def create_room():
    if request.method == 'POST':
        name = request.form['name']
        description = request.form['description']

        if Room.query.filter_by(name=name).first():
            flash("Room name already exists.", "danger")
            return redirect(url_for('create_room'))

        new_room = Room(name=name, description=description, created_by=current_user.id)
        db.session.add(new_room)
        db.session.commit()
        flash("Room created successfully.", "success")
        return redirect(url_for('room_list'))

    return render_template('create_room.html')

@app.route('/rooms/<int:room_id>')
@login_required
def group_chat(room_id):
    room = Room.query.get_or_404(room_id)

    # Delete expired group messages
    GroupMessage.query.filter(GroupMessage.expires_at < datetime.utcnow()).delete()
    db.session.commit()

    messages = GroupMessage.query.filter_by(room_id=room.id).order_by(GroupMessage.timestamp.asc()).all()
    return render_template('group_chat.html', room=room, messages=messages)


# ---------------- SOCKET EVENTS for Groups ---------------- #
@socketio.on("join_group")
def join_group(data):
    room = data["room"]
    join_room(room)
    # emit("receive_message", {"username": "System", "msg": f"{data['username']} joined the group"}, room=room)
    emit("receive_message", room=room)

@socketio.on("group_message")
def handle_group_message(data):
    message_text = data.get("msg")
    room_id = data.get("room_id")

    # Save to DB
    new_message = GroupMessage(
        room_id=room_id,
        sender_id=current_user.id,
        message=message_text,
        days=10
    )
    db.session.add(new_message)
    db.session.commit()

    emit("receive_message", data, room=data["room"])



# ---------------- AUTO DELETE EXPIRED MESSAGES ---------------- #

# def delete_expired_messages():
#     with app.app_context():
#         deleted_count = db.session.query(Messages).filter(Messages.expires_at < datetime.utcnow()).delete()
#         db.session.commit()
#         if deleted_count > 0:
#             print(f"Deleted {deleted_count} expired messages")


def delete_expired_messages():
    with app.app_context():
        deleted_private = db.session.query(Messages).filter(Messages.expires_at < datetime.utcnow()).delete()
        deleted_group = db.session.query(GroupMessage).filter(GroupMessage.expires_at < datetime.utcnow()).delete()
        db.session.commit()
        if deleted_private or deleted_group:
            print(f"Deleted {deleted_private} private and {deleted_group} group expired messages")


scheduler = BackgroundScheduler()
scheduler.add_job(delete_expired_messages, 'interval', hours=2)
scheduler.start()

# ---------------- RUN APP ---------------- #

# if __name__ == '__main__':
#     with app.app_context():
#         db.create_all()
#     socketio.run(app, debug=True)


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    socketio.run(app, host='0.0.0.0', port=5000, debug=True)