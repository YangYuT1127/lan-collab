#!/bin/bash
# 启动局域网协同编辑服务（纯 Python 标准库，无需联网安装依赖）
cd "$(dirname "$0")"

export COLLAB_PORT="${COLLAB_PORT:-8787}"
export COLLAB_HOST="${COLLAB_HOST:-0.0.0.0}"

mkdir -p data
# 已在运行则提示
if [ -f data/server.pid ] && kill -0 "$(cat data/server.pid)" 2>/dev/null; then
    echo "服务已在运行，PID=$(cat data/server.pid)，端口 ${COLLAB_PORT}"
    exit 0
fi

nohup python3 server.py > data/server.log 2>&1 &
echo $! > data/server.pid

sleep 1
echo "服务已启动，日志：data/server.log"
echo "本机访问：  http://127.0.0.1:${COLLAB_PORT}"
hostname -I 2>/dev/null | awk '{for(i=1;i<=NF;i++) print "内网访问：  http://"$i":"ENVIRON["COLLAB_PORT"]}'
