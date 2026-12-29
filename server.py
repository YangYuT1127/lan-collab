# -*- coding: utf-8 -*-
"""
局域网在线协同编辑服务（Excel 表格 + Word 文档）。
纯 Python 3 标准库，无互联网、无第三方依赖，兼容银河麒麟 V10（ARM64 / LoongArch64 / x86）。

启动：python3 server.py   （或 ./start.sh）
访问：http://<本机IP>:8787
"""
import os
import re
import json
import base64
import socket
import threading
import time
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote

import db
import io_export

HOST = os.environ.get("COLLAB_HOST", "0.0.0.0")
PORT = int(os.environ.get("COLLAB_PORT", "8787"))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
BACKUP_DIR = os.path.join(db.DATA_DIR, "backup")
HEARTBEAT_TTL = 60          # 在线状态超时秒数
BACKUP_INTERVAL = 30 * 60    # 自动备份间隔秒数
MAX_UPLOAD = 10 * 1024 * 1024

# 在线用户：ip -> {"name": str, "uid": str, "last_seen": float}
_online = {}
_online_lock = threading.Lock()


def client_ip(handler):
    return handler.client_address[0]


def touch_online(ip, name="", uid=""):
    with _online_lock:
        prev = _online.get(ip, {})
        _online[ip] = {
            "name": name or prev.get("name", ""),
            "uid": uid or prev.get("uid", ""),
            "last_seen": time.time(),
        }


def snapshot_online():
    now = time.time()
    with _online_lock:
        stale = [ip for ip, v in _online.items() if now - v["last_seen"] > HEARTBEAT_TTL]
        for ip in stale:
            _online.pop(ip, None)
        return [{"uid": v["uid"], "name": v["name"]} for v in _online.values()]


def backup_loop():
    while True:
        try:
            db.backup_all(BACKUP_DIR)
        except Exception as e:  # noqa
            print("[backup] 失败：%s" % e)
        time.sleep(BACKUP_INTERVAL)


