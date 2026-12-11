"""Isolated workflow regression tests. No server starts and no external database is opened."""
import asyncio
import json
import os
import sqlite3
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import service

with patch.object(service, "initialize"):
    import main


class MemoryDatabase:
    """Adapt the PostgreSQL dialect used by the workflows to an in-memory fixture."""
    def __init__(self):
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            CREATE TABLE tasks(id INTEGER PRIMARY KEY, title,deadline,owner,category,minutes,show_key,show_analysis,
                               show_score,after_review,objective_only,target_classes);
            CREATE TABLE questions(id INTEGER PRIMARY KEY,task,prompt,maximum,kind,options,solution,image,explanation,reference);
            CREATE TABLE attempts(task,student,started,expires,draft DEFAULT '{}',saved_at,PRIMARY KEY(task,student));
            CREATE TABLE submissions(id INTEGER PRIMARY KEY,task,student,timed_out DEFAULT FALSE,UNIQUE(task,student));
            CREATE TABLE answers(sub,question,body,score,PRIMARY KEY(sub,question));
            CREATE TABLE files(id INTEGER PRIMARY KEY,name,owner);
            CREATE TABLE answer_files(sub,question,file);
            CREATE TABLE identities(account,role);
            CREATE TABLE students(account,name);
            CREATE TABLE classrooms(id,owner,name);
            CREATE TABLE memberships(classroom,student);
            CREATE TABLE study(question,student,note,favorite);
            CREATE TABLE messages(id,question,student,author,body);
            CREATE TABLE teacher_drafts(id PRIMARY KEY,version,payload,owner);
            INSERT INTO classrooms VALUES(1,'T','A');
            INSERT INTO students VALUES('S','Student');
            INSERT INTO identities VALUES('T','teacher');
            INSERT INTO memberships VALUES(1,'S');
            INSERT INTO files VALUES(11,'sample.txt','S');
        """)

    def translate(self, sql):
        return (sql.replace("%s", "?").replace("::timestamptz", "").replace("::text", "")
                .replace("::jsonb", "").replace("jsonb_array_elements_text", "json_each")
                .replace(" FOR UPDATE OF a SKIP LOCKED", "").replace(" FOR UPDATE", "")
                .replace("now()", "strftime('%Y-%m-%dT%H:%M:%f+00:00','now')"))

    def execute(self, sql, args=()):
        return self.conn.execute(self.translate(sql), args)

    @contextmanager
    def cursor(self):
        yield self

    def executemany(self, sql, rows):
        return self.conn.executemany(self.translate(sql), rows)

    @contextmanager
    def connection(self):
        with self.conn:
            yield self


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDatabase()
        self.addCleanup(self.db.conn.close)
        conn_patch = patch.object(service, "connection", self.db.connection)
        conn_patch.start()
        self.addCleanup(conn_patch.stop)

    def publish(self, **settings):
        questions = [
            main.Question(kind="single", prompt="Choice", maximum=4, options=["A","B"], solution=[1], explanation="Choice explanation"),
            main.Question(kind="short", prompt="Text", maximum=6, reference="Example", explanation="Short explanation"),
        ]
        payload = main.PublishTask(title="Sample", category="考试", minutes=1, target_classes=["A"], questions=questions, **settings)
        return main.publish(payload, user="T")

    def start_and_save(self, task):
        service.save_attempt(task, "S")
        service.save_attempt(task, "S", {1: {"choices":[1]}, 2: {"body":"Response", "files":[11]}})

    def retry(self):
        return main.retry_question(1, main.Answer(choices=[1]), user="S")

    def detail(self):
        return service.dashboard("S")[0]

    def submit_for_review(self, task):
        self.start_and_save(task)
        self.db.execute("INSERT INTO study VALUES(1,'S','',1)")
        return service.submit(task, "S", {1:{"choices":[1]},2:{"body":"Response"}})

    def test_after_review_releases_same_key_and_analysis(self):
        task = self.publish(after_review=True, show_key=True, show_analysis=True)
        sub = self.submit_for_review(task)
        before = self.detail()
        self.assertNotIn("solution", before["questions"][0])
        self.assertNotIn("explanation", before["questions"][0])
        self.assertIsNone(before["submissions"][0]["answers"][0]["score"])
        with self.assertRaises(ValueError):
            self.retry()
        service.grade(sub,{1:4,2:5},owner="T")
        after = self.detail()
        result = self.retry()
        self.assertEqual(after["questions"][0]["solution"], result["solution"])
        self.assertEqual(after["questions"][0]["explanation"], result["explanation"])
        self.assertIs(result["correct"], True)
        self.assertEqual(after["submissions"][0]["total"], 9)

    def test_objective_only_hides_subjective_and_retry_feedback(self):
        sub = self.submit_for_review(self.publish(objective_only=True))
        service.grade(sub,{1:4,2:5},owner="T")
        detail = self.detail()
        self.assertEqual([a["score"] for a in detail["submissions"][0]["answers"]], [4,None])
        self.assertIsNone(detail["submissions"][0]["total"])
        self.assertEqual(detail["progress"]["comparison"]["maximum"],4)
        self.assertEqual(self.retry(), {"correct":None})
        self.assertNotIn("reference", detail["questions"][1])

    def expire(self):
        past = (datetime.now(timezone.utc)-timedelta(minutes=2)).isoformat()
        self.db.execute("UPDATE attempts SET expires=?", (past,))

    def test_timeout_uses_latest_saved_draft_once(self):
        task = self.publish()
        self.start_and_save(task)
        service.save_attempt(task, "S", {2:{"body":"Latest", "files":[11]}})
        self.expire()
        main.collect_workspace(False)
        main.collect_workspace(False)
        submission, = service.dashboard("T")[0]["submissions"]
        self.assertTrue(submission["timed_out"])
        blank, written = submission["answers"]
        self.assertEqual((blank["body"],blank["score"]),("",0))
        self.assertEqual((written["body"],written["score"]),("Latest",None))
        self.assertEqual(written["files"],[{"id":11,"name":"sample.txt"}])
        self.assertTrue(self.detail()["submissions"][0]["timed_out"])

    def test_never_saved_and_manually_submitted(self):
        task = self.publish()
        service.save_attempt(task, "S")
        self.expire()
        main.collect_workspace(False)
        self.assertEqual(service.dashboard("T")[0]["submissions"],[])
        self.db.execute("UPDATE attempts SET expires=NULL")
        service.submit(task,"S",{1:{"choices":[1]},2:{"body":"Manual"}})
        self.expire()
        main.collect_workspace(False)
        sub, = service.dashboard("T")[0]["submissions"]
        self.assertFalse(sub["timed_out"])

    def test_draft_round_trip_preserves_teacher_settings(self):
        config=main.Task(title="Draft",questions=[],objective_only=True,after_review=True)
        main.save_teacher_draft("D",main.TeacherDraft(version=0,task=config),user="T")
        stored=json.loads(self.db.execute("SELECT payload FROM teacher_drafts").fetchone()["payload"])
        self.assertTrue(stored["after_review"])
        self.assertTrue(stored["objective_only"])

    @unittest.skipUnless(os.getenv("COURSE_TEST_REAL_TIMER") == "1", "optional one-minute timer")
    def test_real_minute_without_dashboard_or_client(self):
        task = self.publish()
        self.start_and_save(task)

        async def wait_for_collection():
            with patch.object(main, "demo_ready", False):
                async with main.lifespan(main.app):
                    # No dashboard, submit, or browser requests while the timer runs.
                    await asyncio.sleep(77)

        asyncio.run(wait_for_collection())
        rows = self.db.execute("SELECT timed_out FROM submissions").fetchall()
        self.assertEqual([r["timed_out"] for r in rows], [True])
