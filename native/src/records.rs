// Store operations run within the transaction owned by the compatibility binding.
use super::{read_rule, refused};
use pyo3::prelude::*;
use pyo3::types::PyDict;

#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub fn share(
    s: &Bound<'_, PyAny>,
    text: &str,
    names: Vec<String>,
    reach: &str,
    target: &str,
    digest: &str,
    request_id: Option<&str>,
) -> PyResult<String> {
    let py = s.py();
    let b = s.getattr("_broker")?;
    let db = b.getattr("_db")?;
    let me = s.call_method1("_me", ("write",))?;
    let space = me.get_item("workspace")?;
    let author = me.get_item("name")?;
    if let Some(id) = request_id {
        let prev = b.call_method1("_one", ("SELECT receipt,request_sha256 FROM broker_records WHERE workspace=? AND author=? AND request_id=?", &space,&author,id))?;
        if !prev.is_none() {
            if prev.get_item("request_sha256")?.extract::<String>()? != digest {
                let exc = py
                    .import("atmem.broker.core")?
                    .getattr("Conflict")?
                    .call1(("this request ID was used for a different record",))?;
                return Err(PyErr::from_value(exc));
            }
            return prev.get_item("receipt")?.extract();
        }
    }
    for name in &names {
        s.call_method1("_agent", (&space, name))?;
    }
    let seq = b.call_method1("_last_seq", (&space,))?.extract::<i64>()? + 1;
    let receipt: String = py
        .import("uuid")?
        .call_method0("uuid4")?
        .getattr("hex")?
        .extract()?;
    let datetime = py.import("datetime")?;
    let timestamp = datetime
        .getattr("datetime")?
        .call_method1("now", (datetime.getattr("timezone")?.getattr("utc")?,))?
        .call_method0("isoformat")?;
    db.call_method1(
        "execute",
        (
            "UPDATE broker_workspaces SET last_seq=? WHERE name=?",
            (seq, &space),
        ),
    )?;
    db.call_method1(
        "execute",
        (
            "INSERT INTO broker_records VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                &receipt, &space, seq, &author, reach, target, text, request_id, digest, timestamp,
            ),
        ),
    )?;
    let author: String = author.extract()?;
    let recipients: Vec<_> = names.iter().map(|name| (&receipt, name, &author)).collect();
    if !recipients.is_empty() {
        db.call_method1(
            "execute",
            ("INSERT INTO broker_initial_share VALUES (?)", (&receipt,)),
        )?;
        db.call_method1(
            "executemany",
            ("INSERT INTO broker_recipients VALUES (?,?,?)", recipients),
        )?;
        db.call_method1(
            "execute",
            (
                "DELETE FROM broker_initial_share WHERE receipt=?",
                (&receipt,),
            ),
        )?;
    }
    Ok(receipt)
}

#[pyfunction]
pub fn open<'py>(s: &Bound<'py, PyAny>, receipt: &str) -> PyResult<Bound<'py, PyAny>> {
    s.call_method0("_me")?;
    let sql=format!("SELECT r.* FROM broker_records r,broker_agents a WHERE r.receipt=? AND a.key_sha256=? AND ({})",read_rule(s.py())?);
    let row = s
        .getattr("_broker")?
        .call_method1("_one", (sql, receipt, s.getattr("_key")?))?;
    if row.is_none() {
        Ok(row)
    } else {
        s.call_method1("_record", (row,))
    }
}

#[pyfunction]
pub fn withdraw(s: &Bound<'_, PyAny>, receipt: &str) -> PyResult<()> {
    let me = s.call_method0("_me")?;
    let row = s.getattr("_broker")?.getattr("_db")?.call_method1(
        "execute",
        (
            "UPDATE broker_records SET body=NULL WHERE receipt=? AND workspace=? AND author=?",
            (receipt, me.get_item("workspace")?, me.get_item("name")?),
        ),
    )?;
    if row.getattr("rowcount")?.extract::<i64>()? != 1 {
        return Err(refused(s.py(), "only the author can withdraw a record")?);
    }
    Ok(())
}

#[pyfunction]
pub fn status<'py>(s: &Bound<'py, PyAny>, receipt: &str) -> PyResult<Bound<'py, PyDict>> {
    let b = s.getattr("_broker")?;
    let me = s.call_method0("_me")?;
    if b.call_method1(
        "_one",
        (
            "SELECT 1 FROM broker_records WHERE receipt=? AND workspace=? AND author=?",
            receipt,
            me.get_item("workspace")?,
            me.get_item("name")?,
        ),
    )?
    .is_none()
    {
        return Err(refused(s.py(), "only the author is told who has a record")?);
    }
    let sql=format!("SELECT a.name,d.attempts,d.last_at,d.confirmed FROM broker_records r JOIN broker_agents a ON a.workspace=r.workspace LEFT JOIN broker_deliveries d ON d.receipt=r.receipt AND d.agent=a.name WHERE r.receipt=? AND ({}) ORDER BY a.name",read_rule(s.py())?);
    let rows = b.call_method1("_all", (sql, receipt))?;
    let late =
        b.call_method0("_clock")?.extract::<f64>()? - b.getattr("retry_after")?.extract::<f64>()?;
    let tries = b.getattr("tries")?.extract::<i64>()?;
    let result = PyDict::new(s.py());
    for item in rows.try_iter()? {
        let row = item?;
        let state = match row.get_item("attempts")?.extract::<Option<i64>>()? {
            None => "stored",
            Some(_) if row.get_item("confirmed")?.is_truthy()? => "acknowledged",
            Some(n) if n >= tries && row.get_item("last_at")?.extract::<f64>()? <= late => "failed",
            _ => "delivered",
        };
        result.set_item(row.get_item("name")?, state)?;
    }
    Ok(result)
}
