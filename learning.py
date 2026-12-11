"""Question types, classroom discussions and PostgreSQL-backed file storage."""
from datetime import datetime, timedelta, timezone
import json
import random
import struct
import zlib
from pathlib import Path

KINDS = {"short", "single", "multiple", "boolean"}
LIMIT = 8 * 1024 * 1024
STUDENTS = {"lin": "林同学", "xu": "许同学", "chen": "陈思远", "wang": "王可欣",
            "zhou": "周子宁", "li": "李明轩", "sun": "孙嘉禾", "wu": "吴雨桐"}

CLASS_NAMES = [
    ["唐予安", "冯一诺", "沈嘉言", "贺知行", "陆书宁", "陶明远"],
    ["方可心", "杨思齐", "邹星然", "苏云帆", "江子墨", "潘宜宁"],
    ["宋昕然", "顾亦航", "罗欣怡", "秦沐阳", "夏思源", "谢知夏"],
]
CLASS_ROSTERS = {
    f"教学{label}班": {f"c{n}{i:02}": name for i, name in enumerate(names, 1)}
    for n, (label, names) in enumerate(zip("一二三", CLASS_NAMES), 1)
}
for roster in CLASS_ROSTERS.values():
    STUDENTS.update(roster)


def migrate(db):
    for stmt in (
        "CREATE TABLE IF NOT EXISTS classes(name TEXT PRIMARY KEY)",
        "CREATE TABLE IF NOT EXISTS students(account TEXT PRIMARY KEY, name TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS files(id BIGSERIAL PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL, content BYTEA NOT NULL)",
        "CREATE TABLE IF NOT EXISTS answer_files(sub BIGINT, question BIGINT, file BIGINT REFERENCES files, PRIMARY KEY(sub,question,file), FOREIGN KEY(sub,question) REFERENCES answers(sub,question))",
        "CREATE TABLE IF NOT EXISTS study(question BIGINT REFERENCES questions, student TEXT REFERENCES students, note TEXT NOT NULL DEFAULT '', favorite BOOLEAN NOT NULL DEFAULT FALSE, PRIMARY KEY(question,student))",
        "CREATE TABLE IF NOT EXISTS messages(id BIGSERIAL PRIMARY KEY, question BIGINT REFERENCES questions, student TEXT REFERENCES students, author TEXT NOT NULL, body TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS samples(name TEXT PRIMARY KEY, task BIGINT REFERENCES tasks)",
    ):
        db.execute(stmt)
    db.execute("CREATE INDEX IF NOT EXISTS messages_thread ON messages(question,student,id)")
    db.execute("""CREATE TABLE IF NOT EXISTS attempts(task BIGINT REFERENCES tasks, student TEXT REFERENCES students,
        started TEXT NOT NULL, expires TEXT, draft TEXT NOT NULL DEFAULT '{}', PRIMARY KEY(task,student))""")
    for table, columns in {
        "messages": {"read_at": "TEXT"},
        "submissions": {"timed_out": "BOOLEAN NOT NULL DEFAULT FALSE"},
        "attempts": {"saved_at": "TEXT"},
        "tasks": {"target_classes": "TEXT", "after_review": "BOOLEAN DEFAULT FALSE", "objective_only": "BOOLEAN DEFAULT FALSE", "category": "TEXT DEFAULT '作业'", "minutes": "INTEGER", "show_key": "BOOLEAN DEFAULT FALSE",
                  "show_analysis": "BOOLEAN DEFAULT FALSE", "show_score": "BOOLEAN DEFAULT TRUE"},
        "questions": {"explanation": "TEXT DEFAULT ''", "reference": "TEXT DEFAULT ''"},
    }.items():
        for column, spec in columns.items():
            db.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {spec}")
    db.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS deadline TEXT")
    for name, spec in {"kind": "TEXT NOT NULL DEFAULT 'short'", "options": "TEXT NOT NULL DEFAULT '[]'",
                       "solution": "TEXT NOT NULL DEFAULT '[]'", "image": "BIGINT REFERENCES files"}.items():
        db.execute(f"ALTER TABLE questions ADD COLUMN IF NOT EXISTS {name} {spec}")
    db.execute("ALTER TABLE students ADD COLUMN IF NOT EXISTS class_name TEXT REFERENCES classes(name)")
    with db.cursor() as cur:
        cur.executemany("INSERT INTO students(account,name) VALUES(%s,%s) ON CONFLICT (account) DO NOTHING", list(STUDENTS.items()))
    if not db.execute("SELECT 1 FROM samples WHERE name='network-basics'").fetchone():
        seed(db)
    for name, roster in CLASS_ROSTERS.items():
        db.execute("INSERT INTO classes(name) VALUES(%s) ON CONFLICT (name) DO NOTHING", (name,))
        with db.cursor() as cur:
            cur.executemany("UPDATE students SET class_name=%s WHERE account=%s AND class_name IS NULL", [(name, a) for a in roster])
    task = db.execute("SELECT task FROM samples WHERE name='network-basics'").fetchone()["task"]
    if not db.execute("SELECT 1 FROM samples WHERE name='three-class-demo'").fetchone():
        seed_classes(db, task)
        db.execute("INSERT INTO samples VALUES('three-class-demo',%s)", (task,))

    seed_task_examples(db)


