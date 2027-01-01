use super::{backend::stream_mode, SemanticFilter};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

// This owner-side feed reads committed metadata from the existing encrypted store.
// Shared subscriptions use the broker's independently authorized receipt feed.
#[pyclass]
pub struct MemorySubscription {
    conn: Py<PyAny>,
    owner: Option<Py<PyAny>>,
    subject: String,
    filter: Option<SemanticFilter>,
    cursor: i64,
}

// A replacement outside a filter still retires the old ID. Never disclose
// the replacement ID or score when only the invalidation is deliverable.
fn invalidation_only(event: &Bound<'_, PyDict>) -> PyResult<bool> {
    if !event.contains("invalidated_record_ids")? {
        return Ok(false);
    }
    event.set_item("type", "memory.records_invalidated")?;
    event.set_item("record_id", event.py().None())?;
    if event.contains("similarity")? {
        event.del_item("similarity")?;
    }
    Ok(true)
}

#[pymethods]
impl MemorySubscription {
    #[new]
    #[pyo3(signature=(conn, subject, after=0, query=None, threshold=0.6, *, store=None))]
    fn new(
        py: Python<'_>,
        conn: Py<PyAny>,
        subject: String,
        after: i64,
        query: Option<String>,
        threshold: f64,
        store: Option<&Bound<'_, PyAny>>,
    ) -> PyResult<Self> {
        stream_mode(py)?;
        if subject.is_empty() || after < 0 {
            return Err(PyValueError::new_err("invalid subject or cursor"));
        }
        let (conn, owner) = match store {
            Some(store) => (
                store.call_method0("subscription_reader")?.unbind(),
                Some(conn),
            ),
            None => (conn, None),
        };
        Ok(Self {
            conn,
            owner,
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
        let owner = self.owner.as_ref().map(|c| c.bind(py)).unwrap_or(conn);
        if owner.getattr("in_transaction")?.is_truthy()? {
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
            let mut invalidated = Vec::<String>::new();
            let deletion = matches!(
                kind.as_str(),
                "memory.forget" | "memory.record_rejected" | "media.artifact_forgotten"
            );
            if deletion
                || matches!(
                    kind.as_str(),
                    "memory.record_corrected"
                        | "memory.record_created"
                        | "memory.record_quarantined"
                )
            {
                let payload = py
                    .import("json")?
                    .call_method1("loads", (row.get_item("payload")?,))?;
                if deletion {
                    let ids: Vec<String> = payload.get_item("purged_record_ids")?.extract()?;
                    event.set_item("purged_record_ids", ids)?;
                } else if kind == "memory.record_corrected" {
                    if let Some(old) = payload
                        .call_method1("get", ("replaces_record_id",))?
                        .extract::<Option<String>>()?
                    {
                        invalidated.push(old);
                    }
                } else if let Some(ids) = payload
                    .call_method1("get", ("supersedes",))?
                    .extract::<Option<Vec<String>>>()?
                {
                    invalidated = ids;
                }
            } else if kind == "memory.retrieval_excluded" && !id.is_none() {
                invalidated.push(id.extract()?);
            }
            if !invalidated.is_empty() {
                event.set_item("invalidated_record_ids", invalidated)?;
            }
            event.set_item("type", &kind)?;
            event.set_item("record_id", &id)?;
            if !deletion && kind != "memory.subject_reset" {
                if let (Some(filter), Some(sql)) = (&self.filter, &eligible) {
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
                    if !record.is_none() {
                        let content: String = record.get_item("content")?.extract()?;
                        if let Some(score) = filter.similarity(py, content.clone())? {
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
                    }
                    if !event.contains("similarity")? && !invalidation_only(&event)? {
                        continue;
                    }
                }
            }
            event.set_item("seq", next)?;
            event.set_item("event_id", row.get_item("event_id")?)?;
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
                let event = event.cast::<PyDict>()?;
                if event.contains("similarity")? {
                    let id: String = event.as_any().get_item("record_id")?.extract()?;
                    if !valid.contains(&id) && !invalidation_only(event)? {
                        continue;
                    }
                }
                page.append(event)?;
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
