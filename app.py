import os
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

# Load variables from a local .env file (used on your laptop, ignored on Render)
load_dotenv()

app = Flask(__name__)

# Read SECRET_KEY from Render Environment Variables (safe, not hardcoded in GitHub!)
app.secret_key = os.environ.get('SECRET_KEY', 'dev-secret-change-in-production')

# ---------------- DATABASE CONFIG ----------------
db_url = os.environ.get('DATABASE_URL')

if db_url:
    # Make sure SQLAlchemy uses the modern Psycopg 3 driver (postgresql+psycopg://)
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql+psycopg://", 1)
    elif db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+psycopg://", 1)
else:
    # Fallback for running locally on your own computer without Neon
    db_url = "sqlite:///finance.db"

app.config['SQLALCHEMY_DATABASE_URI'] = db_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Important for Neon (serverless Postgres sleeps when idle!)
if db_url.startswith("postgresql"):
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        "pool_pre_ping": True,   # Checks if DB is awake before running a query
        "pool_recycle": 300,     # Refreshes old connections every 5 minutes
    }

db = SQLAlchemy(app)

# ---------------- MODELS ----------------

class Transaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    description = db.Column(db.String(100))
    amount = db.Column(db.Float)
    type = db.Column(db.String(10))
    date = db.Column(db.String(20))
    user = db.Column(db.String(50))


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True)
    password = db.Column(db.String(200))


# ---------------- SAFE DB INITIALIZATION ----------------
db_initialized = False

def ensure_db():
    global db_initialized
    if not db_initialized:
        db.create_all()
        db_initialized = True

@app.before_request
def setup_database_if_needed():
    # Skip DB check for /health and CSS/static files
    if request.endpoint in ('health', 'static'):
        return
    ensure_db()

# Try creating tables on startup, without crashing the whole server if Neon is still waking up
try:
    with app.app_context():
        ensure_db()
except Exception as e:
    print(f"Database init postponed (will retry on first request): {e}")


# ---------------- ROUTES ----------------

@app.route('/health')
def health():
    return {"status": "ok"}, 200


@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        username = request.form['username']
        password = generate_password_hash(request.form['password'])

        existing_user = User.query.filter_by(username=username).first()
        if existing_user:
            return render_template('signup.html', error="That username is already taken. Try another one.")

        user = User(username=username, password=password)
        db.session.add(user)
        db.session.commit()

        return redirect('/login')

    return render_template('signup.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        user = User.query.filter_by(username=username).first()

        if user and check_password_hash(user.password, password):
            session['user'] = username
            return redirect('/')
        else:
            return render_template('login.html', error="Invalid username or password. Please try again.")

    return render_template('login.html')


@app.route('/')
def index():
    if 'user' not in session:
        return redirect('/login')

    data = Transaction.query.filter_by(user=session['user']).all()

    income = sum(t.amount for t in data if t.type == "Income")
    expense = sum(t.amount for t in data if t.type == "Expense")
    balance = income - expense

    return render_template(
        'index.html',
        data=data,
        income=income,
        expense=expense,
        balance=balance
    )


@app.route('/add', methods=['GET', 'POST'])
def add():
    if 'user' not in session:
        return redirect('/login')

    if request.method == 'POST':
        desc = request.form['description']
        amount = float(request.form['amount'])
        t_type = request.form['type']
        date = request.form['date']

        new_data = Transaction(
            description=desc,
            amount=amount,
            type=t_type,
            date=date,
            user=session['user']
        )

        db.session.add(new_data)
        db.session.commit()

        return redirect('/')

    return render_template('add.html')


@app.route('/delete/<int:id>')
def delete(id):
    if 'user' not in session:
        return redirect('/login')

    # Modern SQLAlchemy 2.x way (replaces deprecated .query.get())
    data = db.session.get(Transaction, id)

    if data and data.user == session['user']:
        db.session.delete(data)
        db.session.commit()

    return redirect('/')


@app.route('/logout')
def logout():
    session.pop('user', None)
    return redirect('/login')


if __name__ == "__main__":
    # Debug mode only turns on when FLASK_DEBUG=1 is set locally
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1')