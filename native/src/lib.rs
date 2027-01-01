mod access;
mod backend;
mod connectors;
mod grants;
mod memory;
mod owner;
mod preferences;
mod records;
use pyo3::exceptions::{PyIOError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyModule};
use std::{fs, io::Write, path::PathBuf};

// Reuse the b1 entitlement expression for every SQL backend and every reader.
fn read_rule(py: Python<'_>) -> PyResult<String> {
    py.import("atmem.broker.core")?
        .getattr("MAY_READ")?
        .extract()
}

fn refused(py: Python<'_>, message: &str) -> PyResult<PyErr> {
    let exc = py
        .import("atmem.broker.core")?
        .getattr("Refused")?
        .call1((message,))?;
    Ok(PyErr::from_value(exc))
}

#[pyfunction]
fn mode(home: PathBuf, selected: Option<&str>) -> PyResult<String> {
    let dir = home.join("config");
    let path = dir.join("operating-mode");
    let value = match selected {
        Some(value) => value.to_owned(),
        None => match fs::read_to_string(&path) {
            Ok(text) => text.trim().to_owned(),
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => "classic".to_owned(),
            Err(err) => return Err(err.into()),
        },
    };
    if !matches!(value.as_str(), "classic" | "streaming" | "distributed") {
        return Err(PyValueError::new_err(
            "expected classic, streaming or distributed",
        ));
    }
    if selected.is_some() {
        fs::create_dir_all(&dir)?;
        let mut tmp = tempfile::NamedTempFile::new_in(dir)?;
        writeln!(tmp, "{value}")?;
        tmp.as_file().sync_all()?;
        tmp.persist(path)
            .map_err(|err| PyIOError::new_err(err.to_string()))?;
    }
    Ok(value)
}

// The compatibility binding holds the backend transaction around lease and confirm.
#[pyfunction]
fn lease<'py>(s: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let py = s.py();
    let b = s.getattr("_broker")?;
    let me = s.call_method1("_me", ("read",))?;
    let now: f64 = b.call_method0("_clock")?.extract()?;
    let late = now - b.getattr("retry_after")?.extract::<f64>()?;
    let sql = format!(
        "SELECT r.*, COALESCE(d.attempts,0) AS attempts FROM broker_agents a
      JOIN broker_records r ON r.workspace=a.workspace
      LEFT JOIN broker_deliveries d ON d.receipt=r.receipt AND d.agent=a.name
      WHERE a.key_sha256=? AND ({}) AND (d.receipt IS NULL OR
        (d.confirmed=0 AND d.attempts < ? AND d.last_at <= ?)) ORDER BY r.seq LIMIT 1",
        read_rule(py)?
    );
    let row = b.call_method1("_one", (sql, s.getattr("_key")?, b.getattr("tries")?, late))?;
    if row.is_none() {
        return Ok(row);
    }
    b.getattr("_db")?.call_method1(
        "execute",
        (
            "INSERT INTO broker_deliveries VALUES (?, ?, 1, ?, 0) ON CONFLICT (receipt,agent)
         DO UPDATE SET attempts=broker_deliveries.attempts+1,last_at=excluded.last_at",
            (row.get_item("receipt")?, me.get_item("name")?, now),
        ),
    )?;
    let attempt = row.get_item("attempts")?.extract::<i64>()? + 1;
    s.call_method1("_record", (row, attempt))
}

#[pyfunction]
fn confirm(s: &Bound<'_, PyAny>, receipt: &str) -> PyResult<()> {
    let me = s.call_method1("_me", ("read",))?;
    let result = s.getattr("_broker")?.getattr("_db")?.call_method1("execute", (
        "UPDATE broker_deliveries SET confirmed=1 WHERE receipt=? AND agent=? AND EXISTS
         (SELECT 1 FROM broker_records r WHERE r.receipt=broker_deliveries.receipt AND r.workspace=?)",
        (receipt, me.get_item("name")?, me.get_item("workspace")?)))?;
    if result.getattr("rowcount")?.extract::<i64>()? != 1 {
        return Err(refused(s.py(), "this record was not delivered to you")?);
    }
    Ok(())
}

fn cosine(a: &[f64], b: &[f64]) -> PyResult<f64> {
    if a.len() != b.len() || a.is_empty() {
        return Err(PyValueError::new_err("incompatible embedding dimensions"));
    }
    let dot = |x: &[f64], y: &[f64]| x.iter().zip(y).map(|(u, v)| u * v).sum::<f64>();
    let score = dot(a, b) / (dot(a, a) * dot(b, b)).sqrt();
    if !score.is_finite() {
        return Err(PyValueError::new_err("invalid embedding"));
    }
    Ok(score.clamp(-1., 1.))
}

