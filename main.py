import asyncio
import logging
from contextlib import asynccontextmanager, suppress
import secrets
import hmac
import re
import os
import json
from urllib.parse import quote
from typing import Literal
import learning
from typing import Annotated
from fastapi import FastAPI, Request, Response, HTTPException, Depends
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, Field, StrictInt
import service
import roster

def collect_workspace(demo):
    token = service.demo_context.set(demo)
    try:
        with service.connection() as db:
            service.collect_expired(db)
    finally:
        service.demo_context.reset(token)


async def collect_periodically():
    while True:
        for demo in ([False, True] if demo_ready else [False]):
            try:
                await asyncio.to_thread(collect_workspace, demo)
            except Exception:
                logging.getLogger(__name__).exception("定时收卷失败，将在下一轮重试")
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan(app):
    collector = asyncio.create_task(collect_periodically())
    try:
        yield
    finally:
        collector.cancel()
        with suppress(asyncio.CancelledError):
            await collector


app = FastAPI(title="课程考试管理系统", lifespan=lifespan)
service.initialize()
sessions = {}
# Local classroom demo accounts. Sessions expire when the server stops.
passwords = {"teacher":"teach-demo",**{a:a+"-demo" for a in learning.STUDENTS}}

_demo_token=service.demo_context.set(True)
try:
    try:
        service.initialize()
        demo_ready = True
    except Exception as exc:
        demo_ready = False
        print(f"[warning] Demo database initialization failed ({type(exc).__name__}).")
finally:
    service.demo_context.reset(_demo_token)

@app.middleware("http")
async def select_workspace(request,call_next):
    session=sessions.get(request.cookies.get("session"))
    token=service.demo_context.set(bool(session and session[1]))
    try:
        return await call_next(request)
    finally:
        service.demo_context.reset(token)

def local_access(request):
    return request.client and request.client.host in ("127.0.0.1","::1","testclient") and request.url.hostname in ("localhost","127.0.0.1","::1","course.localhost","testserver")

def sign_in(account,response,demo=False):
    token=secrets.token_urlsafe(32)
    sessions[token]=(account,demo)
    response.set_cookie("session",token,httponly=True,samesite="strict",path="/api")
    return {"ok":True}

class Login(BaseModel):
    role: Literal["teacher","student"] | None = None
    account: str
    password: str

class Question(BaseModel):
    explanation: str = ""
    reference: str = ""
    kind: Literal["short","single","multiple","boolean"] = "short"
    prompt: str = ""
    image: int | None = None
    options: list[str] = []
    solution: list[StrictInt] = []
    maximum: Annotated[StrictInt, Field(gt=0, le=1000)]

class Task(BaseModel):
    target_classes: list[str] | None = None
    category: Literal["作业","考试"] = "作业"
    minutes: Annotated[StrictInt,Field(ge=1,le=10080)] | None = None
    after_review: bool = False
    objective_only: bool = False
    show_key: bool = False
    show_analysis: bool = False
    show_score: bool = True
    deadline: AwareDatetime | None = None
    title: str
    questions: list[Question]

def actor(request: Request):
    user = sessions.get(request.cookies.get("session"))
    if not user:
        raise HTTPException(401, "请先登录。")
    return user[0]

def require_teacher(user=Depends(actor)):
    if not service.is_teacher(user):
        raise HTTPException(403, "仅教师可执行此操作。")
    return user

@app.exception_handler(ValueError)
async def invalid(request, exc):
    return JSONResponse(status_code=400, content={"detail":str(exc)})

@app.get("/api/demo-accounts")
def demo_accounts(request:Request):
    if os.environ.get("COURSE_DEMO_PICKER")!="1" or not local_access(request):return []
    return [dict(account=a,name=service.USERS[a],password=p,role="teacher" if a=="teacher" else "student")
            for a,p in passwords.items()]

@app.post("/api/demo/{role}")
def demo_login(role:Literal["teacher","student"],response:Response):
    if not demo_ready:
        raise HTTPException(503, "演示空间暂时不可用，请使用注册账号登录。")
    return sign_in("teacher" if role=="teacher" else "c103",response,True)

