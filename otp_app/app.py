from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
from flask_mail import Mail, Message
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from flask_socketio import SocketIO, emit, join_room, disconnect
from apscheduler.schedulers.background import BackgroundScheduler
from datetime import datetime, timedelta
import random, os               


from models import db, User, Messages, Room, GroupMessage
from config import Config

# --- JWT ---
from flask_jwt_extended import (
    JWTManager,
    create_access_token,
    create_refresh_token,
    jwt_required,
    get_jwt_identity,
)
from flask_jwt_extended.utils import decode_token

app = Flask(__name__)
app.config.from_object(Config)


# Initialize extensions
jwt = JWTManager(app)
mail = Mail(app)
socketio = SocketIO(app, cors_allowed_origins="*")

# SQLAlchemy (from models)
db.init_app(app)

# Login Manager
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


def get_room_name(id1, id2):
    return f"room_{min(id1, id2)}_{max(id1, id2)}"

# --------------------------------- WEB ROUTES (Flask-Login) --------------------------------- #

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
            # Optional: auto-login after verify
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

                access_token = create_access_token(identity=user.id)
                refresh_token = create_refresh_token(identity=user.id)

                # If API request 
                if request.is_json or request.headers.get("Accept") == "application/json":
                    return jsonify({
                        "message": "Login successful",
                        "access_token": access_token,
                        "refresh_token": refresh_token
                    }), 200

                # Otherwise, normal web login
                flash("Login successful!", "success")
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

# --------------------------------- JWT API ROUTES (parallel) --------------------------------- #

@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.get_json(silent=True) or {}
    email = data.get("email")
    password = data.get("password")

    if not email or not password:
        return jsonify({"msg": "email and password are required"}), 400

    user = User.query.filter_by(email=email).first()
    if not user or not check_password_hash(user.password_hash, password):
        return jsonify({"msg": "Invalid credentials"}), 401

    if not user.is_verified:
        return jsonify({"msg": "Email not verified"}), 403

    access_token = create_access_token(identity=user.id)
    refresh_token = create_refresh_token(identity=user.id)

    return jsonify({
        "access_token": access_token,
        "refresh_token": refresh_token,
        "user": {"id": user.id, "name": user.name, "email": user.email}
    })

@app.route('/api/refresh', methods=['POST'])
@jwt_required(refresh=True)
def api_refresh():
    user_id = get_jwt_identity()
    new_access = create_access_token(identity=user_id)
    return jsonify({"access_token": new_access})

@app.route('/api/me', methods=['GET'])
@jwt_required()
def api_me():
    user_id = get_jwt_identity()
    user = User.query.get_or_404(user_id)
    return jsonify({"id": user.id, "name": user.name, "email": user.email, "verified": user.is_verified})

# ---- Private chat (JWT-protected JSON APIs) ---- #

@app.route('/api/chats/<int:other_user_id>/messages', methods=['GET'])
@jwt_required()
def api_get_private_messages(other_user_id):
    me = get_jwt_identity()
    # purge expired
    Messages.query.filter(Messages.expires_at < datetime.utcnow()).delete()
    db.session.commit()

    msgs = Messages.query.filter(
        ((Messages.sender_id == me) & (Messages.receiver_id == other_user_id)) |
        ((Messages.sender_id == other_user_id) & (Messages.receiver_id == me)),
        (Messages.expires_at > datetime.utcnow())
    ).order_by(Messages.timestamp.asc()).all()

    return jsonify([
        {
            "id": m.id,
            "sender_id": m.sender_id,
            "receiver_id": m.receiver_id,
            "message": m.message,
            "timestamp": m.timestamp.isoformat(),
            "expires_at": m.expires_at.isoformat() if m.expires_at else None,
        } for m in msgs
    ])

@app.route('/api/chats/<int:other_user_id>/messages', methods=['POST'])
@jwt_required()
def api_send_private_message(other_user_id):
    me = get_jwt_identity()
    data = request.get_json(silent=True) or {}
    text = data.get("message", "").strip()
    days = int(data.get("days", 10))

    if not text:
        return jsonify({"msg": "message is required"}), 400

    # persist
    new_message = Messages(me, other_user_id, text, days=days)
    db.session.add(new_message)
    db.session.commit()

    # emit via Socket.IO into the deterministic room
    room_name = get_room_name(me, other_user_id)
    payload = {"message": text, "room": room_name, "sender_id": me, "receiver_id": other_user_id}
    socketio.emit("receive_message", payload, room=room_name)

    return jsonify({"msg": "sent", "id": new_message.id}), 201

# ---- Group chat (JWT-protected JSON APIs) ---- #

@app.route('/api/rooms', methods=['GET'])
@jwt_required()
def api_rooms():
    rooms = Room.query.all()
    return jsonify([{ "id": r.id, "name": r.name, "description": r.description } for r in rooms])

@app.route('/api/rooms', methods=['POST'])
@jwt_required()
def api_create_room():
    me = get_jwt_identity()
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    description = data.get("description")
    if not name:
        return jsonify({"msg": "name is required"}), 400
    if Room.query.filter_by(name=name).first():
        return jsonify({"msg": "Room name already exists"}), 400
    r = Room(name=name, description=description, created_by=me)
    db.session.add(r)
    db.session.commit()
    return jsonify({"id": r.id, "name": r.name, "description": r.description}), 201

