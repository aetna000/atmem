"""PostgreSQL storage for the broker. Supply a primary endpoint or a multi-host libpq DSN."""

from contextlib import contextmanager
import threading
import time

from .core import Broker, GRANT_SCHEMA, SCHEMA


class _Connection:
    """Adapt the broker's fixed SQL statements to psycopg. Never replay an uncertain write."""

    def __init__(self, dsn):
        self.dsn = dsn
        self.conn = None
        self.in_transaction = False

    def connect(self):
        import psycopg
        from psycopg.rows import dict_row

        if self.conn is None or (self.conn.closed and not self.in_transaction):
            self.conn = psycopg.connect(self.dsn, autocommit=True, row_factory=dict_row,
                                        target_session_attrs="read-write", connect_timeout=3)
        return self.conn

    def execute(self, sql, values=()):
        import psycopg

        query = sql.replace("?", "%s")
        try:
            return self.connect().execute(query, values)
        except psycopg.OperationalError:
            if self.in_transaction or not sql.lstrip().startswith("SELECT"):
                raise
            self.close()
            return self.connect().execute(query, values)

    def executemany(self, sql, values):
        with self.connect().cursor() as cur:
            cur.executemany(sql.replace("?", "%s"), values)

    def close(self):
        if self.conn is not None:
            self.conn.close()


class PostgresBroker(Broker):
    """Use a dedicated database. Configure synchronous standbys and leader election on the cluster."""

    def __init__(self, dsn, *, retry_after=60.0, tries=3, clock=time.time, initialize=True):
        if retry_after <= 0 or type(tries) is not int or tries < 1:
            raise ValueError("retry_after must be positive and tries at least 1")
        self.retry_after, self.tries, self._clock = float(retry_after), tries, clock
        self._lock = threading.RLock()
        self._db = _Connection(dsn)
        try:
            if initialize:
                with self._change():
                    # Epoch seconds need sub-second precision, unlike PostgreSQL REAL.
                    for statement in SCHEMA.replace("last_at REAL", "last_at DOUBLE PRECISION").split(";"):
                        if statement.strip():
                            self._db.execute(statement)
                    self._install_hooks()
            elif not self._hooks_ready():
                # Upgrade an existing b1 schema under the same interprocess lock
                # as writes. The foreign keys require a real broker to exist.
                with self._change():
                    self._db.execute(GRANT_SCHEMA)
                    self._install_hooks()
        except BaseException:
            self.close()
            raise

    def _hooks_ready(self):
        return self._one(
            "SELECT count(*) FROM pg_trigger WHERE tgenabled IN ('O','A') AND ("
            "(tgrelid=to_regclass('broker_blocks') AND tgname='broker_unblocked_v2') OR "
            "(tgrelid=to_regclass('broker_recipients') AND tgname='broker_late_grant')) "
            "HAVING count(*)=2"
        ) is not None

    def _install_hooks(self):
        if not self._hooks_ready():
            from atmem import _engine
            _engine.install_grant_hooks(self._db, True)

    @contextmanager
    def _change(self, *, delivery_key=None):
        import psycopg

        # Permission and content changes exclude every in-flight delivery.
        with self._lock:
            for attempt in range(2):
                conn = self._db.connect()
                self._db.in_transaction = True
                started = False
                try:
                    with conn.transaction():
                        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                        conn.execute("SET LOCAL synchronous_commit = 'remote_apply'")
                        if delivery_key is None:
                            conn.execute("SELECT pg_advisory_xact_lock(1827015181)")
                        else:
                            from atmem import _engine
                            _engine.lock_delivery(conn, delivery_key)
                        started = True
                        yield
                    return
                except psycopg.OperationalError:
                    # Only retry transaction setup on a stale connection. Never repeat user SQL.
                    if started or attempt or not conn.closed:
                        raise
                finally:
                    self._db.in_transaction = False
