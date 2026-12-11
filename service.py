import json
import os
import secrets
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

import learning

DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:postgres@localhost:5432/course")
demo_context = ContextVar("demo_database", default=False)
USERS = {"teacher": "陈老师", **learning.STUDENTS}


def _visitor_url(url):
    """Derive the shared demo database URL by appending `_visitor` to the dbname."""
    info = {k: v for k, v in conninfo_to_dict(url).items() if v is not None}
    info["dbname"] = (info.get("dbname") or "postgres") + "_visitor"
    return make_conninfo(**info)


DEMO_DATABASE_URL = os.environ.get("DEMO_DATABASE_URL") or _visitor_url(DATABASE_URL)


@contextmanager
def connection():
    url = DEMO_DATABASE_URL if demo_context.get() else DATABASE_URL
    conn = psycopg.connect(url, row_factory=dict_row)
    try:
        with conn:  # one transaction: commit on success, rollback on error
            yield conn
    finally:
        conn.close()


def initialize():
    with connection() as db:
        for stmt in (
            "CREATE TABLE IF NOT EXISTS teacher_drafts(id TEXT PRIMARY KEY, version INTEGER NOT NULL, payload TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now())",
            "CREATE TABLE IF NOT EXISTS tasks(id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS questions(id BIGSERIAL PRIMARY KEY, task BIGINT REFERENCES tasks, prompt TEXT NOT NULL, maximum INTEGER NOT NULL CHECK(maximum>0))",
            "CREATE TABLE IF NOT EXISTS submissions(id BIGSERIAL PRIMARY KEY, task BIGINT REFERENCES tasks, student TEXT NOT NULL, UNIQUE(task,student))",
            "CREATE TABLE IF NOT EXISTS answers(sub BIGINT REFERENCES submissions, question BIGINT REFERENCES questions, body TEXT NOT NULL, score INTEGER CHECK(score>=0), PRIMARY KEY(sub,question))",
        ):
            db.execute(stmt)

        learning.migrate(db)
        db.execute("CREATE TABLE IF NOT EXISTS student_credentials(account TEXT PRIMARY KEY REFERENCES students(account), salt BYTEA NOT NULL, digest BYTEA NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS identities(account TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, salt BYTEA, digest BYTEA)")
        db.execute("CREATE TABLE IF NOT EXISTS classrooms(id BIGSERIAL PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, invite TEXT NOT NULL UNIQUE, UNIQUE(owner,name))")
        db.execute("CREATE TABLE IF NOT EXISTS memberships(classroom BIGINT REFERENCES classrooms, student TEXT REFERENCES students, PRIMARY KEY(classroom,student))")
        db.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS owner TEXT NOT NULL DEFAULT 'teacher'")
        db.execute("ALTER TABLE teacher_drafts ADD COLUMN IF NOT EXISTS owner TEXT NOT NULL DEFAULT 'teacher'")
        db.execute("INSERT INTO identities(account,name,role) VALUES('teacher','陈老师','teacher') ON CONFLICT (account) DO NOTHING")
        for row in db.execute("""SELECT s.account, s.name, s.class_name, sc.salt, sc.digest FROM students s
                LEFT JOIN student_credentials sc ON sc.account=s.account
                WHERE NOT EXISTS(SELECT 1 FROM identities i WHERE i.account=s.account)""").fetchall():
            db.execute("INSERT INTO identities(account,name,role,salt,digest) VALUES(%s,%s,'student',%s,%s)",
                       (row["account"], row["name"], row["salt"], row["digest"]))
            cid = classroom(db, "teacher", row["class_name"] or "原有学生")
            db.execute("INSERT INTO memberships VALUES(%s,%s)", (cid, row["account"]))


def classroom(db, owner, name):
    db.execute("INSERT INTO classrooms(owner,name,invite) VALUES(%s,%s,%s) ON CONFLICT (owner,name) DO NOTHING",
               (owner, name, secrets.token_hex(6).upper()))
    return db.execute("SELECT id FROM classrooms WHERE owner=%s AND name=%s", (owner, name)).fetchone()["id"]


def is_teacher(user):
    with connection() as db:
        return bool(db.execute("SELECT 1 FROM identities WHERE account=%s AND role='teacher'", (user,)).fetchone())


