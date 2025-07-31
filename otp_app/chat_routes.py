from flask import Blueprint, render_template
from flask_login import login_required, current_user
from models import User

chat_bp = Blueprint('chat', __name__)

def get_room_name(id1, id2):
    return f"room_{min(id1, id2)}_{max(id1, id2)}"


@chat_bp.route('/chat')
@login_required
def chat_home():
    users = User.query.filter(User.id != current_user.id).all()
    return render_template('chat/user_list.html', users=users)



@chat_bp.route('/chat/<username>')
@login_required
def private_chat(username):
    target_user = User.query.filter_by(username=username).first_or_404()
    room = get_room_name(current_user.username, target_user.username)
    return render_template('chat/private_chat.html', room=room, target=target_user.username)