#!/bin/sh
# A harmless stand-in for BENCH_REMOTE_CMD, for trying prime2k_bench_refresh.py on a laptop (see ../../../REBUILD.md).
# It reads the script it is given and throws it away, then prints a canned, invented status. It runs nothing it is sent and
# contacts nothing. Called as: fake-bench-host.sh <timeout-seconds>
cat >/dev/null
echo "RUN active"
echo "FOLLOW inactive"
echo "tools ok=25 err=0"
echo "chat ok=15 err=0"
echo "STATUS-END 0"
