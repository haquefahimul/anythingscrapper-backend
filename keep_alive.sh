#!/bin/bash
# Keep-alive script for the scraper backend
# Restarts the server if it dies

LOG="/tmp/scraper-backend.log"
PORT=8000

while true; do
    if ! curl -s http://127.0.0.1:$PORT/api/health > /dev/null 2>&1; then
        echo "[$(date)] Starting scraper backend on port $PORT" >> $LOG
        cd /home/z/my-project/scraper-engine
        export PATH="$HOME/.local/bin:$PATH"
        python3 -c "
import sys, os
sys.path.insert(0, '/home/z/my-project/scraper-engine')
import uvicorn
from api.server import app
uvicorn.run(app, host='0.0.0.0', port=$PORT, log_level='info')
" >> $LOG 2>&1 &
        sleep 5
    fi
    sleep 30
done
