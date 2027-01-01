use super::{mode, SemanticFilter};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

// This owner-side feed reads committed metadata from the existing encrypted store.
// Shared subscriptions use the broker's independently authorized receipt feed.
#[pyclass]
pub struct MemorySubscription {
    memory: Py<PyAny>,
    subject: String,
    filter: Option<SemanticFilter>,
    cursor: i64,
}

#[pymethods]
impl MemorySubscription {
    #[new]
    #[pyo3(signature=(memory, subject, after=0, query=None, threshold=0.6))]
    fn new(
        py: Python<'_>,
        memory: Py<PyAny>,
        subject: String,
        after: i64,
        query: Option<String>,
        threshold: f64,
    ) -> PyResult<Self> {
        let home = py
            .import("atmem.home.layout")?
            .call_method0("resolve_home")?
            .extract()?;
        if mode(home, None)? == "classic" {
            return Err(PyValueError::new_err(
                "enable streaming or distributed with atmem mode",
            ));
        }
        if subject.is_empty() || after < 0 {
            return Err(PyValueError::new_err("invalid subject or cursor"));
        }
        Ok(Self {
            memory,
            subject,
            filter: SemanticFilter::load(py, query.as_deref(), threshold)?,
            cursor: after,
        })
    }

    #[getter]
    fn cursor(&self) -> i64 {
        self.cursor
    }

    fn poll<'py>(&mut self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        let memory = self.memory.bind(py);
        let store = memory.getattr("store")?;
        let conn = store.getattr("_conn")?;
        if conn.getattr("in_transaction")?.is_truthy()? {
            return Err(PyValueError::new_err(
                "poll after the current memory transaction commits",
            ));
        }
        let rows=conn.call_method1("execute",(
            "SELECT sequence,event_id,event_type,record_id FROM audit_log WHERE subject_id=? AND sequence>? AND event_type LIKE 'memory.%' ORDER BY sequence LIMIT 64",
            (&self.subject,self.cursor)))?.call_method0("fetchall")?;
        let out = PyList::empty(py);
        if rows.len()? == 0 {
            return Ok(out);
        }
        let mut next = self.cursor;
        let eligible = if self.filter.is_some() {
            let expiry: String = py
                .import("atmem.filters")?
                .getattr("SQL_UNEXPIRED_CLAUSE")?
                .extract()?;
            Some((format!("SELECT content FROM records WHERE subject_id=? AND id=? AND status='active' AND {expiry}"),
                  store.call_method1("excluded_record_ids", (&self.subject,))?))
        } else {
            None
        };
        for item in rows.try_iter()? {
            let row = item?;
            next = row.get_item("sequence")?.extract()?;
            let id = row.get_item("record_id")?;
            let event = PyDict::new(py);
            if let (Some(filter), Some((sql, excluded))) = (&self.filter, &eligible) {
                if id.is_none() || excluded.contains(&id)? {
                    continue;
                }
                let now = py.import("atmem.memory")?.call_method0("_now_iso")?;
                let record = conn
                    .call_method1("execute", (sql, (&self.subject, &id, now)))?
                    .call_method0("fetchone")?;
                if record.is_none() {
                    continue;
                }
                let Some(score) = filter.similarity(py, record.get_item("content")?.extract()?)?
                else {
                    continue;
                };
                event.set_item("similarity", score)?;
            }
            event.set_item("seq", next)?;
            event.set_item("event_id", row.get_item("event_id")?)?;
            event.set_item("type", row.get_item("event_type")?)?;
            event.set_item("record_id", id)?;
            out.append(event)?;
        }
        self.cursor = next;
        Ok(out)
    }
}
