import json
import secrets
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import sqlite3
import learning
from pathlib import Path
from contextlib import contextmanager

DATABASE = Path(__file__).with_name("course.sqlite3")
demo_context = ContextVar("demo_database", default=False)
USERS = {"teacher":"陈老师", **learning.STUDENTS}

@contextmanager
def connection():
    db = sqlite3.connect(DATABASE.with_name("course-visitor.sqlite3") if demo_context.get() else DATABASE)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()

def initialize():
    with connection() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS teacher_drafts(id TEXT PRIMARY KEY, version INTEGER NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, title TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY, task INTEGER REFERENCES tasks,
            prompt TEXT NOT NULL, maximum INTEGER NOT NULL CHECK(maximum>0));
        CREATE TABLE IF NOT EXISTS submissions(id INTEGER PRIMARY KEY, task INTEGER REFERENCES tasks,
            student TEXT NOT NULL, UNIQUE(task,student));
        CREATE TABLE IF NOT EXISTS answers(sub INTEGER REFERENCES submissions, question INTEGER REFERENCES questions,
            body TEXT NOT NULL, score INTEGER CHECK(score>=0), PRIMARY KEY(sub,question));
        """)

        learning.migrate(db)
        db.execute("CREATE TABLE IF NOT EXISTS student_credentials(account TEXT PRIMARY KEY REFERENCES students(account),salt BLOB NOT NULL,digest BLOB NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS identities(account TEXT PRIMARY KEY, name TEXT NOT NULL,
            role TEXT NOT NULL, salt BLOB, digest BLOB)""")
        db.execute("""CREATE TABLE IF NOT EXISTS classrooms(id INTEGER PRIMARY KEY, owner TEXT NOT NULL,
            name TEXT NOT NULL, invite TEXT NOT NULL UNIQUE, UNIQUE(owner,name))""")
        db.execute("""CREATE TABLE IF NOT EXISTS memberships(classroom INTEGER REFERENCES classrooms,
            student TEXT REFERENCES students, PRIMARY KEY(classroom,student))""")
        for table in ("tasks","teacher_drafts"):
            if "owner" not in {r[1] for r in db.execute(f"PRAGMA table_info({table})")}:
                db.execute(f"ALTER TABLE {table} ADD COLUMN owner TEXT NOT NULL DEFAULT 'teacher'")
        db.execute("INSERT OR IGNORE INTO identities(account,name,role) VALUES('teacher','陈老师','teacher')")
        for row in db.execute("""SELECT s.*,sc.salt,sc.digest FROM students s LEFT JOIN student_credentials sc ON sc.account=s.account
                WHERE NOT EXISTS(SELECT 1 FROM identities i WHERE i.account=s.account)""").fetchall():
            db.execute("INSERT INTO identities(account,name,role,salt,digest) VALUES(?,?,'student',?,?)",
                       (row["account"],row["name"],row["salt"],row["digest"]))
            cid=classroom(db,"teacher",row["class_name"] or "原有学生")
            db.execute("INSERT INTO memberships VALUES(?,?)",(cid,row["account"]))

def classroom(db,owner,name):
    db.execute("INSERT INTO classrooms(owner,name,invite) VALUES(?,?,?) ON CONFLICT(owner,name) DO NOTHING",
               (owner,name,secrets.token_hex(6).upper()))
    return db.execute("SELECT id FROM classrooms WHERE owner=? AND name=?",(owner,name)).fetchone()[0]

def is_teacher(user):
    with connection() as db:
        return bool(db.execute("SELECT 1 FROM identities WHERE account=? AND role='teacher'",(user,)).fetchone())


def save_teacher_draft(draft_id, version, payload, owner="teacher"):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        raw = json.dumps(payload,ensure_ascii=False)
        if version == 0:
            changed = db.execute("INSERT OR IGNORE INTO teacher_drafts(id,version,payload,owner) VALUES(?,1,?,?)",(draft_id,raw,owner))
        else:
            changed = db.execute("UPDATE teacher_drafts SET payload=?,version=version+1 WHERE id=? AND version=? AND owner=?",(raw,draft_id,version,owner))
        if not changed.rowcount:
            raise ValueError("草稿已被更新或发布，请返回主页重新打开。")
    return {"ok":True}

# Older tasks have NULL scope. New tasks store the selected class names at publication.
VISIBLE_TASKS = """SELECT t.id FROM memberships m JOIN classrooms c ON c.id=m.classroom
    JOIN tasks t ON t.owner=c.owner WHERE m.student=? AND
    (t.target_classes IS NULL OR EXISTS(SELECT 1 FROM json_each(t.target_classes) g WHERE g.value=c.name))"""