def save_teacher_draft(draft_id, version, payload, owner="teacher"):
    with connection() as db:
        raw = json.dumps(payload, ensure_ascii=False)
        if version == 0:
            changed = db.execute("INSERT INTO teacher_drafts(id,version,payload,owner) VALUES(%s,1,%s,%s) ON CONFLICT (id) DO NOTHING",
                                 (draft_id, raw, owner))
        else:
            changed = db.execute("UPDATE teacher_drafts SET payload=%s,version=version+1 WHERE id=%s AND version=%s AND owner=%s",
                                 (raw, draft_id, version, owner))
        if not changed.rowcount:
            raise ValueError("草稿已被更新或发布，请返回主页重新打开。")
    return {"ok": True}


# Older tasks have NULL scope. New tasks store the selected class names at publication.
VISIBLE_TASKS = """SELECT t.id FROM memberships m JOIN classrooms c ON c.id=m.classroom
    JOIN tasks t ON t.owner=c.owner WHERE m.student=%s AND
    (t.target_classes IS NULL OR EXISTS(SELECT 1 FROM jsonb_array_elements_text(t.target_classes::jsonb) g WHERE g.value=c.name))"""


def publish(title, questions, deadline=None, category="作业", minutes=None, show_key=False, show_analysis=False, show_score=True, draft_id=None, draft_version=0, target_classes=None, owner="teacher", after_review=False, objective_only=False):
    if show_analysis and any(not q.get("explanation", "").strip() for q in questions):
        raise ValueError("请为每道题填写可展示的解析。")
    if show_key and any(q.get("kind") == "short" and not q.get("reference", "").strip() for q in questions):
        raise ValueError("请填写简答题参考答案。")
    if deadline and deadline <= datetime.now(timezone.utc):
        raise ValueError("截止时间须晚于当前时间。")
    with connection() as db:
        targets = list(dict.fromkeys(target_classes or []))
        if not targets:
            raise ValueError("请至少选择一个投放班级。")
        available = {r["name"] for r in db.execute("SELECT name FROM classrooms WHERE owner=%s", (owner,))}
        if not set(targets) <= available:
            raise ValueError("所选班级已不可用，请刷新班级列表。")
        if draft_id and not db.execute("DELETE FROM teacher_drafts WHERE id=%s AND version=%s AND owner=%s", (draft_id, draft_version, owner)).rowcount:
            raise ValueError("草稿已被更新或发布，请返回主页重新打开。")
        tid = learning.add_task(db, title, questions, deadline.astimezone(timezone.utc).isoformat() if deadline else None, owner=owner)

        db.execute("UPDATE tasks SET category=%s,minutes=%s,show_key=%s,show_analysis=%s,show_score=%s,after_review=%s,objective_only=%s,target_classes=%s,owner=%s WHERE id=%s",
                   (category, minutes, show_key, show_analysis, show_score, after_review, objective_only, json.dumps(targets, ensure_ascii=False), owner, tid))
        return tid


def attempt(db, tid, user, begin=False):
    task = db.execute(f"SELECT * FROM tasks WHERE id=%s AND id IN ({VISIBLE_TASKS})", (tid, user)).fetchone()
    if not task:
        raise ValueError("任务不存在。")
    row = db.execute("SELECT * FROM attempts WHERE task=%s AND student=%s FOR UPDATE", (tid, user)).fetchone()
    if db.execute("SELECT 1 FROM submissions WHERE task=%s AND student=%s", (tid, user)).fetchone():
        raise ValueError("任务已提交。")
    now = datetime.now(timezone.utc)
    limits = [datetime.fromisoformat(task["deadline"])] if task["deadline"] else []
    if task["minutes"]:
        start = datetime.fromisoformat(row["started"]) if row else now
        limits.append(start + timedelta(minutes=task["minutes"]))
    expires = min(limits) if limits else None
    if expires and now >= expires:
        raise ValueError("作答时间已结束。")
    if not row:
        if not begin:
            raise ValueError("请先开始作答。")
        db.execute("INSERT INTO attempts(task,student,started,expires) VALUES(%s,%s,%s,%s) ON CONFLICT (task,student) DO NOTHING",
                   (tid, user, now.isoformat(), expires.isoformat() if expires else None))


def save_attempt(tid, user, data=None):
    with connection() as db:
        attempt(db, tid, user, begin=data is None)
        if data is not None:
            questions = {q["id"]: q for q in db.execute("SELECT * FROM questions WHERE task=%s", (tid,))}
            if not data.keys() <= questions.keys():
                raise ValueError("草稿题目与任务不符。")
            for key, value in data.items():
                if has_response(value):
                    learning.prepare_answer(db, questions[key], value, user)
            db.execute("UPDATE attempts SET draft=%s,saved_at=%s WHERE task=%s AND student=%s",
                       (json.dumps(data), datetime.now(timezone.utc).isoformat(), tid, user))
    return {"ok": True}