@app.route('/api/rooms/<int:room_id>/messages', methods=['GET'])
@jwt_required()
def api_group_messages(room_id):
    # purge expired
    GroupMessage.query.filter(GroupMessage.expires_at < datetime.utcnow()).delete()
    db.session.commit()
    msgs = GroupMessage.query.filter_by(room_id=room_id).order_by(GroupMessage.timestamp.asc()).all()
    return jsonify([
        {
            "id": m.id,
            "room_id": m.room_id,
            "sender_id": m.sender_id,
            "message": m.message,
            "timestamp": m.timestamp.isoformat(),
            "expires_at": m.expires_at.isoformat() if m.expires_at else None,
        } for m in msgs
    ])

@app.route('/api/rooms/<int:room_id>/messages', methods=['POST'])
@jwt_required()
def api_send_group_message(room_id):
    me = get_jwt_identity()
    data = request.get_json(silent=True) or {}
    text = (data.get("message") or "").strip()
    days = int(data.get("days", 10))
    if not text:
        return jsonify({"msg": "message is required"}), 400

    gm = GroupMessage(room_id=room_id, sender_id=me, message=text, days=days)
    db.session.add(gm)
    db.session.commit()

    room_name = f"group_{room_id}"
    payload = {"msg": text, "room": room_name, "room_id": room_id, "sender_id": me}
    socketio.emit("receive_message", payload, room=room_name)

    return jsonify({"msg": "sent", "id": gm.id}), 201

# --------------------------------- SOCKET.IO --------------------------------- #

# Track which user is connected on which Socket.IO session
_sid_to_user = {}


def _socket_current_user_id():
    """Return the user id for this socket connection.
    Priority: Flask-Login user -> JWT from connect(auth) -> None
    """
    if current_user.is_authenticated:
        return current_user.id
    from flask import request as flask_request
    return _sid_to_user.get(flask_request.sid)


@socketio.on("connect")
def socket_connect(auth):
    """Allow connection if either:
    - Browser session authenticated via Flask-Login
    - Or client passes JWT in auth { token }
    """
    from flask import request as flask_request
    if current_user.is_authenticated:
        _sid_to_user[flask_request.sid] = current_user.id
        return

    token = (auth or {}).get("token") if isinstance(auth, dict) else None
    if not token:
        # No session, no token -> reject
        return False
    try:
        decoded = decode_token(token)
        uid = decoded.get("sub")
        if uid is None:
            return False
        _sid_to_user[flask_request.sid] = int(uid)
    except Exception as e:
        print("JWT decode error on socket connect:", e)
        return False

@socketio.on("disconnect")
def socket_disconnect():
    from flask import request as flask_request
    _sid_to_user.pop(flask_request.sid, None)


@socketio.on("join_room")
def handle_join_room(data):
    room = data.get("room")
    if not room:
        return
    join_room(room)
    # Optional: announce join
    # emit("receive_message", {"system": True, "msg": f"{_socket_current_user_id()} joined {room}"}, room=room)


@socketio.on("private_message")
def handle_private_message(data):
    from flask import request as flask_request
    message_text = (data.get("message") or "").strip()
    room = data.get("room")
    if not message_text or not room:
        return

    # Determine sender and receiver based on room convention
    ids = room.replace("room_", "").split("_")
    if len(ids) != 2:
        return
    a, b = int(ids[0]), int(ids[1])

    sender_id = _socket_current_user_id()
    if not sender_id:
        # unauthorized socket, drop
        disconnect()
        return

    receiver_id = a if b == sender_id else b

    # Save message in DB
    new_message = Messages(sender_id, receiver_id, message_text, days=10)
    db.session.add(new_message)
    db.session.commit()

    emit("receive_message", {"message": message_text, "room": room, "sender_id": sender_id, "receiver_id": receiver_id}, room=room)


@socketio.on("join_group")
def join_group(data):
    room = data.get("room")
    if not room:
        return
    join_room(room)
    emit("receive_message", room=room)


@socketio.on("group_message")
def handle_group_message(data):
    message_text = (data.get("msg") or "").strip()
    room_id = data.get("room_id")
    room = data.get("room")
    if not message_text or not room_id or not room:
        return

    sender_id = _socket_current_user_id()
    if not sender_id:
        disconnect()
        return

    # Save to database
    new_message = GroupMessage(
        room_id=room_id,
        sender_id=sender_id,
        message=message_text,
        days=10
    )
    db.session.add(new_message)
    db.session.commit()

    emit("receive_message", {"msg": message_text, "room": room, "room_id": room_id, "sender_id": sender_id}, room=room)

# --------------------------------- HOUSEKEEPING --------------------------------- #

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

# --------------------------------- RUN --------------------------------- #

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    # 0.0.0.0 for Docker/VM access; adjust as needed
    socketio.run(app, host='0.0.0.0', port=5000, debug=True)