def publish(title, questions, deadline=None, category="作业", minutes=None, show_key=False, show_analysis=False, show_score=True, draft_id=None, draft_version=0, target_classes=None, owner="teacher"):
    if show_analysis and any(not q.get("explanation","").strip() for q in questions):
        raise ValueError("请为每道题填写可展示的解析。")
    if show_key and any(q.get("kind")=="short" and not q.get("reference","").strip() for q in questions):
        raise ValueError("请填写简答题参考答案。")
    if deadline and deadline <= datetime.now(timezone.utc):
        raise ValueError("截止时间须晚于当前时间。")
    with connection() as db:
        targets=list(dict.fromkeys(target_classes or []))
        if not targets:
            raise ValueError("请至少选择一个投放班级。")
        available={r[0] for r in db.execute("SELECT name FROM classrooms WHERE owner=?",(owner,))}
        if not set(targets)<=available:
            raise ValueError("所选班级已不可用，请刷新班级列表。")
        if draft_id and not db.execute("DELETE FROM teacher_drafts WHERE id=? AND version=? AND owner=?",(draft_id,draft_version,owner)).rowcount:
            raise ValueError("草稿已被更新或发布，请返回主页重新打开。")
        tid = learning.add_task(db, title, questions, deadline.astimezone(timezone.utc).isoformat() if deadline else None,owner=owner)

        db.execute("UPDATE tasks SET category=?,minutes=?,show_key=?,show_analysis=?,show_score=?,target_classes=?,owner=? WHERE id=?",
                   (category,minutes,show_key,show_analysis,show_score,json.dumps(targets,ensure_ascii=False),owner,tid))
        return tid

def attempt(db,tid,user,begin=False):
    task=db.execute(f"SELECT * FROM tasks WHERE id=? AND id IN ({VISIBLE_TASKS})",(tid,user)).fetchone()
    if not task: raise ValueError("任务不存在。")
    if db.execute("SELECT 1 FROM submissions WHERE task=? AND student=?",(tid,user)).fetchone():
        raise ValueError("任务已提交。")
    row=db.execute("SELECT * FROM attempts WHERE task=? AND student=?",(tid,user)).fetchone()
    now=datetime.now(timezone.utc)
    limits=[datetime.fromisoformat(task["deadline"])] if task["deadline"] else []
    if task["minutes"]:
        start=datetime.fromisoformat(row["started"]) if row else now
        limits.append(start+timedelta(minutes=task["minutes"]))
    expires=min(limits) if limits else None
    if expires and now>=expires: raise ValueError("作答时间已结束。")
    if not row:
        if not begin: raise ValueError("请先开始作答。")
        db.execute("INSERT INTO attempts(task,student,started,expires) VALUES(?,?,?,?)",
                   (tid,user,now.isoformat(),expires.isoformat() if expires else None))

def save_attempt(tid,user,data=None):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        attempt(db,tid,user,begin=data is None)
        if data is not None:
            ids={r[0] for r in db.execute("SELECT id FROM questions WHERE task=?",(tid,))}
            if not data.keys()<=ids: raise ValueError("草稿题目与任务不符。")
            db.execute("UPDATE attempts SET draft=? WHERE task=? AND student=?",(json.dumps(data),tid,user))
    return {"ok":True}

def submit(task, student, answers):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        attempt(db,task,student)
        questions = db.execute("SELECT * FROM questions WHERE task=?", (task,)).fetchall()
        if not questions or {q["id"] for q in questions} != set(answers):
            raise ValueError("请完整回答本次作业的全部题目。")
        try:
            sub = db.execute("INSERT INTO submissions(task,student) VALUES(?,?)", (task,student)).lastrowid
        except sqlite3.IntegrityError as exc:
            raise ValueError("这份作业已经提交。") from exc
        for q in questions:
            learning.record_answer(db,sub,q,answers[q["id"]],student)
    return sub

def grade(sub, scores, owner="teacher"):
    with connection() as db:
        maxima = dict(db.execute("SELECT q.id,q.maximum FROM answers a JOIN questions q ON a.question=q.id JOIN tasks t ON t.id=q.task WHERE a.sub=? AND t.owner=?", (sub,owner)))
        if not maxima or maxima.keys() != scores.keys() or any(not 0 <= v <= maxima[q] for q,v in scores.items()):
            raise ValueError("请为每题填写有效分数，且不得超过该题满分。")
        db.executemany("UPDATE answers SET score=? WHERE sub=? AND question=?",
                       [(v,sub,q) for q,v in scores.items()])