@app.post("/api/login")
def login(data: Login, request:Request,response: Response):
    with service.connection() as db:
        row=db.execute("SELECT * FROM identities WHERE account=%s",(data.account,)).fetchone()
    valid=row and (hmac.compare_digest(row["digest"],roster.password_digest(data.password,row["salt"])) if row["digest"]
                   else local_access(request) and passwords.get(data.account)==data.password)
    if not valid or data.role and data.role!=row["role"]:
        raise HTTPException(401,"身份、账号或密码错误。")
    return sign_in(data.account,response,service.demo_context.get())

class Registration(BaseModel):
    role:Literal["teacher","student"]
    name:str=Field(min_length=1,max_length=64)
    account:str=Field(min_length=3,max_length=64)
    password:str=Field(min_length=8,max_length=128)

@app.post("/api/register")
def register(data:Registration):
    account=data.account.strip()
    name=data.name.strip()
    if not name or not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}",account):
        raise ValueError("填写姓名，账号使用 3 至 64 位字母、数字、点、横线或下划线。")
    salt=secrets.token_bytes(16)
    digest=roster.password_digest(data.password,salt)
    with service.connection() as db:
        if db.execute("SELECT 1 FROM identities WHERE account=%s",(account,)).fetchone():raise ValueError("该账号已存在。")
        db.execute("INSERT INTO identities(account,name,role,salt,digest) VALUES(%s,%s,%s,%s,%s)",(account,name,data.role,salt,digest))
        if data.role=="student":db.execute("INSERT INTO students(account,name) VALUES(%s,%s)",(account,name))
    return {"ok":True}

class ClassName(BaseModel):
    name:str=Field(min_length=1,max_length=80)

@app.post("/api/classes")
def create_class(data:ClassName,user=Depends(require_teacher)):
    name=data.name.strip()
    if not name:raise ValueError("请填写班级名称。")
    with service.connection() as db:
        if db.execute("SELECT 1 FROM classrooms WHERE owner=%s AND name=%s",(user,name)).fetchone():
            raise ValueError("你已创建同名班级。")
        service.classroom(db,user,name)
    return {"ok":True}

class Invitation(BaseModel):
    invite:str=Field(min_length=1,max_length=64)

@app.post("/api/classes/join")
def join_class(data:Invitation,user=Depends(actor)):
    if service.is_teacher(user):raise HTTPException(403,"请使用学生账号。")
    with service.connection() as db:
        row=db.execute("SELECT * FROM classrooms WHERE invite=%s",(data.invite.strip().upper(),)).fetchone()
        if not row:raise ValueError("邀请码无效。")
        db.execute("INSERT INTO memberships VALUES(%s,%s) ON CONFLICT (classroom,student) DO NOTHING",(row["id"],user))
    return {"ok":True}

@app.post("/api/logout")
def logout(request: Request, response: Response):
    sessions.pop(request.cookies.get("session"),None)
    response.delete_cookie("session",path="/api")
    return {"ok":True}

@app.get("/api/dashboard")
def dashboard(user=Depends(actor)):
    teacher=service.is_teacher(user)
    with service.connection() as db:
        profile=db.execute("SELECT name FROM identities WHERE account=%s",(user,)).fetchone()
        rows=db.execute("""SELECT s.account,s.name,c.name AS grp FROM students s JOIN memberships m ON m.student=s.account
            JOIN classrooms c ON c.id=m.classroom WHERE c.owner=%s ORDER BY s.account""",(user,)).fetchall() if teacher else []
        classes=[dict(r) for r in db.execute("""SELECT c.id,c.name,c.invite,COUNT(m.student) AS count FROM classrooms c
            LEFT JOIN memberships m ON m.classroom=c.id WHERE c.owner=%s GROUP BY c.id ORDER BY c.name""",(user,))] if teacher else [
            dict(r) for r in db.execute("""SELECT c.id,c.name,i.name AS teacher FROM classrooms c JOIN identities i ON i.account=c.owner
            JOIN memberships m ON m.classroom=c.id WHERE m.student=%s ORDER BY c.name""",(user,))]
        drafts=[dict(id=r["id"],version=r["version"],**json.loads(r["payload"])) for r in db.execute("SELECT * FROM teacher_drafts WHERE owner=%s ORDER BY created_at DESC",(user,))] if teacher else []
    memberships={}
    for row in rows:
        memberships.setdefault(row["account"],[]).append(row["grp"])
    return dict(memberships=memberships,name=profile["name"],teacher=teacher,demo=service.demo_context.get(),classes=classes,drafts=drafts,
                students={r["account"]:r["name"] for r in rows},groups={r["account"]:r["grp"] for r in rows},tasks=service.dashboard(user))

