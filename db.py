# -*- coding: utf-8 -*-
"""
数据层：SQLite + 线程锁。
纯 Python 3 标准库，兼容 Python 3.8（银河麒麟 V10 自带版本）。
"""
import os
import json
import time
import uuid
import sqlite3
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("COLLAB_DATA_DIR", os.path.join(BASE_DIR, "data"))
DB_PATH = os.path.join(DATA_DIR, "collab.db")

# 每个文档最多保留的历史快照条数（防膨胀）
MAX_HISTORY_PER_DOC = 200

_lock = threading.Lock()
_conn = None


def now():
    return time.time()


def _connect():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db():
    global _conn
    os.makedirs(DATA_DIR, exist_ok=True)
    _conn = _connect()
    with _lock:
        _conn.execute(
            """
            CREATE TABLE IF NOT EXISTS docs (
                id          TEXT PRIMARY KEY,
                title       TEXT NOT NULL,
                kind        TEXT NOT NULL,
                content     TEXT NOT NULL,
                version     INTEGER NOT NULL DEFAULT 1,
                locked      INTEGER NOT NULL DEFAULT 0,
                creator_ip  TEXT,
                created_at  REAL,
                updated_at  REAL
            )
            """
        )
        _conn.execute(
            """
            CREATE TABLE IF NOT EXISTS history (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id      TEXT NOT NULL,
                op          TEXT,
                summary     TEXT,
                snapshot    TEXT,
                editor_ip   TEXT,
                created_at  REAL
            )
            """
        )
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_hist_doc ON history(doc_id);")
        _conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id             TEXT PRIMARY KEY,
                title          TEXT NOT NULL,
                detail         TEXT,
                assignee       TEXT,
                status         TEXT NOT NULL DEFAULT 'active',
                linked_doc_id  TEXT,
                creator_ip     TEXT,
                created_at     REAL,
                updated_at     REAL,
                done_by        TEXT,
                done_at        REAL
            )
            """
        )
        # 旧库兼容：补齐缺失列
        cols = [r[1] for r in _conn.execute("PRAGMA table_info(tasks)").fetchall()]
        if "linked_doc_id" not in cols:
            _conn.execute("ALTER TABLE tasks ADD COLUMN linked_doc_id TEXT")
        if "creator_uid" not in cols:
            _conn.execute("ALTER TABLE tasks ADD COLUMN creator_uid TEXT")
        if "done_by_uid" not in cols:
            _conn.execute("ALTER TABLE tasks ADD COLUMN done_by_uid TEXT")
        hist_cols = [r[1] for r in _conn.execute("PRAGMA table_info(history)").fetchall()]
        if "editor_name" not in hist_cols:
            _conn.execute("ALTER TABLE history ADD COLUMN editor_name TEXT")
        _conn.commit()


def _default_content(kind):
    if kind == "doc":
        return {"blocks": [{"type": "p", "text": "", "fmt": {}}]}
    return {"cells": {}, "rows": 20, "cols": 8}


def _row_to_doc(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "title": row["title"],
        "kind": row["kind"],
        "content": json.loads(row["content"]) if row["content"] else {},
        "version": row["version"],
        "locked": bool(row["locked"]),
        "creator_ip": row["creator_ip"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_doc(title, kind, ip):
    doc_id = uuid.uuid4().hex[:12]
    ts = now()
    content = _default_content(kind)
    with _lock:
        _conn.execute(
            "INSERT INTO docs(id,title,kind,content,version,locked,creator_ip,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (doc_id, title, kind, json.dumps(content, ensure_ascii=False), 1, 0, ip, ts, ts),
        )
        _conn.commit()
    return get_doc(doc_id)


def get_doc(doc_id):
    with _lock:
        row = _conn.execute("SELECT * FROM docs WHERE id=?", (doc_id,)).fetchone()
    return _row_to_doc(row)


def list_docs():
    with _lock:
        rows = _conn.execute("SELECT * FROM docs ORDER BY updated_at DESC").fetchall()
    return [_row_to_doc(r) for r in rows]


def update_meta(doc_id, title=None, locked=None):
    doc = get_doc(doc_id)
    if not doc:
        return None
    with _lock:
        if title is not None:
            _conn.execute("UPDATE docs SET title=? WHERE id=?", (title, doc_id))
        if locked is not None:
            _conn.execute("UPDATE docs SET locked=? WHERE id=?", (1 if locked else 0, doc_id))
        _conn.execute("UPDATE docs SET updated_at=? WHERE id=?", (now(), doc_id))
        _conn.commit()
    return get_doc(doc_id)


def delete_doc(doc_id):
    with _lock:
        _conn.execute("DELETE FROM docs WHERE id=?", (doc_id,))
        _conn.execute("DELETE FROM history WHERE doc_id=?", (doc_id,))
        _conn.commit()


def save_content(doc_id, content, base_version, ip, op="edit", summary="", editor_name=""):
    """
    乐观锁保存。返回 (doc, conflict:bool)。
    成功后 version+1，并写入一条历史快照。
    """
    doc = get_doc(doc_id)
    if not doc:
        return None, False
    if base_version != doc["version"]:
        return doc, True
    ts = now()
    new_version = doc["version"] + 1
    snapshot = json.dumps(doc["content"], ensure_ascii=False)
    with _lock:
        _conn.execute(
            "UPDATE docs SET content=?, version=?, updated_at=? WHERE id=?",
            (json.dumps(content, ensure_ascii=False), new_version, ts, doc_id),
        )
        _conn.execute(
            "INSERT INTO history(doc_id,op,summary,snapshot,editor_ip,editor_name,created_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (doc_id, op, summary, snapshot, ip, editor_name or "", ts),
        )
        # 清理过旧历史，防膨胀
        _conn.execute(
            "DELETE FROM history WHERE doc_id=? AND id NOT IN "
            "(SELECT id FROM history WHERE doc_id=? ORDER BY id DESC LIMIT ?)",
            (doc_id, doc_id, MAX_HISTORY_PER_DOC),
        )
        _conn.commit()
    return get_doc(doc_id), False


def list_history(doc_id):
    with _lock:
        rows = _conn.execute(
            "SELECT * FROM history WHERE doc_id=? ORDER BY id DESC LIMIT ?",
            (doc_id, MAX_HISTORY_PER_DOC),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "doc_id": r["doc_id"],
            "op": r["op"],
            "summary": r["summary"],
            "snapshot": json.loads(r["snapshot"]) if r["snapshot"] else {},
            "editor_ip": r["editor_ip"],
            "editor_name": r["editor_name"] or "",
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def get_history(hist_id):
    with _lock:
        row = _conn.execute("SELECT * FROM history WHERE id=?", (hist_id,)).fetchone()
    if not row:
        return None
    return {
        "id": row["id"],
        "doc_id": row["doc_id"],
        "op": row["op"],
        "summary": row["summary"],
        "snapshot": json.loads(row["snapshot"]) if row["snapshot"] else {},
        "editor_ip": row["editor_ip"],
        "editor_name": row["editor_name"] or "",
        "created_at": row["created_at"],
    }


def restore_history(doc_id, hist_id, ip, editor_name=""):
    """把历史快照恢复为当前内容（再存一条历史，便于回退）。"""
    doc = get_doc(doc_id)
    hist = get_history(hist_id)
    if not doc or not hist or hist["doc_id"] != doc_id:
        return None, False
    return save_content(
        doc_id, hist["snapshot"], doc["version"], ip,
        op="restore", summary="恢复到历史版本 #%d" % hist_id,
        editor_name=editor_name,
    )


def backup_all(backup_dir):
    """把当前数据库复制一份到备份目录（自动备份用）。"""
    os.makedirs(backup_dir, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    target = os.path.join(backup_dir, "collab-%s.db" % ts)
    with _lock:
        with _conn:
            _conn.execute("BEGIN")
            bak = sqlite3.connect(target)
            _conn.backup(bak)
            bak.close()
    return target


# --------------------------------------------------------------------------
# 协同任务
# --------------------------------------------------------------------------
def _row_to_task(r):
    return {
        "id": r["id"],
        "title": r["title"],
        "detail": r["detail"] or "",
        "assignee": r["assignee"] or "",
        "status": r["status"],
        "linked_doc_id": r["linked_doc_id"] or "",
        "creator_ip": r["creator_ip"],
        "creator_uid": r["creator_uid"] or "",
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
        "done_by": r["done_by"],
        "done_by_uid": r["done_by_uid"] or "",
        "done_at": r["done_at"],
    }


def create_task(title, detail, assignee, linked_doc_id, ip, uid="", name=""):
    task_id = uuid.uuid4().hex[:12]
    ts = now()
    with _lock:
        _conn.execute(
            "INSERT INTO tasks(id,title,detail,assignee,linked_doc_id,status,creator_ip,creator_uid,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (task_id, title, detail, assignee, linked_doc_id or "", "active", ip, uid or "", ts, ts),
        )
        _conn.commit()
    return get_task(task_id)


def get_task(task_id):
    with _lock:
        r = _conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    return _row_to_task(r) if r else None


def list_tasks():
    with _lock:
        rows = _conn.execute("SELECT * FROM tasks ORDER BY status ASC, created_at ASC").fetchall()
    return [_row_to_task(r) for r in rows]


def update_task(task_id, fields, ip, uid="", name=""):
    task = get_task(task_id)
    if not task:
        return None
    ts = now()
    status = fields.get("status", task["status"])
    done_by = task["done_by"]
    done_by_uid = task["done_by_uid"]
    done_at = task["done_at"]
    if status == "done" and task["status"] != "done":
        done_by = name or task["done_by"]
        done_by_uid = uid
        done_at = ts
    elif status == "active":
        done_by = None
        done_by_uid = None
        done_at = None
    with _lock:
        _conn.execute(
            "UPDATE tasks SET title=?,detail=?,assignee=?,linked_doc_id=?,status=?,updated_at=?,done_by=?,done_by_uid=?,done_at=? WHERE id=?",
            (
                fields.get("title", task["title"]),
                fields.get("detail", task["detail"]),
                fields.get("assignee", task["assignee"]),
                fields.get("linked_doc_id", task["linked_doc_id"]),
                status, ts, done_by, done_by_uid, done_at, task_id,
            ),
        )
        _conn.commit()
    return get_task(task_id)


def delete_task(task_id):
    with _lock:
        _conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        _conn.commit()
