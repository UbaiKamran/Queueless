"""Run the server: python -m app [--host 0.0.0.0] [--port 8000] [--reload]"""
import argparse

import uvicorn

parser = argparse.ArgumentParser(prog="python -m app")
parser.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to let phones on your network connect")
parser.add_argument("--port", type=int, default=8000)
parser.add_argument("--reload", action="store_true")
args = parser.parse_args()

print(f"\n  QueueLess: http://127.0.0.1:{args.port}   (API docs at /docs, Ctrl+C to stop)\n")
# Open live-update streams would otherwise hold up Ctrl+C.
uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload, timeout_graceful_shutdown=2)