def lan_addresses():
    """列出本机非回环 IPv4 地址，便于打印访问入口。"""
    addrs = []
    try:
        host = socket.gethostname()
        for info in socket.getaddrinfo(host, None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                addrs.append(ip)
    except Exception:
        pass
    if not addrs:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            addrs.append(s.getsockname()[0])
            s.close()
        except Exception:
            addrs.append("127.0.0.1")
    return sorted(set(addrs))


class Handler(BaseHTTPRequestHandler):
    server_version = "LanCollab/1.0"

    # ---------- 基础工具 ----------
    def _send(self, status, body, headers=None):
        headers = dict(headers or {})
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers.setdefault("Content-Type", "application/json; charset=utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
            headers.setdefault("Content-Type", "text/plain; charset=utf-8")
        else:
            headers.setdefault("Content-Type", "application/octet-stream")
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _json(self, obj, status=200):
        self._send(status, obj)

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_UPLOAD:
            return None
        raw = self.rfile.read(length)
        ctype = self.headers.get("Content-Type", "")
        if "application/json" in ctype:
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                return {}
        return {"_raw": raw}

    def log_message(self, fmt, *args):
        print("[%s] %s" % (self.address_string(), fmt % args))

    # ---------- 路由 ----------
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/docs":
            return self._json({"docs": db.list_docs()})
        if path == "/api/tasks":
            tasks = db.list_tasks()
            docs = {d["id"]: d for d in db.list_docs()}
            for t in tasks:
                d = docs.get(t.get("linked_doc_id"))
                if d:
                    t["doc_title"] = d["title"]
                    t["doc_kind"] = d["kind"]
            return self._json({"tasks": tasks})
        if path == "/api/online":
            touch_online(client_ip(self))
            return self._json({"online": snapshot_online()})
        m = re.match(r"^/api/docs/([^/]+)/history$", path)
        if m:
            return self._json({"history": db.list_history(m.group(1))})
        m = re.match(r"^/api/docs/([^/]+)$", path)
        if m:
            doc = db.get_doc(m.group(1))
            return self._json(doc if doc else {"error": "not found"}, 200 if doc else 404)
        m = re.match(r"^/api/docs/([^/]+)/export$", path)
        if m:
            return self._export(m.group(1), qs.get("fmt", [""])[0])

        # 静态资源
        if path == "/" or path == "/index.html":
            return self._static("index.html")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._read_body()
        if body is None:
            return self._json({"error": "upload too large"}, 413)
        ip = client_ip(self)
        touch_online(ip, body.get("name", ""), body.get("uid", ""))

        if path == "/api/docs":
            kind = body.get("kind", "sheet")
            if kind not in ("sheet", "doc"):
                return self._json({"error": "bad kind"}, 400)
            title = body.get("title") or ("未命名表格" if kind == "sheet" else "未命名文档")
            doc = db.create_doc(title, kind, ip)
            return self._json(doc, 201)
        if path == "/api/heartbeat":
            touch_online(ip, body.get("name", ""))
            return self._json({"online": snapshot_online()})
        if path == "/api/tasks":
            title = (body.get("title") or "").strip()
            if not title:
                return self._json({"error": "任务标题不能为空"}, 400)
            task = db.create_task(
                title, body.get("detail", ""), body.get("assignee", ""),
                body.get("linked_doc_id", ""), ip,
                uid=body.get("uid", ""), name=body.get("name", ""),
            )
            return self._json(task, 201)
        m = re.match(r"^/api/tasks/([^/]+)$", path)
        if m:
            cur = db.get_task(m.group(1))
            if not cur:
                return self._json({"error": "not found"}, 404)
            if "status" in body and cur["creator_uid"] and cur["creator_uid"] != body.get("uid", ""):
                return self._json({"error": "只有发布者可以修改任务状态"}, 403)
            task = db.update_task(
                m.group(1), body, ip,
                uid=body.get("uid", ""), name=body.get("name", ""),
            )
            return self._json(task if task else {"error": "not found"}, 200 if task else 404)

        m = re.match(r"^/api/docs/([^/]+)/save$", path)
        if m:
            return self._save(m.group(1), body, ip)
        m = re.match(r"^/api/docs/([^/]+)/meta$", path)
        if m:
            doc = db.update_meta(m.group(1), body.get("title"), body.get("locked"))
            return self._json(doc if doc else {"error": "not found"}, 200 if doc else 404)
        m = re.match(r"^/api/docs/([^/]+)/restore$", path)
        if m:
            doc, conflict = db.restore_history(
                m.group(1), int(body.get("history_id")), ip,
                editor_name=body.get("name", ""),
            )
            if not doc:
                return self._json({"error": "not found"}, 404)
            return self._json({"doc": doc, "conflict": conflict})
        m = re.match(r"^/api/docs/([^/]+)/import$", path)
        if m:
            return self._import(m.group(1), body, ip)
        m = re.match(r"^/api/backup$", path)
        if m:
            target = db.backup_all(BACKUP_DIR)
            return self._json({"backup": target})
        self._json({"error": "not found"}, 404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        m = re.match(r"^/api/docs/([^/]+)$", parsed.path)
        if m:
            db.delete_doc(m.group(1))
            return self._json({"ok": True})
        m = re.match(r"^/api/tasks/([^/]+)$", parsed.path)
        if m:
            task = db.get_task(m.group(1))
            if not task:
                return self._json({"error": "not found"}, 404)
            qs = parse_qs(parsed.query)
            uid = (qs.get("uid") or [""])[0]
            if task["creator_uid"] and task["creator_uid"] != uid:
                return self._json({"error": "只有发布者可以删除该任务"}, 403)
            db.delete_task(m.group(1))
            return self._json({"ok": True})
        self._json({"error": "not found"}, 404)

    # ---------- 业务 ----------
    def _save(self, doc_id, body, ip):
        doc = db.get_doc(doc_id)
        if not doc:
            return self._json({"error": "not found"}, 404)
        if doc["locked"]:
            return self._json({"error": "文档已锁定，当前只读", "locked": True}, 403)
        content = body.get("content")
        if content is None:
            return self._json({"error": "content required"}, 400)
        base_version = int(body.get("base_version", doc["version"]))
        doc, conflict = db.save_content(
            doc_id, content, base_version, ip,
            op=body.get("op", "edit"), summary=body.get("summary", ""),
            editor_name=body.get("name", ""),
        )
        if conflict:
            return self._json({"conflict": True, "doc": doc}, 409)
        self._json({"doc": doc})

    def _export(self, doc_id, fmt):
        doc = db.get_doc(doc_id)
        if not doc:
            return self._json({"error": "not found"}, 404)
        content = doc["content"]
        safe = re.sub(r"[^\w\u4e00-\u9fa5-]+", "_", doc["title"]) or "doc"
        try:
            if doc["kind"] == "sheet":
                if fmt == "csv":
                    data = io_export.sheet_to_csv(content.get("cells", {}), content.get("rows"), content.get("cols"))
                    return self._send(200, data, self._download_headers(safe + ".csv", "text/csv; charset=utf-8"))
                data = io_export.sheet_to_xlsx(content.get("cells", {}), content.get("rows"), content.get("cols"))
                return self._send(200, data, self._download_headers(safe + ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
            else:
                data = io_export.blocks_to_docx(content.get("blocks", []))
                return self._send(200, data, self._download_headers(safe + ".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))
        except Exception as e:  # noqa
            return self._json({"error": "导出失败：%s" % e}, 500)

    def _download_headers(self, filename, ctype):
        return {
            "Content-Type": ctype,
            "Content-Disposition": "attachment; filename*=UTF-8''%s" % quote(filename),
        }

    def _import(self, doc_id, body, ip):
        doc = db.get_doc(doc_id)
        if not doc:
            return self._json({"error": "not found"}, 404)
        if doc["locked"]:
            return self._json({"error": "文档已锁定，无法导入"}, 403)
        fmt = body.get("fmt", "")
        raw_b64 = body.get("data", "")
        try:
            raw = base64.b64decode(raw_b64)
        except Exception:
            return self._json({"error": "文件内容解析失败"}, 400)
        try:
            if doc["kind"] == "sheet":
                if fmt == "csv":
                    new_content = io_export.csv_to_sheet(raw)
                elif fmt == "xlsx":
                    new_content = io_export.xlsx_to_sheet(raw)
                else:
                    return self._json({"error": "表格仅支持 xlsx / csv"}, 400)
            else:
                if fmt == "docx":
                    new_content = {"blocks": io_export.docx_to_blocks(raw)}
                else:
                    return self._json({"error": "文档仅支持 docx"}, 400)
        except Exception as e:  # noqa
            return self._json({"error": "导入失败：%s" % e}, 400)

        doc2, conflict = db.save_content(
            doc_id, new_content, doc["version"], ip, op="import",
            summary="从文件导入(%s)" % fmt, editor_name=body.get("name", ""),
        )
        self._json({"doc": doc2, "conflict": conflict})

    def _static(self, name):
        name = name.replace("..", "").lstrip("/")
        full = os.path.join(WEB_DIR, name)
        if not os.path.isfile(full):
            return self._json({"error": "not found"}, 404)
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if name.endswith(".js"):
            ctype = "application/javascript; charset=utf-8"
        elif name.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        elif name.endswith(".html"):
            ctype = "text/html; charset=utf-8"
        elif name.endswith(".woff2"):
            ctype = "font/woff2"
        with open(full, "rb") as f:
            data = f.read()
        self._send(200, data, {"Content-Type": ctype})


def main():
    db.init_db()
    threading.Thread(target=backup_loop, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print("=" * 60)
    print(" 局域网在线协作工具已启动")
    print(" 本机访问：  http://127.0.0.1:%d" % PORT)
    for ip in lan_addresses():
        print(" 内网访问：  http://%s:%d" % (ip, PORT))
    print(" 按 Ctrl+C 停止服务")
    print("=" * 60)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止 ...")
        server.shutdown()


if __name__ == "__main__":
    main()