def dashboard(user):
    teacher = is_teacher(user)
    tasks = []
    with connection() as db:
        db.execute("BEGIN")
        query="SELECT * FROM tasks"
        if teacher:
            query+=" WHERE owner=?"
        else:
            query+=f" WHERE id IN ({VISIBLE_TASKS})"
        for task in db.execute(query+" ORDER BY id DESC",(user,)):
            tid = task["id"]
            questions = [dict(r) for r in db.execute("SELECT id,prompt,maximum,kind,options,solution,image,reference,explanation FROM questions WHERE task=? ORDER BY id",(tid,))]
            own=db.execute("SELECT id FROM submissions WHERE student=? AND task=?",(user,tid)).fetchone()
            active=db.execute("SELECT started,expires,draft FROM attempts WHERE student=? AND task=?",(user,tid)).fetchone()
            release=bool(own) and (not task["after_review"] or not db.execute(
                "SELECT 1 FROM answers WHERE sub=? AND score IS NULL",(own["id"],)).fetchone())
            for q in questions:
                key=json.loads(q["solution"])
                learning.enrich(db,q,user,teacher)
                if not teacher:
                    if release and task["show_key"]: q["solution"]=key
                    else: q.pop("reference",None)
                    if not release or not task["show_analysis"]: q.pop("explanation",None)
            subs, totals = [], []
            points = {q["id"]: [] for q in questions}
            grades_by_user={}
            comparable_scores={}
            visible_points={q["id"]:q["maximum"] for q in questions
                            if (not task["objective_only"] if q["kind"]=="short" else task["show_score"])}
            for s in db.execute("SELECT s.id,s.student,u.name FROM submissions s JOIN students u ON u.account=s.student WHERE s.task=? ORDER BY s.id",(tid,)):
                rows = [dict(r) for r in db.execute("SELECT question,body,score FROM answers WHERE sub=? ORDER BY question",(s["id"],))]
                total = None
                if all(r["score"] is not None for r in rows):
                    total = sum(r["score"] for r in rows)
                    totals.append(total)
                    grades_by_user[s["student"]]=total
                    if not teacher and visible_points:
                        comparable_scores[s["student"]]=sum(r["score"] for r in rows if r["question"] in visible_points)
                    for r in rows:
                        points[r["question"]].append(r["score"])
                if teacher or s["student"] == user:
                    for r in rows:
                        r["files"] = [dict(f) for f in db.execute("SELECT f.id,f.name FROM files f JOIN answer_files a ON f.id=a.file WHERE a.sub=? AND a.question=?",(s["id"],r["question"]))]
                    if not teacher and not task["show_score"]:
                        objective={q["id"] for q in questions if q["kind"]!="short"}
                        for r in rows:
                            if r["question"] in objective: r["score"]=None
                        if objective: total=None
                    if not teacher and task["objective_only"]:
                        subjective={q["id"] for q in questions if q["kind"]=="short"}
                        for r in rows:
                            if r["question"] in subjective: r["score"]=None
                        total=None
                    subs.append(dict(reviewed=s["student"] in grades_by_user,id=s["id"],student=s["student"],name=s["name"],answers=rows,total=total))
            maximum = sum(q["maximum"] for q in questions)
            if teacher:
                for q in questions:
                    values = points[q["id"]]
                    q["rate"] = round(100*sum(values)/len(values)/q["maximum"],1) if values else None
            progress={}
            if not teacher:
                totals=[]
            if not teacher and own and subs[0]["reviewed"]:
                classmates=[r[0] for r in db.execute("""SELECT DISTINCT b.student FROM classrooms c JOIN memberships a ON c.id=a.classroom
                    JOIN memberships b ON c.id=b.classroom WHERE a.student=? AND c.owner=?
                    AND (? IS NULL OR c.name IN (SELECT value FROM json_each(?)))""",
                    (user,task["owner"],task["target_classes"],task["target_classes"]))]
                finished=[r[0] for r in db.execute("SELECT student FROM submissions WHERE task=? ORDER BY id",(tid,)) if r[0] in classmates]
                progress=dict(class_size=len(classmates),finished=len(finished),position=finished.index(user)+1 if user in finished else None)
                if user in comparable_scores:
                    values=[comparable_scores[a] for a in classmates if a in comparable_scores]
                    progress["comparison"]=dict(mine=comparable_scores[user],average=round(sum(values)/len(values),2),
                                                highest=max(values),maximum=sum(visible_points.values()),count=len(values))
                if task["show_score"] and not task["objective_only"]:
                    cohort=[grades_by_user[a] for a in classmates if a in grades_by_user]
                    totals=cohort
                    if user in grades_by_user:
                        progress.update(rank=1+sum(v>grades_by_user[user] for v in cohort),ranked=len(cohort))
            session=dict(active) if active and not own else None
            if session: session["draft"]=json.loads(session["draft"])
            settings=dict(task)
            settings["target_classes"]=json.loads(task["target_classes"]) if task["target_classes"] else None
            if not teacher and not release:
                settings.update(show_key=False,show_analysis=False)
            tasks.append(dict(**settings,attempt=session,progress=progress,questions=questions if teacher or own or active else [],submissions=subs,maximum=maximum,
                              graded=len(totals),average=round(sum(totals)/len(totals),2) if totals and (teacher or task["show_score"]) else None,
                              passed=sum(v*100 >= maximum*60 for v in totals) if teacher else None))
    return tasks

