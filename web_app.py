from flask import Flask, render_template, request, redirect, url_for, flash, session
from sqlalchemy import text, select
from sqlalchemy.orm import joinedload

from db.config import create_session_factory
from db.models import Base, User, Submission
from db.repository import AntiplagiarismRepository

app = Flask(__name__)
app.secret_key = "antiplag-secret-key"

session_factory = create_session_factory(echo=True)
repo = AntiplagiarismRepository(session_factory)


def init_db():
    #создает таблицы если их нет, начальное развертывание
    engine = session_factory.kw["bind"]
    Base.metadata.create_all(bind=engine)

    #хранимая процедура, получает язык и время решенния которое проверяется на том же яхыке, загруженных раньше
    create_proc_sql = """
    CREATE PROCEDURE IF NOT EXISTS sp_get_candidate_submissions(IN p_target_submission_id INT)
    BEGIN
        DECLARE v_lang_id INT;
        DECLARE v_uploaded_at DATETIME(6);

        SELECT language_id, uploaded_at
          INTO v_lang_id, v_uploaded_at
          FROM submissions
         WHERE id = p_target_submission_id
         LIMIT 1;

        IF v_lang_id IS NOT NULL THEN
            SELECT s.id
              FROM submissions s
             WHERE s.language_id = v_lang_id
               AND s.id <> p_target_submission_id
               AND (
                   s.uploaded_at < v_uploaded_at
                   OR (s.uploaded_at = v_uploaded_at AND s.id < p_target_submission_id)
               )
             ORDER BY s.uploaded_at ASC, s.id ASC;
        END IF;
    END
    """
    #создает процедуру
    with engine.begin() as conn:
        conn.execute(text(create_proc_sql))

        #добавляет языки программирования на которых публикуются решения
    repo.ensure_language("python", "Python")
    repo.ensure_language("cpp", "C++")


#читает логин сессии и возвращает объект пользователя или его отсутствие. проверка аворизации пользователя
def get_current_user():
    username = session.get("username")
    if not username:
        return None
    return repo.get_user_by_username(username)

#маршрут главной страницы
@app.route("/", methods=["GET", "POST"])
def index():
    current_user = get_current_user()

#определение действия по скрытому полю актион
    if request.method == "POST":
        action = request.form.get("action")
#регистрация
        #данные из формы
        if action == "register":
            username = request.form["username"]
            email = request.form["email"]
            password = request.form["password"]
            #вызов репозитория, сообщение пользователю, проверка уникальности
            try:
                user = repo.register_user(username, email, password)
                flash(f"Пользователь {user.username} зарегистрирован. Теперь войдите.", "success")
            except Exception as e:
                flash(f"Ошибка регистрации: {e}", "error")
            return redirect(url_for("index"))
#ищем пользователя по логину
        if action == "login":
            username = request.form["username"]
            password = request.form["password"]
            user = repo.get_user_by_username(username)
            #сохранение при успехе или сообщение при ошибке
            if user and user.password_hash == password:
                session["user_id"] = user.id
                session["username"] = user.username
                flash(f"Добро пожаловать, {user.username}!", "success")
            else:
                flash("Неверный логин или пароль", "error")
            return redirect(url_for("index"))
#
        if action == "upload":
            if not current_user:
                flash("Сначала войдите в аккаунт, чтобы загрузить решение", "error")
                return redirect(url_for("index"))
            language_code = request.form["language"]
            filename = request.form["filename"]
            source_code = request.form["source_code"]
            try:
                sub = repo.create_submission(
                    user_id=current_user.id,
                    language_code=language_code,
                    filename=filename,
                    source_code=source_code,
                )
                repo.analyze_submission(sub.id)
                flash(f"Решение #{sub.id} ({sub.filename}) загружено, отчёт автоматически построен", "success")
            except Exception as e:
                flash(f"Ошибка загрузки: {e}", "error")
            return redirect(url_for("index"))

    with session_factory() as s:
        users = s.execute(select(User)).scalars().all()
        submissions = s.execute(
            select(Submission).options(
                joinedload(Submission.author),
                joinedload(Submission.language),
                joinedload(Submission.report),
            )
        ).scalars().all()

    return render_template("index.html", users=users, submissions=submissions, current_user=current_user)


@app.route("/logout")
def logout():
    session.clear()
    flash("Вы вышли из аккаунта", "success")
    return redirect(url_for("index"))


@app.route("/check/<int:submission_id>")
def check(submission_id):
    try:
        repo.analyze_submission(submission_id)
        flash(f"Отчёт для решения #{submission_id} перестроен", "success")
    except Exception as e:
        flash(f"Ошибка проверки: {e}", "error")
    return redirect(url_for("report", submission_id=submission_id))


@app.route("/report/<int:submission_id>")
def report(submission_id):
    submission = repo.get_submission(submission_id)
    report_obj = repo.get_report_with_details(submission_id)

    if not submission or not report_obj:
        flash("Отчёт не найден", "error")
        return redirect(url_for("index"))

    matches_data = []
    for match in report_obj.matches:
        matched_sub = match.matched_submission
        src_lines = submission.source_code.splitlines()
        dst_lines = matched_sub.source_code.splitlines()
        matches_data.append({
            "matched_filename": matched_sub.filename,
            "matched_author": matched_sub.author.username,
            "similarity": match.similarity,
            "src_start": match.source_start_line,
            "src_end": match.source_end_line,
            "dst_start": match.matched_start_line,
            "dst_end": match.matched_end_line,
            "src_fragment": "\n".join(
                f"{i+1}: {src_lines[i]}"
                for i in range(match.source_start_line - 1, min(match.source_end_line, len(src_lines)))
            ),
            "dst_fragment": "\n".join(
                f"{i+1}: {dst_lines[i]}"
                for i in range(match.matched_start_line - 1, min(match.matched_end_line, len(dst_lines)))
            ),
        })

    return render_template(
        "report.html",
        submission=submission,
        report=report_obj,
        matches=matches_data,
    )


@app.route("/delete/<int:submission_id>", methods=["POST"])
def delete(submission_id):
    current_user = get_current_user()
    if not current_user:
        flash("Сначала войдите в аккаунт", "error")
        return redirect(url_for("index"))

    sub = repo.get_submission(submission_id)
    if sub is None:
        flash(f"Решение #{submission_id} не найдено", "error")
        return redirect(url_for("index"))
    if sub.user_id != current_user.id:
        flash("Вы можете удалять только свои решения", "error")
        return redirect(url_for("index"))

    try:
        repo.delete_submission(submission_id)
        flash(f"Решение #{submission_id} удалено", "success")
    except Exception as e:
        flash(f"Ошибка удаления: {e}", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="127.0.0.1", port=5000)