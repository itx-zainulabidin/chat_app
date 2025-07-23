from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_mail import Mail, Message
import random
from dotenv import load_dotenv
import os
load_dotenv()

app = Flask(__name__)

app.secret_key = os.getenv("SECRET_KEY")


# Configure Mailtrap SMTP
app.config['MAIL_SERVER'] = os.getenv("MAIL_SERVER")
app.config['MAIL_PORT'] = os.getenv("MAIL_PORT")
app.config['MAIL_USERNAME'] = os.getenv("MAIL_USERNAME")
app.config['MAIL_PASSWORD'] = os.getenv("MAIL_PASSWORD")
app.config['MAIL_USE_TLS'] = os.getenv("MAIL_USE_TLS") == 'True'
app.config['MAIL_USE_SSL'] = os.getenv("MAIL_USE_SSL") == 'True'
app.config['MAIL_DEFAULT_SENDER'] = os.getenv("MAIL_DEFAULT_SENDER")

mail = Mail(app)

# Route to input email
@app.route('/', methods=['GET', 'POST'])
def send_otp():
    if request.method == 'POST':
        email = request.form['email']
        otp = str(random.randint(100000, 999999))
        session['otp'] = otp
        session['email'] = email

        # Send OTP email
        msg = Message("Your OTP Code", recipients=[email])
        msg.body = f"Your OTP is: {otp}"
        mail.send(msg)

        flash("OTP sent to your email!", "info")
        return redirect(url_for('verify_otp'))
    return render_template('verify.html')

# Route to verify OTP
@app.route('/verify', methods=['GET', 'POST'])
def verify_otp():
    if request.method == 'POST':
        user_otp = request.form['otp']
        if user_otp == session.get('otp'):
            flash("Email Verified Successfully!", "success")
            # return render_template("joinChat.html")
        else:
            flash("Invalid OTP. Try again.", "danger")
    return render_template('verify.html')

if __name__ == '__main__':
    app.run(debug=True)
