import os
import sqlite3
from flask import Flask, g, render_template, request, redirect, url_for, flash, session
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'dev-secret-change-in-production')

DATABASE = os.path.join(app.instance_path, 'tutorhub.sqlite')

# ---------- Database helpers ----------
def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db

def init_db():
    os.makedirs(app.instance_path, exist_ok=True)
    with app.app_context():
        db = get_db()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                bio TEXT DEFAULT '',
                campus TEXT DEFAULT '',
                created TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS tutors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                subject TEXT NOT NULL,
                hourly_rate REAL DEFAULT 0,
                availability TEXT DEFAULT '',
                qualifications TEXT DEFAULT '',
                created TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tutor_id INTEGER NOT NULL,
                reviewer_id INTEGER NOT NULL,
                rating INTEGER CHECK(rating >= 1 AND rating <= 5),
                comment TEXT DEFAULT '',
                created TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(tutor_id) REFERENCES tutors(id),
                FOREIGN KEY(reviewer_id) REFERENCES users(id)
            );
        ''')
        db.commit()

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

# ---------- Auth decorator ----------
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to continue.')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

# ---------- Routes ----------
@app.route('/')
def index():
    db = get_db()
    subject = request.args.get('subject', '').strip()
    query = '''
        SELECT t.id, t.subject, t.hourly_rate, t.availability, u.username, u.campus
        FROM tutors t JOIN users u ON t.user_id = u.id
    '''
    params = []
    if subject:
        query += ' WHERE t.subject LIKE ?'
        params.append(f'%{subject}%')
    query += ' ORDER BY t.created DESC'
    tutors = db.execute(query, params).fetchall()
    return render_template('index.html', tutors=tutors, current_subject=subject)

@app.route('/items/<int:tutor_id>')
def item_detail(tutor_id):
    db = get_db()
    tutor = db.execute('''
        SELECT t.*, u.username, u.campus, u.bio
        FROM tutors t JOIN users u ON t.user_id = u.id
        WHERE t.id = ?
    ''', (tutor_id,)).fetchone()
    if not tutor:
        flash('Tutor not found.')
        return redirect(url_for('index'))
    reviews = db.execute('''
        SELECT r.rating, r.comment, r.created, u.username
        FROM reviews r JOIN users u ON r.reviewer_id = u.id
        WHERE r.tutor_id = ?
        ORDER BY r.created DESC
    ''', (tutor_id,)).fetchall()
    return render_template('item_detail.html', tutor=tutor, reviews=reviews)

@app.route('/post', methods=['GET', 'POST'])
@login_required
def post_tutor():
    if request.method == 'POST':
        subject = request.form.get('subject', '').strip()
        hourly_rate = request.form.get('hourly_rate', 0)
        availability = request.form.get('availability', '').strip()
        qualifications = request.form.get('qualifications', '').strip()
        if not subject:
            flash('Subject is required.')
            return render_template('post.html')
        db = get_db()
        db.execute(
            'INSERT INTO tutors (user_id, subject, hourly_rate, availability, qualifications) VALUES (?, ?, ?, ?, ?)',
            (session['user_id'], subject, float(hourly_rate), availability, qualifications)
        )
        db.commit()
        flash('Tutor profile created!')
        return redirect(url_for('index'))
    return render_template('post.html')

@app.route('/review/<int:tutor_id>', methods=['POST'])
@login_required
def add_review(tutor_id):
    rating = request.form.get('rating', 3, type=int)
    comment = request.form.get('comment', '').strip()
    if rating < 1 or rating > 5:
        rating = 3
    db = get_db()
    db.execute(
        'INSERT INTO reviews (tutor_id, reviewer_id, rating, comment) VALUES (?, ?, ?, ?)',
        (tutor_id, session['user_id'], rating, comment)
    )
    db.commit()
    flash('Review submitted!')
    return redirect(url_for('item_detail', tutor_id=tutor_id))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        campus = request.form.get('campus', '').strip()
        if not username or not password:
            flash('Username and password required.')
            return render_template('register.html')
        db = get_db()
        existing = db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        if existing:
            flash('Username already taken.')
            return render_template('register.html')
        pw_hash = generate_password_hash(password)
        db.execute('INSERT INTO users (username, password_hash, campus) VALUES (?, ?, ?)',
                   (username, pw_hash, campus))
        db.commit()
        user = db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        session['user_id'] = user['id']
        session['username'] = username
        flash('Registered and logged in!')
        return redirect(url_for('index'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        db = get_db()
        user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            flash('Logged in!')
            return redirect(url_for('index'))
        flash('Invalid username or password.')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out.')
    return redirect(url_for('index'))

# ---------- Seed data ----------
def seed_tutors():
    db = get_db()
    if db.execute('SELECT COUNT(*) FROM tutors').fetchone()[0] > 0:
        return
    # create demo tutor user
    demo_pw = generate_password_hash('demo123')
    db.execute('INSERT OR IGNORE INTO users (id, username, password_hash, campus, bio) VALUES (1, ?, ?, ?, ?)',
               ('alex_tutor', demo_pw, 'State University', 'Math major, 3 years tutoring calculus and algebra.'))
    db.execute('INSERT OR IGNORE INTO users (id, username, password_hash, campus, bio) VALUES (2, ?, ?, ?, ?)',
               ('bella_science', demo_pw, 'City College', 'Biology TA, loves chemistry and genetics.'))
    db.execute('INSERT OR IGNORE INTO users (id, username, password_hash, campus, bio) VALUES (3, ?, ?, ?, ?)',
               ('carlos_write', demo_pw, 'Tech Institute', 'English minor, published writer, essay coaching.'))
    db.commit()
    # add tutor listings
    tutors = [
        (1, 'Calculus I, II, III', 25, 'Mon/Wed 3-6pm, Sat 10am-2pm', 'BS Math, 2 years tutoring center'),
        (1, 'Linear Algebra', 30, 'Tue/Thu 4-7pm', 'Graduate-level linear algebra'),
        (2, 'General Chemistry', 20, 'Mon-Fri 1-4pm', 'Lab assistant, A in Chem 101-102'),
        (2, 'Biology 101', 18, 'Weekends 10am-3pm', 'Pre-med, biology major'),
        (3, 'English Composition', 22, 'Wed/Fri 2-5pm', 'Published articles, essay editing experience'),
        (3, 'Spanish (beginner/intermediate)', 15, 'Tuesday 5-8pm', 'Native speaker, language tutor'),
    ]
    for uid, subj, rate, avail, qual in tutors:
        db.execute('INSERT INTO tutors (user_id, subject, hourly_rate, availability, qualifications) VALUES (?, ?, ?, ?, ?)',
                   (uid, subj, rate, avail, qual))
    db.commit()

@app.before_request
def ensure_initialized():
    if not hasattr(app, '_db_initialized'):
        init_db()
        seed_tutors()
        app._db_initialized = True

if __name__ == '__main__':
    app.run(debug=True)
# good enough
# good enough
