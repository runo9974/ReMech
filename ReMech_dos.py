from flask import Flask, render_template, request, session, redirect, url_for, flash, jsonify
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from difflib import SequenceMatcher
from pathlib import Path
import json

app = Flask(__name__)
app.secret_key = 'super_mega_ukulele'

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///remech_users.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    name = db.Column(db.String(100), default="Студент")
    faculty = db.Column(db.String(100), default="Мехмат")
    course = db.Column(db.Integer, default=1)
    history_data = db.Column(db.Text, default="")


with app.app_context():
    db.create_all()

SECTION_NAMES = {
    "OZN": "Означення", "THEOR": "Теорема", "PROOF": "Доведення",
    "EX": "Приклад", "TVERJ": "Твердження", "REM": "Зауваження",
    "VLAS": "Властивості"
}


FILES_MAP = {
    "матаналіз.txt": "matanal",
    "дискретна.txt": "diskretna",
    "фінаналіз.txt": "finanal",
    "ла.txt": "la"
}


def similarity(a: str, b: str):
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def fuzzy_score(text: str, query_words: list):
    words = text.lower().split()
    score = 0.0
    for qw in query_words:
        if not words: continue
        best_match = max([similarity(qw, w) for w in words])
        if best_match > 0.6: score += best_match
    return score


def read_topics(filename: str, subject_tag: str):
    topics = []
    current = None
    if not Path(filename).exists(): return []
    with open(filename, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.rstrip()
            if not line: continue
            if line.startswith("TEMA:"):
                if current: topics.append(current)
                current = {"TEMA": line[5:].strip(), "CONTENT": [], "subject_tag": subject_tag, "SUB_TITLES": []}
            elif line.startswith(("OZN:", "THEOR:", "PROOF:", "EX:", "TVERJ:", "REM:", "VLAS:")):
                key, val = line.split(":", 1)
                content_text = val.strip()
                current["CONTENT"].append({"type": key.upper(), "text": content_text})


                if key.upper() in ["OZN", "THEOR"] and content_text:

                    sub_title = content_text.split('.')[0].split('\n')[0]
                    current["SUB_TITLES"].append(sub_title)

            elif current and current["CONTENT"]:
                current["CONTENT"][-1]["text"] += "\n" + line
    if current: topics.append(current)
    return topics


TOPICS = []
for fname, tag in FILES_MAP.items():
    TOPICS.extend(read_topics(fname, tag))


@app.route("/", methods=["GET", "POST"])
def index():
    result = None
    subject = "default"
    user = User.query.get(session['user_id']) if 'user_id' in session else None

    if request.method == "POST":
        raw_query = request.form.get("query", "").strip()


        if raw_query.startswith("ПОКАЗАТИ ВСЕ:"):
            target_tag = raw_query.replace("ПОКАЗАТИ ВСЕ:", "").strip()
            subject = target_tag
            all_sections = []
            for t in TOPICS:
                if t.get("subject_tag") == target_tag:
                    all_sections.append({"header": "TOPIC_TITLE", "content": t["TEMA"]})
                    for s in t["CONTENT"]:
                        all_sections.append({
                            "header": SECTION_NAMES.get(s["type"], s["type"]),
                            "content": s["text"].replace("\n", "<br>")
                        })
            if all_sections:
                result = {"found": True, "title": "", "sections": all_sections}
            else:
                result = {"found": False}

        else:
            query_words = raw_query.lower().split()
            best_topic, best_score = None, 0
            for t in TOPICS:
                score_tema = fuzzy_score(t["TEMA"], query_words)
                score_sub = max([fuzzy_score(st, query_words) for st in t.get("SUB_TITLES", [])]) if t.get("SUB_TITLES") else 0
                final_score = max(score_tema, score_sub)
                if final_score > best_score:
                    best_score, best_topic = final_score, t

            if best_topic and best_score > 0.8:
                subject = best_topic["subject_tag"]
                result = {
                    "found": True,
                    "title": best_topic["TEMA"],
                    "sections": [{"header": SECTION_NAMES.get(s["type"], s["type"]),
                                  "content": s["text"].replace("\n", "<br>")}
                                 for s in best_topic["CONTENT"]]
                }
            else:
                result = {"found": False}


        if result and result.get("found") and raw_query and not raw_query.startswith("ПОКАЗАТИ ВСЕ:"):
            if user:
                h_list = user.history_data.split(',') if user.history_data else []
                if raw_query in h_list: h_list.remove(raw_query)
                h_list.insert(0, raw_query)
                user.history_data = ",".join(h_list[:10])
                db.session.commit()
            else:
                g_hist = session.get('guest_history', [])
                if raw_query in g_hist: g_hist.remove(raw_query)
                g_hist.insert(0, raw_query)
                session['guest_history'] = g_hist[:10]
                session.modified = True


    final_history = user.history_data.split(',') if (user and user.history_data) else session.get('guest_history', [])

    subjects_lists = {
        "matanal": [t["TEMA"] for t in TOPICS if t.get("subject_tag") == "matanal"],
        "diskretna": [t["TEMA"] for t in TOPICS if t.get("subject_tag") == "diskretna"],
        "finanal": [t["TEMA"] for t in TOPICS if t.get("subject_tag") == "finanal"],
        "la": [t["TEMA"] for t in TOPICS if t.get("subject_tag") == "la"]
    }

    return render_template("index.html", result=result, subject=subject,
                           history=final_history, user=user,
                           all_topics_json=json.dumps(subjects_lists))


@app.route("/auth", methods=["POST"])
def auth():

    if request.is_json:
        data = request.get_json()
        email = data.get("email")
        password = data.get("password")
        action = data.get("action")
    else:
        email = request.form.get("email")
        password = request.form.get("password")
        action = request.form.get("action")

    if action == "register":
        if User.query.filter_by(email=email).first():
            return jsonify({"success": False, "message": "Ця пошта вже зайнята"}), 400

        new_user = User(email=email, password=generate_password_hash(password), name=email.split('@')[0])
        db.session.add(new_user)
        db.session.commit()
        session['user_id'] = new_user.id
        return jsonify({"success": True})

    elif action == "login":
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, password):
            session['user_id'] = user.id
            return jsonify({"success": True})
        else:
            return jsonify({"success": False, "message": "Неправильна пошта або пароль"}), 401

    return jsonify({"success": False, "message": "Помилка запиту"}), 400


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for('index'))


@app.route("/update_profile", methods=["POST"])
def update_profile():
    if 'user_id' not in session:
        return jsonify({"success": False, "message": "Авторизуйтесь"}), 401

    data = request.get_json()
    new_name = data.get("name", "").strip()

    if not new_name:
        new_name = "Студент"

    user = User.query.get(session['user_id'])
    if user:
        user.name = new_name
        db.session.commit()
        return jsonify({"success": True, "new_name": user.name})

    return jsonify({"success": False, "message": "Користувача не знайдено"}), 404



if __name__ == "__main__":
    app.run(debug=True)