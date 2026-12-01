"""Human setup progress on stderr; stdout remains a machine-readable contract."""
import sys
import threading
import time

MESSAGES={
 'authenticate':'Checking your setup key', 'select_workspace':'Selecting your project',
 'configure_policy':'Checking project access rules', 'enroll_project_agent':'Enrolling the project agent',
 'connect_memory':'Connecting governed memory', 'verify_mcp':'Checking MCP configuration',
 'verify_memory_mcp':'Starting and verifying memory MCP',
 'verify_administration_mcp':'Starting and verifying administration MCP',
 'publish_host_configuration':'Saving MCP host configuration', 'complete':'Setup complete',
}
class SetupProgress:
    def __init__(self,*,quiet=False,stream=None,interval=5):
        self.quiet=quiet;self.stream=stream if stream is not None else sys.stderr;self.interval=interval
        self.started=time.monotonic();self.phase='authenticate';self.stopped=threading.Event();self.lock=threading.Lock()
    def _write(self,message):
        if not self.quiet:
            try:print(f'[AtMem {time.monotonic()-self.started:.0f}s] {message}',file=self.stream,flush=True)
            except (OSError,ValueError):pass
    def __call__(self,phase):
        with self.lock:
            self.phase=phase;self._write(MESSAGES.get(phase,'Working on setup'))
    def _heartbeat(self):
        while not self.stopped.wait(self.interval):
            with self.lock:self._write(MESSAGES.get(self.phase,'Working on setup')+' — still working')
    def __enter__(self):
        self('authenticate');self.thread=threading.Thread(target=self._heartbeat,daemon=True);self.thread.start();return self
    def __exit__(self,*_):self.stopped.set();self.thread.join()