@app.get("/api/students/template")
def student_template(user=Depends(require_teacher)):
    return Response(roster.template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":"attachment; filename=students-template.xlsx"})

@app.post("/api/students/import")
async def import_students(request:Request,user=Depends(require_teacher)):
    if service.demo_context.get():raise ValueError("请使用正式教师账号导入名单。")
    content=bytearray()
    async for chunk in request.stream():
        if len(content)+len(chunk)>4*1024*1024:
            raise HTTPException(413,"文件超过 4 MB，请分批导入。")
        content.extend(chunk)
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(roster.import_sheet,content,user)

class PublishTask(Task):
    target_classes: Annotated[list[str],Field(min_length=1)]
    draft_id: str | None = None
    draft_version: int = 0

class TeacherDraft(BaseModel):
    version: Annotated[int,Field(ge=0)] = 0
    task: Task

@app.post("/api/teacher-drafts/{draft_id}")
def save_teacher_draft(draft_id:str, data:TeacherDraft, user=Depends(require_teacher)):
    return service.save_teacher_draft(draft_id,data.version,data.task.model_dump(mode="json"),owner=user)

@app.post("/api/tasks")
def publish(task: PublishTask, user=Depends(require_teacher)):
    return service.publish(task.title, [q.model_dump() for q in task.questions],owner=user,**task.model_dump(exclude={"title","questions"}))

class Answer(BaseModel):
    choices: list[StrictInt] = []
    body: str = ""
    files: list[StrictInt] = []

def student_actor(user=Depends(actor)):
    if service.is_teacher(user): raise HTTPException(403,"请使用学生账号。")
    return user

@app.get("/api/inbox")
def inbox(user=Depends(student_actor)):
    with service.connection() as db:
        return [dict(row) for row in db.execute(f"""
            SELECT m.id, m.body, m.read_at, t.id AS task, t.title,
                   (SELECT COUNT(*) FROM questions WHERE task=t.id AND id<=q.id) AS number
            FROM messages m JOIN questions q ON q.id=m.question JOIN tasks t ON t.id=q.task
            WHERE m.student=%s AND m.author='teacher' AND t.id IN ({service.VISIBLE_TASKS}) ORDER BY m.id DESC
        """,(user,user))]

@app.post("/api/inbox/{message}/read")
def read_reply(message:int,user=Depends(student_actor)):
    with service.connection() as db:
        updated=db.execute("""UPDATE messages SET read_at=COALESCE(read_at,CURRENT_TIMESTAMP::text)
                              WHERE id=%s AND student=%s AND author='teacher'""",(message,user))
        if not updated.rowcount:
            raise HTTPException(404,"回复不存在。")
    return {"ok":True}

@app.post("/api/tasks/{task}/start")
def start(task:int,user=Depends(student_actor)):
    return service.save_attempt(task,user)

@app.post("/api/tasks/{task}/draft")
def draft(task:int,data:dict[int,Answer],user=Depends(student_actor)):
    return service.save_attempt(task,user,{k:v.model_dump() for k,v in data.items()})

@app.post("/api/tasks/{task}/submit")
def submit(task: int, answers: dict[int,str | Answer], user=Depends(actor)):
    if service.is_teacher(user):
        raise HTTPException(403,"请使用学生账号提交。")
    return service.submit(task,user,{k:v if isinstance(v,str) else v.model_dump() for k,v in answers.items()})

@app.post("/api/submissions/{sub}/grade")
def grade(sub: int, scores: dict[int,StrictInt], user=Depends(require_teacher)):
    service.grade(sub,scores,owner=user)
    return {"ok":True}

@app.post("/api/files")
async def upload(request: Request, name: str, user=Depends(actor)):
    data = bytearray()
    async for block in request.stream():
        if len(data)+len(block)>learning.LIMIT:
            raise HTTPException(413,"每个文件最大 8 MB。")
        data.extend(block)
    with service.connection() as db:
        fid = learning.save_file(db,user,name,bytes(data))
    return {"id":fid,"name":name}

@app.get("/api/files/{fid}")
def download(fid: int, user=Depends(actor)):
    with service.connection() as db:
        row = db.execute(f"""SELECT * FROM files f WHERE id=%s AND (owner=%s OR
            EXISTS(SELECT 1 FROM questions WHERE image=f.id AND task IN ({service.VISIBLE_TASKS})) OR
            EXISTS(SELECT 1 FROM answer_files a JOIN submissions s ON s.id=a.sub JOIN tasks t ON t.id=s.task WHERE a.file=f.id AND t.owner=%s))""",(fid,user,user,user)).fetchone()
    if not row: raise HTTPException(404,"文件不可用。")
    mode = "inline" if row["mime"].startswith("image/") else "attachment"
    return Response(bytes(row["content"]),media_type=row["mime"],headers={
        "Content-Disposition":mode+"; filename*=UTF-8''"+quote(row["name"],safe=""),
        "X-Content-Type-Options":"nosniff","Cache-Control":"private, no-store"})

class Study(BaseModel):
    note: str | None = Field(default=None,max_length=10000)
    favorite: bool | None = None

def check_question(db,q,student):
    if not db.execute(f"SELECT 1 FROM questions WHERE id=%s AND task IN ({service.VISIBLE_TASKS})",(q,student)).fetchone():
        raise HTTPException(404,"题目不存在。")

@app.post("/api/questions/{q}/study")
def study(q: int, data: Study, user=Depends(actor)):
    if service.is_teacher(user): raise HTTPException(403,"请使用学生账号。")
    with service.connection() as db:
        check_question(db,q,user)
        db.execute("""INSERT INTO study(question,student,note,favorite) VALUES(%s,%s,COALESCE(%s,''),COALESCE(%s,FALSE))
            ON CONFLICT (question,student) DO UPDATE SET note=COALESCE(%s,study.note),favorite=COALESCE(%s,study.favorite)""",
            (q,user,data.note,data.favorite,data.note,data.favorite))
    return {"ok":True}

@app.post("/api/questions/{q}/retry")
def retry_question(q:int, data:Answer, user=Depends(student_actor)):
    with service.connection() as db:
        check_question(db,q,user)
        row=db.execute("""SELECT q.*, t.after_review,t.show_key,t.show_analysis,t.show_score,t.objective_only, s.id AS submission FROM questions q
            JOIN study b ON b.question=q.id AND b.student=%s AND b.favorite = TRUE
            JOIN tasks t ON t.id=q.task
            LEFT JOIN submissions s ON s.task=t.id AND s.student=b.student
            WHERE q.id=%s""",(user,q)).fetchone()
        if not row: raise HTTPException(404,"此题不在你的错题本中。")
        if not row["submission"]: raise ValueError("提交原任务后即可重做。")
        reviewed = not db.execute("SELECT 1 FROM answers WHERE sub=%s AND score IS NULL",(row["submission"],)).fetchone()
        feedback = service.feedback_rules(row, True, reviewed)
        if not feedback["released"]:
            raise ValueError("原任务批阅完成后即可重做。")
        solution=json.loads(row["solution"])
        correct=None
        if row["kind"]=="short":
            if not data.body.strip(): raise ValueError("请先填写本题答案。")
        else:
            choices=set(data.choices)
            if (not choices or len(choices)!=len(data.choices) or
                not choices<=set(range(len(json.loads(row["options"])))) or
                (row["kind"]!="multiple" and len(choices)!=1)):
                raise ValueError("请选择有效选项。")
            correct=choices==set(solution)
        result = {"correct": correct if feedback["show_key"] else None}
        if feedback["show_key"]:
            result.update(solution=solution, reference=row["reference"])
        if feedback["show_analysis"]:
            result["explanation"] = row["explanation"]
        return result

class Message(BaseModel):
    body: str = Field(max_length=5000)
    student: str | None = None

@app.post("/api/questions/{q}/messages")
def message(q: int, data: Message, user=Depends(actor)):
    teacher=service.is_teacher(user)
    student = data.student if teacher else user
    body = data.body.strip()
    if not body: raise ValueError("请输入答疑内容。")
    with service.connection() as db:
        if teacher and not db.execute("SELECT 1 FROM questions q JOIN tasks t ON t.id=q.task WHERE q.id=%s AND t.owner=%s",(q,user)).fetchone():raise HTTPException(404,"题目不存在。")
        check_question(db,q,student)
        if not db.execute("SELECT 1 FROM students WHERE account=%s",(student,)).fetchone():
            raise ValueError("请选择学生。")
        db.execute("INSERT INTO messages(question,student,author,body) VALUES(%s,%s,%s,%s)",(q,student,"teacher" if teacher else user,body))
    return {"ok":True}
