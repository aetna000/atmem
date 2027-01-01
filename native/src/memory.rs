use super::{backend::stream_mode, SemanticFilter};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

// This owner-side feed reads committed metadata from the existing encrypted store.
// Shared subscriptions use the broker's independently authorized receipt feed.
#[pyclass]
pub struct MemorySubscription {
    conn: Py<PyAny>,
    subject: String,
    filter: Option<SemanticFilter>,
    cursor: i64,
}

#[pymethods]
impl MemorySubscription {
    #[new]
    #[pyo3(signature=(conn, subject, after=0, query=None, threshold=0.6))]
    fn new(
        py: Python<'_>,
        conn: Py<PyAny>,
        subject: String,
        after: i64,
        query: Option<String>,
        threshold: f64,
    ) -> PyResult<Self> {
        stream_mode(py)?;
        if subject.is_empty() || after < 0 {
            return Err(PyValueError::new_err("invalid subject or cursor"));
        }
        Ok(Self {
            conn,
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
        stream_mode(py)?;
        let conn = self.conn.bind(py);
        if conn.getattr("in_transaction")?.is_truthy()? {
            return Err(PyValueError::new_err(
                "poll after the current memory transaction commits",
            ));
        }
        let rows=conn.call_method1("execute",(
            "SELECT sequence,event_id,event_type,record_id,payload FROM audit_log WHERE subject_id=? AND sequence>? AND (event_type LIKE 'memory.%' OR event_type='media.artifact_forgotten') ORDER BY sequence LIMIT 64",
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
            Some(format!("FROM records r WHERE subject_id=? AND {{ids}}
                AND status='active' AND {expiry} AND NOT EXISTS (SELECT 1 FROM retrieval_exclusions x
                WHERE x.subject_id=r.subject_id AND x.record_id=r.id)"))
        } else {
            None
        };
        let mut scored = std::collections::HashMap::<String, Option<String>>::new();
        for item in rows.try_iter()? {
            let row = item?;
            next = row.get_item("sequence")?.extract()?;
            let id = row.get_item("record_id")?;
            let event = PyDict::new(py);
            let kind: String = row.get_item("event_type")?.extract()?;
            if matches!(
                kind.as_str(),
                "memory.forget" | "memory.record_rejected" | "media.artifact_forgotten"
            ) {
                let payload = py
                    .import("json")?
                    .call_method1("loads", (row.get_item("payload")?,))?;
                let ids: Vec<String> = payload.get_item("purged_record_ids")?.extract()?;
                event.set_item("purged_record_ids", ids)?;
            } else if let (Some(filter), Some(sql)) = (&self.filter, &eligible) {
                if id.is_none() {
                    continue;
                }
                let now = py.import("atmem.memory")?.call_method0("_now_iso")?;
                let record = conn
                    .call_method1(
                        "execute",
                        (
                            format!("SELECT content {}", sql.replace("{ids}", "id=?")),
                            (&self.subject, &id, now),
                        ),
                    )?
                    .call_method0("fetchone")?;
                if record.is_none() {
                    continue;
                }
                let content: String = record.get_item("content")?.extract()?;
                let Some(score) = filter.similarity(py, content.clone())? else {
                    continue;
                };
                scored
                    .entry(id.extract()?)
                    .and_modify(|prior| {
                        if prior.as_ref() != Some(&content) {
                            *prior = None;
                        }
                    })
                    .or_insert(Some(content));
                event.set_item("similarity", score)?;
            }
            event.set_item("seq", next)?;
            event.set_item("event_id", row.get_item("event_id")?)?;
            event.set_item("type", row.get_item("event_type")?)?;
            event.set_item("record_id", id)?;
            out.append(event)?;
        }
        // Scoring runs outside a read transaction. Check the whole page in a
        // single fresh snapshot, including exclusions, expiry and content edits.
        let out = if !scored.is_empty() {
            stream_mode(py)?;
            let placeholders = vec!["?"; scored.len()].join(",");
            let predicate = eligible
                .as_ref()
                .unwrap()
                .replace("{ids}", &format!("id IN ({placeholders})"));
            let sql = format!("SELECT id,content {predicate}");
            let params = PyList::empty(py);
            params.append(&self.subject)?;
            for id in scored.keys() {
                params.append(id)?;
            }
            params.append(py.import("atmem.memory")?.call_method0("_now_iso")?)?;
            let current = conn
                .call_method1("execute", (sql, params))?
                .call_method0("fetchall")?;
            let mut valid = std::collections::HashSet::<String>::new();
            for row in current.try_iter()? {
                let row = row?;
                let id: String = row.get_item("id")?.extract()?;
                if scored.get(&id).and_then(Option::as_ref)
                    == Some(&row.get_item("content")?.extract()?)
                {
                    valid.insert(id);
                }
            }
            let page = PyList::empty(py);
            for event in out.iter() {
                if !event.contains("similarity")?
                    || valid.contains(&event.get_item("record_id")?.extract::<String>()?)
                {
                    page.append(event)?;
                }
            }
            page
        } else {
            out
        };
        self.cursor = next;
        Ok(out)
    }
}

#[pyfunction]
pub fn validate_memory_store(conn: &Bound<'_, PyAny>) -> PyResult<()> {
    let sql = "SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN
               ('schema_migrations','records','audit_log','retrieval_exclusions')";
    let count: i64 = conn
        .call_method1("execute", (sql,))?
        .call_method0("fetchone")?
        .get_item(0)?
        .extract()?;
    // The table names alone are generic. Verify the migration marker before
    // the CLI is allowed to take an AtMem household lock beside the file.
    let marker = "SELECT 1 FROM schema_migrations WHERE identifier='0000_pre_registry_baseline'";
    if count != 4
        || !conn
            .call_method1("execute", (marker,))
            .and_then(|cursor| cursor.call_method0("fetchone"))
            .is_ok_and(|row| !row.is_none())
    {
        return Err(PyValueError::new_err(
            "expected an existing AtMem memory store",
        ));
    }
    Ok(())
}
