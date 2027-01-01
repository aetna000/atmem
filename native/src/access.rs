use super::{read_rule, refused};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyList, PyTuple};

#[pyfunction]
pub fn pass_on(s: &Bound<'_, PyAny>, receipt: &str, agent: &str) -> PyResult<()> {
    let me = s.call_method1("_me", ("share",))?;
    let b = s.getattr("_broker")?;
    let entitled: String = s
        .py()
        .import("atmem.broker.core")?
        .getattr("ENTITLED")?
        .extract()?;
    let query=format!("SELECT r.reach,r.target FROM broker_records r,broker_agents a WHERE r.receipt=? AND a.key_sha256=? AND ({entitled})");
    let record = b.call_method1("_one", (query, receipt, s.getattr("_key")?))?;
    if record.is_none() {
        return Err(refused(s.py(), "this record is not yours to share")?);
    }
    let space = me.get_item("workspace")?;
    s.call_method1("_agent", (&space, agent))?;
    if record.get_item("reach")?.extract::<String>()? != "agents"
        && !b
            .call_method1(
                "_one",
                (
                    "SELECT 1 FROM broker_blocks WHERE workspace=? AND agent=? AND target=?",
                    &space,
                    agent,
                    record.get_item("target")?,
                ),
            )?
            .is_none()
    {
        return Err(refused(
            s.py(),
            &format!("{agent} is blocked from this record"),
        )?);
    }
    let already_readable = format!(
        "SELECT 1 FROM broker_agents a JOIN broker_records r
        ON a.workspace=r.workspace WHERE r.receipt=? AND a.name=? AND ({entitled})"
    );
    let already_readable = !b
        .call_method1("_one", (already_readable, receipt, agent))?
        .is_none();
    let db = b.getattr("_db")?;
    let inserted = db.call_method1(
        "execute",
        (
            "INSERT INTO broker_recipients VALUES (?,?,?) ON CONFLICT DO NOTHING",
            (receipt, agent, me.get_item("name")?),
        ),
    )?;
    if inserted.getattr("rowcount")?.extract::<i64>()? == 1 && !already_readable {
        db.call_method1(
            "execute",
            (
                "UPDATE broker_workspaces SET last_seq=last_seq+1 WHERE name=?",
                (&space,),
            ),
        )?;
        db.call_method1(
            "execute",
            (
                "INSERT INTO broker_stream_grants (workspace,agent,seq,receipt)
            SELECT name,?,last_seq,? FROM broker_workspaces WHERE name=?",
                (agent, receipt, &space),
            ),
        )?;
    }
    Ok(())
}

#[pyfunction]
pub fn member(s: &Bound<'_, PyAny>, agent: &str, group: Option<&str>) -> PyResult<()> {
    let b = s.getattr("_broker")?;
    let me = s.call_method1("_administer", (agent,))?;
    let workspace = me.get_item("workspace")?;
    let seq = b.call_method1("_last_seq", (&workspace,))?;
    b.getattr("_db")?.call_method1(
        "execute",
        (
            "UPDATE broker_agents SET member_of=?,member_since=? WHERE workspace=? AND name=?",
            (group, seq, workspace, agent),
        ),
    )?;
    Ok(())
}

#[pyfunction]
pub fn block(s: &Bound<'_, PyAny>, agent: &str, group: &str, blocked: bool) -> PyResult<()> {
    let workspace = s
        .call_method1("_administer", (agent,))?
        .get_item("workspace")?;
    let sql = if blocked {
        "INSERT INTO broker_blocks VALUES (?,?,?) ON CONFLICT DO NOTHING"
    } else {
        "DELETE FROM broker_blocks WHERE workspace=? AND agent=? AND target=?"
    };
    s.getattr("_broker")?
        .getattr("_db")?
        .call_method1("execute", (sql, (workspace, agent, group)))?;
    Ok(())
}

#[pyfunction]
pub fn failures(s: &Bound<'_, PyAny>) -> PyResult<Vec<(String, String)>> {
    let b = s.getattr("_broker")?;
    let workspace = s.call_method1("_me", ("admin",))?.get_item("workspace")?;
    let late =
        b.call_method0("_clock")?.extract::<f64>()? - b.getattr("retry_after")?.extract::<f64>()?;
    b.call_method1("_all",("SELECT d.receipt,d.agent FROM broker_deliveries d JOIN broker_records r ON r.receipt=d.receipt WHERE r.workspace=? AND r.body IS NOT NULL AND d.confirmed=0 AND d.attempts>=? AND d.last_at<=? ORDER BY r.seq,d.agent",workspace,b.getattr("tries")?,late))?.try_iter()?.map(|item| {
        let row=item?;
        Ok((row.get_item("receipt")?.extract()?,row.get_item("agent")?.extract()?))
    }).collect()
}

#[pyfunction]
pub fn recover(s: &Bound<'_, PyAny>, receipt: &str, agent: &str) -> PyResult<()> {
    if !failures(s)?.iter().any(|(r, a)| r == receipt && a == agent) {
        return Err(refused(s.py(), "that delivery has not failed")?);
    }
    let b = s.getattr("_broker")?;
    let sql=format!("SELECT 1 FROM broker_records r JOIN broker_agents a ON a.workspace=r.workspace WHERE r.receipt=? AND a.name=? AND ({})",read_rule(s.py())?);
    if b.call_method1("_one", (sql, receipt, agent))?.is_none() {
        return Err(refused(
            s.py(),
            &format!("{agent} may no longer have this record"),
        )?);
    }
    b.getattr("_db")?.call_method1(
        "execute",
        (
            "DELETE FROM broker_deliveries WHERE receipt=? AND agent=?",
            (receipt, agent),
        ),
    )?;
    Ok(())
}

#[pyfunction]
pub fn search<'py>(s: &Bound<'py, PyAny>, words: &str, limit: i64) -> PyResult<Bound<'py, PyList>> {
    let py = s.py();
    s.call_method0("_me")?;
    let lower = words.to_lowercase();
    let parts: Vec<_> = lower.split_whitespace().collect();
    if parts.is_empty() || !(1..=500).contains(&limit) {
        return Err(PyValueError::new_err(
            "search needs a word, and a limit from 1 to 500",
        ));
    }
    let mut sql=format!("SELECT r.* FROM broker_agents a JOIN broker_records r ON r.workspace=a.workspace WHERE a.key_sha256=? AND ({})",read_rule(py)?);
    let params = PyList::empty(py);
    params.append(s.getattr("_key")?)?;
    for part in parts {
        sql.push_str(r" AND lower(r.body) LIKE ? ESCAPE '\'");
        params.append(format!(
            "%{}%",
            part.replace('\\', r"\\")
                .replace('%', r"\%")
                .replace('_', r"\_")
        ))?;
    }
    sql.push_str(" ORDER BY r.seq DESC LIMIT ?");
    params.append(limit)?;
    params.insert(0, sql)?;
    let rows = s
        .getattr("_broker")?
        .call_method1("_all", PyTuple::new(py, params.iter())?)?;
    let result = PyList::empty(py);
    for row in rows.try_iter()? {
        result.append(s.call_method1("_record", (row?,))?)?;
    }
    Ok(result)
}
