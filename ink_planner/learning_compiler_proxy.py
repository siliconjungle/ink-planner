"""Benchmark-only compiler accounting, including every streamed proof request."""
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import threading
import time

STREAMS = {'plan-session', 'selection-session', 'check-contract-proof-stream'}


def charge(command):
    with sqlite3.connect(os.environ['INK_BENCH_COUNTER'], timeout=10) as db:
        db.execute('BEGIN IMMEDIATE')
        limit, used, deadline = db.execute('SELECT quota,used,deadline FROM budget').fetchone()
        if used >= limit or time.monotonic() >= deadline:
            raise ValueError('shared benchmark compiler budget exhausted')
        db.execute('UPDATE budget SET used=used+1')
        db.execute('INSERT INTO requests(command,created) VALUES (?,?)', (command, time.time()))


def main():
    args = sys.argv[1:]
    try:
        charge(args[0] if args else 'help')
        if args and args[0] in STREAMS:
            process = subprocess.Popen([os.environ['INK_BENCH_COMPILER'], *args], stdin=subprocess.PIPE,
                stdout=sys.stdout.buffer, stderr=sys.stderr.buffer)
            try:
                for line in sys.stdin.buffer:
                    charge(args[0]+':request')
                    process.stdin.write(line)
                    process.stdin.flush()
                process.stdin.close()
                raise SystemExit(process.wait())
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        os.execv(os.environ['INK_BENCH_COMPILER'], [os.environ['INK_BENCH_COMPILER'], *args])
    except (ValueError, BrokenPipeError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(75)


if __name__ == '__main__':
    main()
