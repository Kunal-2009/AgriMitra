from flask import Flask, request, jsonify, session, render_template, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import sqlite3
import json
from pathlib import Path
import os
from PIL import Image

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "plant_doctor.db"
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = BASE_DIR / "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.secret_key = "change-me-to-a-secure-key-in-production"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def load_json(name):
    p = DATA_DIR / name
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/signup", methods=["POST"])
def signup():
    data = request.json or {}
    username = data.get("username")
    password = data.get("password")
    if not username or not password:
        return jsonify({"error": "username and password required"}), 400
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id FROM users WHERE username = ?", (username,))
    if cur.fetchone():
        conn.close()
        return jsonify({"error": "username exists"}), 400
    pwd = generate_password_hash(password)
    cur.execute("INSERT INTO users (username, password_hash, points) VALUES (?, ?, 0)", (username, pwd))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/login", methods=["POST"])
def login():
    data = request.json or {}
    username = data.get("username")
    password = data.get("password")
    if not username or not password:
        return jsonify({"error": "username and password required"}), 400
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id, password_hash, points FROM users WHERE username = ?", (username,))
    row = cur.fetchone()
    conn.close()
    if not row or not check_password_hash(row[1], password):
        return jsonify({"error": "invalid credentials"}), 401
    session["user_id"] = row[0]
    session["username"] = username
    return jsonify({"ok": True, "username": username, "points": row[2]})


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/user", methods=["GET"])
def get_user():
    uid = session.get("user_id")
    if not uid:
        return jsonify({"user": None})
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id, username, points FROM users WHERE id = ?", (uid,))
    row = cur.fetchone()
    conn.close()
    if not row:
        return jsonify({"user": None})
    return jsonify({"user": {"id": row[0], "username": row[1], "points": row[2]}})


@app.route("/api/quiz", methods=["GET"])
def get_quiz():
    # Simple sample quiz. In production this would be data-driven.
    questions = [
        {
            "id": 1,
            "q": "Which symptom indicates a fungal infection on leaves?",
            "options": ["Yellow spots", "Brown circular spots", "Fresh new shoots", "Healthy green"],
            "answer": 1
        },
        {
            "id": 2,
            "q": "What is a common first step to treat many leaf diseases?",
            "options": ["Increase watering heavily", "Remove affected leaves", "Add synthetic fertilizer", "Plant denser"],
            "answer": 1
        }
    ]
    # Do not send correct answers in production; for demo we keep them.
    return jsonify({"questions": questions})


@app.route("/api/quiz/submit", methods=["POST"])
def submit_quiz():
    data = request.json or {}
    score = int(data.get("score", 0))
    uid = session.get("user_id")
    if not uid:
        return jsonify({"error": "authentication required"}), 401
    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE users SET points = points + ? WHERE id = ?", (score, uid))
    conn.commit()
    cur.execute("SELECT points FROM users WHERE id = ?", (uid,))
    points = cur.fetchone()[0]
    conn.close()
    return jsonify({"ok": True, "points": points})


@app.route("/api/symptoms", methods=["POST"])
def symptoms():
    data = request.json or {}
    symptoms = data.get("symptoms", [])
    if not isinstance(symptoms, list):
        return jsonify({"error": "symptoms must be a list"}), 400
    mapping = load_json("symptoms.json")
    # Simple best-overlap matching
    best = None
    best_score = 0
    for disease, info in mapping.items():
        sset = set([s.lower() for s in info.get("symptoms", [])])
        score = len(sset.intersection([s.lower() for s in symptoms]))
        if score > best_score:
            best_score = score
            best = (disease, info)
    if not best:
        return jsonify({"disease": None, "confidence": 0})
    disease, info = best
    return jsonify({"disease": disease, "cure": info.get("cure", "No cure provided"), "confidence": float(best_score)})


@app.route("/api/crops", methods=["POST"])
def crops():
    data = request.json or {}
    region = (data.get("region") or "").lower()
    season = (data.get("season") or "").lower()
    crops = load_json("crops.json")
    region_data = crops.get(region)
    if not region_data:
        return jsonify({"error": "region not found"}), 404
    rec = region_data.get(season)
    if not rec:
        return jsonify({"error": "season not found for region"}), 404
    return jsonify({"recommended": rec})


@app.route('/api/identify', methods=['POST'])
def identify_image():
    # Accepts multipart/form-data with `image` field
    if 'image' not in request.files:
        return jsonify({'error': 'no file part'}), 400
    file = request.files['image']
    if file.filename == '':
        return jsonify({'error': 'no selected file'}), 400
    filename = secure_filename(file.filename)
    out_path = UPLOAD_DIR / filename
    file.save(str(out_path))

    # Very simple image heuristic classifier: count green vs brown pixels
    try:
        img = Image.open(str(out_path)).convert('RGB')
        w, h = img.size
        pixels = img.load()
        green = 0
        brown = 0
        total = 0
        for x in range(0, w, max(1, w//100)):
            for y in range(0, h, max(1, h//100)):
                r, g, b = pixels[x, y]
                total += 1
                # heuristics
                if g > r + 15 and g > b + 15:
                    green += 1
                if r > g + 10 and g < b + 20 and r > 90:
                    brown += 1
        # classify
        if brown > green * 0.6 and brown > 5:
            label = 'likely disease / necrosis (brown areas)'
        elif green > brown * 0.8 and green > 5:
            label = 'mostly healthy green foliage'
        else:
            label = 'uncertain: needs expert review'
        return jsonify({'label': label, 'green': green, 'brown': brown, 'total_samples': total})
    except Exception as e:
        return jsonify({'error': 'failed to process image', 'details': str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
