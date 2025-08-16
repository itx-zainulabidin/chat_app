from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta
from flask_login import UserMixin

# database
db = SQLAlchemy()

class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_verified = db.Column(db.Boolean, default=False)

    # Relationships with simple and group messages
    messages_sent = db.relationship('Messages', foreign_keys='Messages.sender_id', backref='sender_user', lazy=True)
    messages_received = db.relationship('Messages', foreign_keys='Messages.receiver_id', backref='receiver_user', lazy=True)
    group_messages_sent = db.relationship('GroupMessage', foreign_keys='GroupMessage.sender_id', backref='sender_user', lazy=True)


class Messages(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    message = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)

    def __init__(self, sender_id, receiver_id, message, days=10):
        self.sender_id = sender_id
        self.receiver_id = receiver_id
        self.message = message
        self.expires_at = datetime.utcnow() + timedelta(days=days)


class Room(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.String(255))
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Relationship between chat - room and group messages
    group_messages = db.relationship('GroupMessage', backref='room', lazy=True)


class GroupMessage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey('room.id'), nullable=False)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    message = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)

    def __init__(self, room_id, sender_id, message, days=10):
        self.room_id = room_id
        self.sender_id = sender_id
        self.message = message
        self.expires_at = datetime.utcnow() + timedelta(days=days)