struct SemanticFilter {
    model: Py<PyAny>,
    query: Vec<f64>,
    threshold: f64,
}

impl SemanticFilter {
    fn load(py: Python<'_>, query: Option<&str>, threshold: f64) -> PyResult<Option<Self>> {
        if !(-1.0..=1.0).contains(&threshold) || query.is_some_and(|q| q.trim().is_empty()) {
            return Err(PyValueError::new_err("invalid semantic query or threshold"));
        }
        let Some(query) = query else {
            return Ok(None);
        };
        let model = py
            .import("atmem.semantic.builtin")?
            .getattr("OnnxEmbedder")?
            .call0()?;
        let vector = model.call_method1("embed_query", (query,))?.extract()?;
        Ok(Some(Self {
            model: model.unbind(),
            query: vector,
            threshold,
        }))
    }
    fn similarity(&self, py: Python<'_>, text: String) -> PyResult<Option<f64>> {
        let docs = self
            .model
            .bind(py)
            .call_method1("embed_documents", (vec![text],))?;
        let score = cosine(&self.query, &docs.get_item(0)?.extract::<Vec<f64>>()?)?;
        Ok((score >= self.threshold).then_some(score))
    }
}

#[pyclass]
struct Subscription {
    cursor: i64,
    filter: Option<SemanticFilter>,
    session: Py<PyAny>,
}

#[pymethods]
impl Subscription {
    #[new]
    #[pyo3(signature=(session, after=0, query=None, threshold=0.6))]
    fn new(
        py: Python<'_>,
        session: Py<PyAny>,
        after: i64,
        query: Option<&str>,
        threshold: f64,
    ) -> PyResult<Self> {
        if after < 0 {
            return Err(PyValueError::new_err("negative cursor"));
        }
        backend::check_subscription(session.bind(py))?;
        session.bind(py).call_method1("_me", ("read",))?;
        Ok(Self {
            cursor: after,
            filter: SemanticFilter::load(py, query, threshold)?,
            session,
        })
    }

    #[getter]
    fn cursor(&self) -> i64 {
        self.cursor
    }

    fn poll<'py>(&mut self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        let session = self.session.bind(py);
        backend::check_subscription(session)?;
        session.call_method1("_me", ("read",))?;
        let sql = format!(
            "SELECT r.seq,r.receipt FROM broker_agents a JOIN broker_records r ON r.workspace=a.workspace
             WHERE a.key_sha256=? AND r.seq>? AND ({rule}) AND NOT EXISTS (
                SELECT 1 FROM broker_stream_grants g WHERE g.receipt=r.receipt AND g.agent=a.name)
             UNION ALL
             SELECT g.seq,r.receipt FROM broker_agents a JOIN broker_stream_grants g
               ON g.workspace=a.workspace AND g.agent=a.name JOIN broker_records r ON r.receipt=g.receipt
             WHERE a.key_sha256=? AND g.seq>? AND ({rule}) ORDER BY seq LIMIT 64",
            rule = read_rule(py)?
        );
        let key = session.getattr("_key")?;
        let broker = session.getattr("_broker")?;
        if broker.getattr("_read_only")?.is_truthy()?
            && broker
                .call_method1(
                    "_one",
                    (
                        "SELECT 1 WHERE (SELECT count(*) FROM sqlite_master WHERE type='trigger'
                AND name IN ('broker_late_grant','broker_unblocked_v2'))=2",
                    ),
                )?
                .is_none()
        {
            return Err(PyValueError::new_err(
                "prepare this broker for streaming with atmem broker --db PATH prepare",
            ));
        }
        let rows = broker.call_method1("_all", (sql, &key, self.cursor, &key, self.cursor))?;
        let events = PyList::empty(py);
        let mut next = self.cursor;
        for item in rows.try_iter()? {
            let row = item?;
            next = row.get_item("seq")?.extract()?;
            let receipt = row.get_item("receipt")?;
            let record = session.call_method1("open", (&receipt,))?;
            if record.is_none() {
                continue;
            }
            let event = PyDict::new(py);
            if let Some(filter) = &self.filter {
                let body = record.getattr("body")?;
                let text = match body.extract::<String>() {
                    Ok(text) => text,
                    Err(_) => py
                        .import("json")?
                        .call_method1("dumps", (body,))?
                        .extract()?,
                };
                let Some(score) = filter.similarity(py, text)? else {
                    continue;
                };
                event.set_item("similarity", score)?;
            }
            event.set_item("seq", next)?;
            event.set_item("receipt", receipt)?;
            events.append(event)?;
        }
        // Embedding can release the GIL for a long time. Authorize the entire
        // page in one fresh database snapshot after all scoring has finished.
        let allowed = PyList::empty(py);
        if !events.is_empty() {
            backend::check_subscription(session)?;
            session.call_method1("_me", ("read",))?;
            let placeholders = vec!["?"; events.len()].join(",");
            let sql = format!(
                "SELECT r.receipt FROM broker_records r JOIN broker_agents a
                ON r.workspace=a.workspace WHERE a.key_sha256=? AND r.receipt IN ({placeholders})
                AND ({})",
                read_rule(py)?
            );
            let mut args = vec![sql.into_pyobject(py)?.into_any(), key];
            for event in events.iter() {
                args.push(event.get_item("receipt")?);
            }
            let rows = session
                .getattr("_broker")?
                .call_method1("_all", pyo3::types::PyTuple::new(py, args)?)?;
            let mut receipts = std::collections::HashSet::<String>::new();
            for row in rows.try_iter()? {
                receipts.insert(row?.get_item("receipt")?.extract()?);
            }
            for event in events.iter() {
                if receipts.contains(&event.get_item("receipt")?.extract::<String>()?) {
                    allowed.append(event)?;
                }
            }
        }
        self.cursor = next;
        Ok(allowed)
    }
}

