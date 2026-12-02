from flask import Flask, render_template, request, redirect, url_for
import mysql.connector
from dotenv import load_dotenv
import os

# load environment variables
load_dotenv()

app = Flask(__name__)

app.secret_key = os.getenv("SECRET_KEY")

# MySQL database connection

def get_db_connection():
    connection = mysql.connector.connect (
        host=os.getenv("DB_HOST"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME")
    )

    return connection

# Test databse connection
try:
    connection=get_db_connection()
    print("MySQL database connected successfully")
    connection.close()

except mysql.connector.Error as e:
    print("Database connection failed:", e)

ACCOUNT_TYPES = {
    'business-owner': 'Business Owner',
    'accountant': 'Accountant',
    'individual-taxpayer': 'Individual Taxpayer',
    'service-provider': 'Service Provider',
}

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/register')
def register():
    return render_template('register.html')

@app.route('/signup', methods=['GET', 'POST'])
def signup():
    account_type = request.args.get('type', 'business-owner')
    if account_type not in ACCOUNT_TYPES:
        return redirect(url_for('register'))
    if request.method == 'POST':
        # Placeholder: no account is saved yet
        return redirect(url_for('login'))
    return render_template('signup.html',
                           account_type=account_type,
                           label=ACCOUNT_TYPES[account_type])

@app.route('/login')
def login():
    return render_template('login.html')

@app.route('/businessOwner_register', methods=["GET", "POST"])
def businessOwner_register():

    if request.method == "POST":
        return("Accournt Created successfully")


    return render_template('businessOwner_register.html')


@app.route('/accountantBookkeeper_register')
def accountantBookkeeper_register():
    return render_template('accountantBookkeeper_register.html')


@app.route('/individualTaxpayer_register')
def individualTaxpayer_register():
    return render_template('individualTaxpayer_register.html')


@app.route('/serviceProvider_register')
def serviceProvider_register():
    return render_template('serviceProvider_register.html')

@app.route('/terms')
def terms():
    return render_template('terms.html')

@app.route('/privacy')
def privacy():
    return render_template('privacy.html')

@app.route('/forgot_password')
def forgot_password():
    return render_template('forgot_password.html')

if __name__ == '__main__':
    app.run(debug=True)