def seed_task_examples(db):
    examples = [
        ("subnet-practice", "子网划分与地址规划", "作业", None, [
            dict(kind="single", prompt="192.168.8.0/26 的广播地址是什么？", options=["192.168.8.31", "192.168.8.63", "192.168.8.64", "192.168.8.255"], solution=[1], maximum=5, explanation="主机位有 6 位，全部取 1 时末字节为 63。"),
            dict(kind="multiple", prompt="哪些地址可以分配给 192.168.8.64/26 内的主机？", options=["192.168.8.64", "192.168.8.65", "192.168.8.126", "192.168.8.127"], solution=[1, 2], maximum=5, explanation="64 是网络地址，127 是广播地址，65 到 126 可分配。"),
            dict(kind="short", prompt="一个子网要容纳 50 台主机。请选择能满足需求的最长 IPv4 前缀，并说明计算过程。", maximum=10, reference="/26。保留 6 位主机位，可分配 62 个地址。", explanation="5 位只有 30 个可用地址。6 位有 2⁶−2=62 个，前缀长为 32−6=26。")
        ], "为什么计算可用地址时要减去两个？", "在本题的普通 IPv4 子网中，全 0 的主机位表示网络地址，全 1 表示广播地址。"),
        ("switching-exam", "交换与路由基础测验", "考试", 45, [
            dict(kind="single", prompt="交换机转发普通单播以太网帧时，使用哪个字段查转发表？", options=["源 MAC 地址", "目的 MAC 地址", "源端口号", "目的 IP 地址"], solution=[1], maximum=5),
            dict(kind="boolean", prompt="路由器转发 IPv4 数据包时，会将 TTL 减一。", solution=[0], maximum=5),
            dict(kind="short", prompt="主机访问其他网段时，说明首跳以太网帧的目的 MAC 地址和 IP 包的目的地址分别属于谁。", maximum=10, reference="帧发给默认网关的本地接口，IP 包发给最终目的主机。")
        ], "题目中的首跳指哪一段传输？", "指数据从源主机发往它所在链路上的第一台路由器这一段。")
    ]
    accounts = [r["account"] for r in db.execute("SELECT account FROM students ORDER BY account")]
    for offset, (key, title, category, minutes, items, ask, reply) in enumerate(examples):
        if db.execute("SELECT 1 FROM samples WHERE name=%s", (key,)).fetchone():
            continue
        tid = add_task(db, title, items)
        exam = minutes is not None
        db.execute("""UPDATE tasks SET category=%s,minutes=%s,show_key=%s,show_analysis=%s,after_review=%s,
                      objective_only=%s,show_score=TRUE WHERE id=%s""", (category, minutes, not exam, not exam, not exam, exam, tid))
        questions = db.execute("SELECT * FROM questions WHERE task=%s ORDER BY id", (tid,)).fetchall()
        for index, account in enumerate(accounts):
            state = (index + offset) % (5 if exam else 4)
            if state == 0:
                continue  # Assigned, not started.
            start = datetime.now(timezone.utc) - timedelta(minutes=50 if state == 4 else 2)
            expiry = (start + timedelta(minutes=minutes)).isoformat() if exam else None
            draft = {questions[0]["id"]: {"choices": [1]}}
            db.execute("INSERT INTO attempts(task,student,started,expires,draft) VALUES(%s,%s,%s,%s,%s)", (tid, account, start.isoformat(), expiry, json.dumps(draft)))
            if state in (1, 4):
                continue
            sub = db.execute("INSERT INTO submissions(task,student) VALUES(%s,%s) RETURNING id", (tid, account)).fetchone()["id"]
            for q in questions:
                if q["kind"] == "short":
                    data = {"body": q["reference"] if index % 2 else ("需要保留足够的主机位。" if not exam else "以太网帧先发往网关。")}
                else:
                    data = {"choices": json.loads(q["solution"]) if (index + q["id"]) % 3 else [0]}
                record_answer(db, sub, q, data, account)
                if q["kind"] == "short" and state == 3:
                    db.execute("UPDATE answers SET score=%s WHERE sub=%s AND question=%s", (10 if index % 2 else 4, sub, q["id"]))
            if state == 3:
                with db.cursor() as cur:
                    cur.executemany("INSERT INTO messages(question,student,author,body) VALUES(%s,%s,%s,%s)",
                                    [(questions[-1]["id"], account, account, ask), (questions[-1]["id"], account, "teacher", reply)])
        db.execute("INSERT INTO samples VALUES(%s,%s)", (key, tid))