def submit(task, student, answers):
    with connection() as db:
        attempt(db, task, student)
        questions = db.execute("SELECT * FROM questions WHERE task=%s", (task,)).fetchall()
        if not questions or {q["id"] for q in questions} != set(answers):
            raise ValueError("请完整回答本次作业的全部题目。")
        try:
            sub = db.execute("INSERT INTO submissions(task,student) VALUES(%s,%s) RETURNING id", (task, student)).fetchone()["id"]
        except psycopg.errors.UniqueViolation as exc:
            raise ValueError("这份作业已经提交。") from exc
        for q in questions:
            learning.record_answer(db, sub, q, answers[q["id"]], student)
    return sub


def grade(sub, scores, owner="teacher"):
    with connection() as db:
        maxima = {r["id"]: r["maximum"] for r in db.execute(
            "SELECT q.id,q.maximum FROM answers a JOIN questions q ON a.question=q.id JOIN tasks t ON t.id=q.task WHERE a.sub=%s AND t.owner=%s",
            (sub, owner))}
        if not maxima or maxima.keys() != scores.keys() or any(not 0 <= v <= maxima[q] for q, v in scores.items()):
            raise ValueError("请为每题填写有效分数，且不得超过该题满分。")
        with db.cursor() as cur:
            cur.executemany("UPDATE answers SET score=%s WHERE sub=%s AND question=%s",
                            [(v, sub, q) for q, v in scores.items()])


def has_response(value):
    return bool(value.get("body", "").strip() or value.get("choices") or value.get("files"))


def collect_expired(db):
    # Old clients stored the draft before saved_at existed. An untouched attempt has '{}'.
    expired = db.execute("""SELECT a.task,a.student,a.draft FROM attempts a
        WHERE a.expires::timestamptz <= now() AND (a.saved_at IS NOT NULL OR a.draft <> '{}')
        AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.task=a.task AND s.student=a.student)
        ORDER BY a.task,a.student FOR UPDATE OF a SKIP LOCKED""").fetchall()
    for row in expired:
        sub = db.execute("""INSERT INTO submissions(task,student,timed_out) VALUES(%s,%s,TRUE)
            ON CONFLICT (task,student) DO NOTHING RETURNING id""", (row["task"], row["student"])).fetchone()
        if not sub:
            continue
        draft = json.loads(row["draft"])
        for q in db.execute("SELECT * FROM questions WHERE task=%s ORDER BY id", (row["task"],)):
            value = draft.get(str(q["id"]), {})
            if has_response(value):
                try:
                    learning.record_answer(db, sub["id"], q, value, row["student"])
                    continue
                except ValueError:
                    # Older drafts could contain invalid options or unavailable files.
                    pass
            db.execute("INSERT INTO answers(sub,question,body,score) VALUES(%s,%s,'',0)", (sub["id"], q["id"]))


def feedback_rules(task, submitted, reviewed):
    released = submitted and (reviewed or not task["after_review"])
    return dict(released=released, show_key=released and bool(task["show_key"]),
                show_analysis=released and bool(task["show_analysis"]),
                show_score=released and bool(task["show_score"]),
                show_subjective=released and not task["objective_only"])