#[pyfunction]
fn watch(py: Python<'_>, subscription: &Bound<'_, PyAny>, once: bool) -> PyResult<()> {
    loop {
        let previous: i64 = subscription.getattr("cursor")?.extract()?;
        let page = subscription.call_method0("poll")?.cast_into::<PyList>()?;
        for event in page.iter() {
            if let Ok(shared) = subscription.cast::<Subscription>() {
                let stream = shared.borrow();
                let session = stream.session.bind(py);
                backend::check_subscription(session)?;
                if session
                    .call_method1("open", (event.get_item("receipt")?,))?
                    .is_none()
                {
                    continue;
                }
            }
            let line = py.import("json")?.call_method1("dumps", (event,))?;
            let kw = PyDict::new(py);
            kw.set_item("flush", true)?;
            py.import("builtins")?
                .getattr("print")?
                .call((line,), Some(&kw))?;
        }
        if previous == subscription.getattr("cursor")?.extract::<i64>()? {
            if once {
                return Ok(());
            }
            py.detach(|| std::thread::sleep(std::time::Duration::from_millis(250)));
        }
        py.check_signals()?;
    }
}

#[pymodule]
fn _engine(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(preferences::preference_revision, m)?)?;
    m.add_function(wrap_pyfunction!(backend::lock_delivery, m)?)?;
    m.add_function(wrap_pyfunction!(backend::broker_route, m)?)?;
    m.add_function(wrap_pyfunction!(backend::stream_mode, m)?)?;
    m.add_function(wrap_pyfunction!(grants::install_grant_hooks, m)?)?;
    m.add_function(wrap_pyfunction!(memory::validate_memory_store, m)?)?;
    m.add_function(wrap_pyfunction!(backend::events, m)?)?;
    m.add_function(wrap_pyfunction!(mode, m)?)?;
    m.add_function(wrap_pyfunction!(lease, m)?)?;
    m.add_function(wrap_pyfunction!(confirm, m)?)?;
    m.add_function(wrap_pyfunction!(watch, m)?)?;
    m.add_function(wrap_pyfunction!(records::share, m)?)?;
    m.add_function(wrap_pyfunction!(records::open, m)?)?;
    m.add_function(wrap_pyfunction!(records::withdraw, m)?)?;
    m.add_function(wrap_pyfunction!(records::status, m)?)?;
    m.add_function(wrap_pyfunction!(access::pass_on, m)?)?;
    m.add_function(wrap_pyfunction!(access::member, m)?)?;
    m.add_function(wrap_pyfunction!(access::block, m)?)?;
    m.add_function(wrap_pyfunction!(access::failures, m)?)?;
    m.add_function(wrap_pyfunction!(access::recover, m)?)?;
    m.add_function(wrap_pyfunction!(access::search, m)?)?;
    m.add_function(wrap_pyfunction!(owner::create_workspace, m)?)?;
    m.add_function(wrap_pyfunction!(owner::enrol, m)?)?;
    m.add_function(wrap_pyfunction!(owner::revoke, m)?)?;
    m.add_function(wrap_pyfunction!(owner::identity, m)?)?;
    m.add_function(wrap_pyfunction!(connectors::ingest_kafka, m)?)?;
    m.add_function(wrap_pyfunction!(connectors::jetstream_notice, m)?)?;
    m.add_function(wrap_pyfunction!(connectors::check_ack, m)?)?;
    m.add_function(wrap_pyfunction!(connectors::probe, m)?)?;
    m.add_class::<memory::MemorySubscription>()?;
    m.add_class::<Subscription>()?;
    Ok(())
}
