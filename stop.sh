#!/bin/bash
# 停止协同编辑服务
cd "$(dirname "$0")"
if [ -f data/server.pid ]; then
    PID="$(cat data/server.pid)"
    if kill -0 "$PID" 2>/dev/null; then
        kill "$PID"
        echo "已停止服务 PID=$PID"
    else
        echo "进程 $PID 不在运行"
    fi
    rm -f data/server.pid
else
    pkill -f "server.py" && echo "已通过进程名停止服务" || echo "未发现运行中的服务"
fi