def dashboard(user):
    teacher = is_teacher(user)
    tasks = []
    with connection() as db:
        collect_expired(db)
        query = "SELECT * FROM tasks"
        if teacher:
            query += " WHERE owner=%s"
        else:
            query += f" WHERE id IN ({VISIBLE_TASKS})"
        for task in db.execute(query + " ORDER BY id DESC", (user,)):
            tid = task["id"]
            questions = [dict(r) for r in db.execute("SELECT id,prompt,maximum,kind,options,solution,image,reference,explanation FROM questions WHERE task=%s ORDER BY id", (tid,))]
            own = db.execute("SELECT id FROM submissions WHERE student=%s AND task=%s", (user, tid)).fetchone()
            active = db.execute("SELECT started,expires,draft,saved_at FROM attempts WHERE student=%s AND task=%s", (user, tid)).fetchone()
            reviewed = bool(own) and not db.execute(
                "SELECT 1 FROM answers WHERE sub=%s AND score IS NULL", (own["id"],)).fetchone()
            feedback = feedback_rules(task, bool(own), reviewed)
            for q in questions:
                key = json.loads(q["solution"])
                learning.enrich(db, q, user, teacher)
                if not teacher:
                    if feedback["show_key"]:
                        q["solution"] = key
                    else:
                        q.pop("reference", None)
                    if not feedback["show_analysis"]:
                        q.pop("explanation", None)
            subs, totals = [], []
            points = {q["id"]: [] for q in questions}
            grades_by_user = {}
            comparable_scores = {}
            visible_points = {q["id"]: q["maximum"] for q in questions
                              if (feedback["show_subjective"] if q["kind"] == "short" else feedback["show_score"])}
            attachments = {}
            if teacher or own:
                file_query = """SELECT a.sub, a.question, f.id, f.name
                    FROM submissions s
                    JOIN answer_files a ON a.sub = s.id
                    JOIN files f ON f.id = a.file
                    WHERE s.task = %s"""
                params = (tid,)
                if not teacher:
                    file_query += " AND s.student = %s"
                    params += (user,)
                for file in db.execute(file_query + " ORDER BY a.sub, a.question, f.id", params):
                    attachments.setdefault((file["sub"], file["question"]), []).append(
                        {"id": file["id"], "name": file["name"]})
            for s in db.execute("SELECT s.id,s.student,s.timed_out,u.name FROM submissions s JOIN students u ON u.account=s.student WHERE s.task=%s ORDER BY s.id", (tid,)):
                rows = [dict(r) for r in db.execute("SELECT question,body,score FROM answers WHERE sub=%s ORDER BY question", (s["id"],))]
                total = None
                if all(r["score"] is not None for r in rows):
                    total = sum(r["score"] for r in rows)
                    totals.append(total)
                    grades_by_user[s["student"]] = total
                    if not teacher and visible_points:
                        comparable_scores[s["student"]] = sum(r["score"] for r in rows if r["question"] in visible_points)
                    for r in rows:
                        points[r["question"]].append(r["score"])
                if teacher or s["student"] == user:
                    for r in rows:
                        r["files"] = attachments.get((s["id"], r["question"]), [])
                    if not teacher:
                        for r in rows:
                            if r["question"] not in visible_points:
                                r["score"] = None
                        if len(visible_points) != len(questions):
                            total = None
                    subs.append(dict(reviewed=s["student"] in grades_by_user, id=s["id"], timed_out=s["timed_out"], student=s["student"], name=s["name"], answers=rows, total=total))
            maximum = sum(q["maximum"] for q in questions)
            if teacher:
                for q in questions:
                    values = points[q["id"]]
                    q["rate"] = round(100 * sum(values) / len(values) / q["maximum"], 1) if values else None
            progress = {}
            if not teacher:
                totals = []
            if not teacher and own and subs[0]["reviewed"]:
                classmates = [r["student"] for r in db.execute("""SELECT DISTINCT b.student FROM classrooms c JOIN memberships a ON c.id=a.classroom
                    JOIN memberships b ON c.id=b.classroom WHERE a.student=%s AND c.owner=%s
                    AND (%s::text IS NULL OR c.name IN (SELECT value FROM jsonb_array_elements_text(%s::jsonb)))""",
                    (user, task["owner"], task["target_classes"], task["target_classes"]))]
                finished = [r["student"] for r in db.execute("SELECT student FROM submissions WHERE task=%s ORDER BY id", (tid,)) if r["student"] in classmates]
                progress = dict(class_size=len(classmates), finished=len(finished), position=finished.index(user) + 1 if user in finished else None)
                if user in comparable_scores:
                    values = [comparable_scores[a] for a in classmates if a in comparable_scores]
                    progress["comparison"] = dict(mine=comparable_scores[user], average=round(sum(values) / len(values), 2),
                                                  highest=max(values), maximum=sum(visible_points.values()), count=len(values))
                if feedback["show_score"] and feedback["show_subjective"]:
                    cohort = [grades_by_user[a] for a in classmates if a in grades_by_user]
                    totals = cohort
                    if user in grades_by_user:
                        progress.update(rank=1 + sum(v > grades_by_user[user] for v in cohort), ranked=len(cohort))
            session = dict(active) if active and not own else None
            if session:
                session["draft"] = json.loads(session["draft"])
            settings = dict(task)
            settings["target_classes"] = json.loads(task["target_classes"]) if task["target_classes"] else None
            if not teacher:
                settings.update(show_key=feedback["show_key"], show_analysis=feedback["show_analysis"],
                                show_score=feedback["show_score"], objective_only=not feedback["show_subjective"])
            tasks.append(dict(**settings, attempt=session, progress=progress, questions=questions if teacher or own or active else [], submissions=subs, maximum=maximum,
                              graded=len(totals), average=round(sum(totals) / len(totals), 2) if totals and (teacher or task["show_score"]) else None,
                              passed=sum(v * 100 >= maximum * 60 for v in totals) if teacher else None))
    return tasks
