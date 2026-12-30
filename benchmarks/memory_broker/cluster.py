"""Disposable, local PostgreSQL pair for GMES. Never accepts an existing server or PID."""

from pathlib import Path
import signal
import subprocess
import tempfile
import threading
import time

import psycopg


class LocalPair:
    def __init__(self, binaries):
        self.bin = Path(binaries).resolve()
        self.temp = tempfile.TemporaryDirectory(prefix="atpg-", dir="/tmp")
        self.root = Path(self.temp.name)
        self.nodes = []
        self.stopping = threading.Event()
        self.monitor = None
        self.error = None
        self.dsn = f"host={self.root},{self.root} port=5432,5433 dbname=postgres"

    def run(self, cmd, *args):
        subprocess.run([self.bin / cmd, *args], check=True, timeout=40, stdout=subprocess.DEVNULL)

    def start(self):
        data = self.root / "0"
        self.run("initdb", "-D", data, "-A", "trust", "--no-locale", "-E", "UTF8")
        self.primary = self.launch(data)
        self.replicate()
        self.monitor = threading.Thread(target=self.watch, daemon=True)
        self.monitor.start()

    def launch(self, data):
        port = 5432 + len(self.nodes) % 2
        with (self.root / "server.log").open("ab") as log:
            proc = subprocess.Popen([self.bin / "postgres", "-D", data, "-k", self.root,
                                     "-p", str(port), "-h", "", "-c", "max_connections=240",
                                     "-c", "shared_buffers=24MB", "-c", "synchronous_standby_names=*"],
                                    stdout=log, stderr=log)
        self.nodes.append(proc)
        return proc

    def replicate(self):
        port = 5432 + (len(self.nodes) - 1) % 2
        dsn = f"host={self.root} port={port} dbname=postgres"
        end = time.monotonic() + 12
        while True:
            try:
                conn = psycopg.connect(dsn, autocommit=True, target_session_attrs="read-write")
                break
            except psycopg.OperationalError:
                if self.primary.poll() is not None or time.monotonic() > end:
                    raise
                time.sleep(.05)
        with conn:
            data = self.root / str(len(self.nodes))
            self.run("pg_basebackup", "-d", dsn, "-D", data, "-R", "-c", "fast", "-X", "stream")
            self.standby = self.launch(data)
            while not conn.execute("SELECT 1 FROM pg_stat_replication WHERE sync_state='sync' "
                                   "AND state='streaming'").fetchone():
                if time.monotonic() > end or self.standby.poll() is not None:
                    raise RuntimeError("standby did not synchronize")
                time.sleep(.05)

    def watch(self):
        # Local process exit is conclusive. Never promote on a network timeout.
        try:
            while not self.stopping.wait(.02):
                if self.primary.poll() is None:
                    continue
                cleanup_crashed_server(self.root / str(len(self.nodes) - 2), self.primary)
                self.primary = self.standby
                self.run("pg_ctl", "promote", "-D", self.root / str(len(self.nodes) - 1), "-w")
                self.replicate()
        except Exception as exc:
            self.error = exc

    def close(self):
        self.stopping.set()
        if self.monitor:
            self.monitor.join()
        for proc in self.nodes:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
        for proc in self.nodes:
            proc.wait(timeout=20)
        self.temp.cleanup()


def cleanup_crashed_server(data, proc):
    """SIGKILL bypasses PostgreSQL's SysV cleanup. Match both segment and creator before removal."""
    import shutil
    import sys

    pidfile = data / "postmaster.pid"
    if proc.returncode != -signal.SIGKILL or not pidfile.exists():
        return
    lines = pidfile.read_text().splitlines()
    if len(lines) < 7 or lines[0] != str(proc.pid) or len(lines[6].split()) != 2:
        return
    if not shutil.which("ipcs") or not shutil.which("ipcrm"):
        return
    segment = lines[6].split()[1]
    rows = subprocess.check_output(["ipcs", "-mp"], text=True).splitlines()
    for row in rows:
        fields = row.split()
        if sys.platform == "darwin":
            if len(fields) < 8 or fields[0] != "m":
                continue
            identifier, creator = fields[1], fields[6]
        elif sys.platform.startswith("linux") and len(fields) >= 4:
            identifier, creator = fields[0], fields[2]
        else:
            continue
        if identifier == segment and creator == str(proc.pid):
            subprocess.run(["ipcrm", "-m", segment], check=True)
            return
