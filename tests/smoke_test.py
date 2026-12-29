# -*- coding: utf-8 -*-
"""
冒烟测试：纯标准库，无需联网。
运行：在工程根目录执行  python3 tests/smoke_test.py
"""
import os
import sys
import json
import time
import base64
import tempfile
import subprocess
import urllib.request
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import io_export  # noqa: E402

PORT = "8799"
BASE = "http://127.0.0.1:%s" % PORT


def check(cond, msg):
    if not cond:
        print("  [FAIL] " + msg)
        raise SystemExit(1)
    print("  [OK] " + msg)


def http(method, path, body=None, raw=False):
    url = BASE + path
    data = None
    headers = {"Content-Type": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = resp.read()
            if raw:
                return resp.status, payload
            return resp.status, json.loads(payload.decode("utf-8"))
    except urllib.error.HTTPError as e:
        payload = e.read().decode("utf-8")
        try:
            return e.code, json.loads(payload)
        except Exception:
            return e.code, {"raw": payload}


def test_format_loopback():
    print("== 1. 文件格式回环（标准库） ==")
    cells = {"0,0": "姓名", "0,1": "部门", "1,0": "张三", "1,1": "综合办"}
    xlsx = io_export.sheet_to_xlsx(cells, 2, 2)
    check(len(xlsx) > 100, "xlsx 已生成 (%d 字节)" % len(xlsx))
    back = io_export.xlsx_to_sheet(xlsx)
    check(back["cells"].get("1,0") == "张三", "xlsx 导入回环保留单元格")

    csvb = io_export.sheet_to_csv(cells, 2, 2)
    back_csv = io_export.csv_to_sheet(csvb)
    check(back_csv["cells"].get("1,1") == "综合办", "csv 导入回环保留单元格")

    blocks = [
        {"type": "h1", "text": "通知标题", "fmt": {}},
        {"type": "p", "text": "正文内容", "fmt": {"bold": True, "italic": False}},
    ]
    docx = io_export.blocks_to_docx(blocks)
    check(len(docx) > 100, "docx 已生成 (%d 字节)" % len(docx))
    back_blocks = io_export.docx_to_blocks(docx)
    check(back_blocks[0]["text"] == "通知标题", "docx 导入回环保留段落文本")


def test_server_api():
    print("== 2. 服务 API 冒烟 ==")
    tmp = tempfile.mkdtemp(prefix="collab-test-")
    env = dict(os.environ)
    env["COLLAB_DATA_DIR"] = tmp
    env["COLLAB_PORT"] = PORT
    env["COLLAB_HOST"] = "127.0.0.1"
    proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "server.py")],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    try:
        # 等待启动
        for _ in range(20):
            try:
                urllib.request.urlopen(BASE + "/api/online", timeout=2)
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise SystemExit("服务未启动")

        _, online = http("GET", "/api/online")
        check("online" in online, "在线接口可用")

        # 表格
        _, sheet = http("POST", "/api/docs", {"kind": "sheet", "title": "测试表"})
        sid = sheet["id"]
        check(sheet["kind"] == "sheet", "新建表格成功")
        content = {"cells": {"0,0": "A1", "1,2": "C2"}, "rows": 3, "cols": 3}
        _, saved = http("POST", "/api/docs/%s/save" % sid,
                        {"content": content, "base_version": sheet["version"], "op": "edit"})
        check(saved["doc"]["version"] == 2, "保存后版本号递增")
        status, xlsx = http("GET", "/api/docs/%s/export?fmt=xlsx" % sid, raw=True)
        check(status == 200 and len(xlsx) > 100, "导出 xlsx 成功")
        back = io_export.xlsx_to_sheet(xlsx)
        check(back["cells"].get("1,2") == "C2", "导出 xlsx 内容正确")

        # 导入 xlsx 回环
        b64 = base64.b64encode(xlsx).decode()
        _, imp = http("POST", "/api/docs/%s/import" % sid, {"fmt": "xlsx", "data": b64})
        check("doc" in imp, "导入 xlsx 成功")

        # 文档
        _, doc = http("POST", "/api/docs", {"kind": "doc", "title": "测试文档"})
        did = doc["id"]
        dcontent = {"blocks": [{"type": "h1", "text": "标题", "fmt": {}}]}
        http("POST", "/api/docs/%s/save" % did,
             {"content": dcontent, "base_version": doc["version"], "op": "edit"})
        status, docx = http("GET", "/api/docs/%s/export?fmt=docx" % did, raw=True)
        check(status == 200 and len(docx) > 100, "导出 docx 成功")

        # 历史与恢复
        _, hist = http("GET", "/api/docs/%s/history" % sid)
        check(len(hist["history"]) >= 1, "历史版本已记录")
        hid = hist["history"][0]["id"]
        _, rest = http("POST", "/api/docs/%s/restore" % sid, {"history_id": hid})
        check("doc" in rest, "历史版本可恢复")

        # 锁定
        _, locked = http("POST", "/api/docs/%s/meta" % sid, {"locked": True})
        check(locked["locked"] is True, "锁定成功")
        status, _ = http("POST", "/api/docs/%s/save" % sid,
                         {"content": content, "base_version": locked["version"]})
        check(status == 403, "锁定后只读，保存被拒绝")

        # 静态资源
        status, _ = http("GET", "/", raw=True)
        check(status == 200, "前端页面可访问")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    test_format_loopback()
    test_server_api()
    print("\n全部冒烟测试通过 ✔")