def image_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"): return "image/png"
    if data.startswith(b"\xff\xd8\xff"): return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")): return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP": return "image/webp"
    return "application/octet-stream"


def save_file(db, owner, name, data):
    if not data or len(data) > LIMIT:
        raise ValueError("请选择非空文件，每个文件最大 8 MB。")
    name = Path(name.replace("\\", "/")).name[:180]
    return db.execute("INSERT INTO files(owner,name,mime,content) VALUES(%s,%s,%s,%s) RETURNING id",
                      (owner, name or "附件", image_type(data), data)).fetchone()["id"]


def add_task(db, title, questions, deadline=None, owner="teacher"):
    if not title.strip() or not questions:
        raise ValueError("请填写作业标题并添加题目。")
    tid = db.execute("INSERT INTO tasks(title,deadline) VALUES(%s,%s) RETURNING id", (title.strip(), deadline)).fetchone()["id"]
    for q in questions:
        prompt, image, kind = q.get("prompt", "").strip(), q.get("image"), q.get("kind", "short")
        maximum = q["maximum"]
        if kind not in KINDS or not 1 <= maximum <= 1000 or not (prompt or image):
            raise ValueError("请设置题型、有效分值和文字或图片题干。")
        if image and not db.execute("SELECT 1 FROM files WHERE id=%s AND owner=%s AND mime LIKE 'image/%%'", (image, owner)).fetchone():
            raise ValueError("请选择已上传的 PNG、JPEG、GIF 或 WebP 题图。")
        options = [s.strip() for s in q.get("options", [])]
        solution = q.get("solution", [])
        if kind == "boolean": options = ["正确", "错误"]
        if kind == "short":
            options, solution = [], []
        elif (len(set(options)) != len(options) or len(options) < 2 or "" in options or
              len(set(solution)) != len(solution) or not set(solution) <= set(range(len(options))) or
              (len(solution) < 2 if kind == "multiple" else len(solution) != 1)):
            raise ValueError("请填写至少两个不同的选项，并设置正确答案。多选题至少设置两个正确项。")
        qid = db.execute("INSERT INTO questions(task,prompt,maximum,kind,options,solution,image) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                         (tid, prompt, maximum, kind, json.dumps(options, ensure_ascii=False), json.dumps(sorted(solution)), image)).fetchone()["id"]
        db.execute("UPDATE questions SET explanation=%s,reference=%s WHERE id=%s", (q.get("explanation", "").strip(), q.get("reference", "").strip(), qid))
    return tid


def seed(db):
    # Draw three nodes and two links for the topology-reading question.
    w, h = 320, 92
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            node = any((x - c) ** 2 + (y - 46) ** 2 <= 19 ** 2 for c in (42, 160, 278))
            link = 42 <= x <= 278 and 44 <= y <= 48
            raw.extend((78, 66, 167) if node else (81, 125, 130) if link else (245, 246, 252))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    image = save_file(db, "teacher", "三节点拓扑.png", png)
    tid = add_task(db, "网络基础练习 · 混合题型示例", [
        dict(kind="single", prompt="图中共有几条连接相邻节点的链路？", image=image, options=["1 条", "2 条", "3 条"], solution=[1], maximum=5),
        dict(kind="boolean", prompt="同一台交换机上的两个端口可以划入不同的 VLAN。", solution=[0], maximum=5),
        dict(kind="multiple", prompt="哪些信息属于 IPv4 主机的网络层配置？", options=["IP 地址", "子网掩码", "交换机机箱颜色", "默认网关"], solution=[0, 1, 3], maximum=10),
        dict(kind="short", prompt="两台主机无法互通。请说明你会先检查哪两项配置及原因，可附拓扑图或排查记录。", maximum=10)])
    db.execute("INSERT INTO samples VALUES('network-basics',%s)", (tid,))


def prepare_answer(db, q, value, student):
    data = {"body": value} if isinstance(value, str) else value
    files = list(dict.fromkeys(data.get("files", [])))
    choices = data.get("choices", [])
    score = None
    if q["kind"] == "short":
        body = data.get("body", "").strip()
        if choices or not (body or files):
            raise ValueError("请填写简答内容或上传附件。")
        for fid in files:
            if not db.execute("SELECT 1 FROM files WHERE id=%s AND owner=%s", (fid, student)).fetchone():
                raise ValueError("附件不可用，请重新选择。")
    else:
        options = json.loads(q["options"])
        if (files or not choices or len(set(choices)) != len(choices) or
            not set(choices) <= set(range(len(options))) or (q["kind"] != "multiple" and len(choices) != 1)):
            raise ValueError("请为每道客观题选择有效答案。")
        body = "、".join(options[i] for i in sorted(choices))
        score = q["maximum"] if sorted(choices) == json.loads(q["solution"]) else 0
    return body, score, files


def record_answer(db, sub, q, value, student):
    body, score, files = prepare_answer(db, q, value, student)
    db.execute("INSERT INTO answers VALUES(%s,%s,%s,%s)", (sub, q["id"], body, score))
    with db.cursor() as cur:
        cur.executemany("INSERT INTO answer_files VALUES(%s,%s,%s)", [(sub, q["id"], f) for f in files])


def enrich(db, q, user, teacher=False):
    q["options"] = json.loads(q["options"])
    if teacher:
        q["solution"] = json.loads(q["solution"])
    else:
        del q["solution"]
        row = db.execute("SELECT note,favorite FROM study WHERE student=%s AND question=%s", (user, q["id"])).fetchone()
        q.update(note=row["note"] if row else "", favorite=bool(row and row["favorite"]))
    q["messages"] = [dict(m) for m in db.execute("""SELECT student,author,body FROM messages
        WHERE question=%s AND (%s OR student=%s) ORDER BY id""", (q["id"], teacher, user))]


def seed_classes(db, task):
    rng = random.SystemRandom()
    questions = db.execute("SELECT * FROM questions WHERE task=%s ORDER BY id", (task,)).fetchall()
    explanations = ["先检查 IP 地址和子网掩码，再核对两端的 VLAN 配置。", "先检查接口状态，再测试默认网关是否可达。", "检查是否存在地址冲突，并核对跨网段通信所需的网关。"]
    doubts = ["链路条数和节点数有什么区别？", "不同 VLAN 的主机互通时需要哪些条件？", "默认网关和子网掩码分别起什么作用？", "接口正常后，应该怎样逐步缩小故障范围？"]
    for roster in CLASS_ROSTERS.values():
        accounts = list(roster)
        askers = rng.sample(accounts, 2)
        counts = [0, 1, 1, 2, 2, 3]
        rng.shuffle(counts)
        mistakes = {}
        for account, count in zip(accounts, counts):
            sub_row = db.execute("INSERT INTO submissions(task,student) VALUES(%s,%s) ON CONFLICT (task,student) DO NOTHING RETURNING id", (task, account)).fetchone()
            if not sub_row:
                continue
            correct = rng.sample([q["id"] for q in questions if q["kind"] != "short"], count)
            for q in questions:
                if q["kind"] == "short":
                    value = {"body": rng.choice(explanations)}
                else:
                    choices = json.loads(q["solution"])
                    if q["id"] not in correct:
                        options = list(range(len(json.loads(q["options"]))))
                        alternatives = [[i] for i in options if [i] != choices]
                        choices = rng.choice(alternatives)
                        mistakes.setdefault(account, []).append(q["id"])
                    value = {"choices": choices}
                record_answer(db, sub_row["id"], q, value, account)
            if account in askers:
                i = rng.randrange(len(questions))
                db.execute("INSERT INTO messages(question,student,author,body) VALUES(%s,%s,%s,%s)", (questions[i]["id"], account, account, doubts[i]))
        for account in rng.sample(list(mistakes), min(3, len(mistakes))):
            db.execute("INSERT INTO study(question,student,favorite) VALUES(%s,%s,TRUE) ON CONFLICT (question,student) DO UPDATE SET favorite = TRUE", (rng.choice(mistakes[account]), account))
