use super::refused;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

#[pyfunction]
pub fn create_workspace(b: &Bound<'_, PyAny>, name: &str) -> PyResult<()> {
    if !b
        .call_method1(
            "_one",
            ("SELECT 1 FROM broker_workspaces WHERE name=?", name),
        )?
        .is_none()
    {
        return Err(PyValueError::new_err(format!(
            "workspace {name} already exists"
        )));
    }
    b.getattr("_db")?.call_method1(
        "execute",
        ("INSERT INTO broker_workspaces VALUES (?,0)", (name,)),
    )?;
    Ok(())
}

#[pyfunction]
pub fn enrol(
    b: &Bound<'_, PyAny>,
    workspace: &str,
    name: &str,
    rights: Vec<String>,
    group: Option<&str>,
) -> PyResult<String> {
    let seq = b.call_method1("_last_seq", (workspace,))?;
    if !b
        .call_method1(
            "_one",
            (
                "SELECT 1 FROM broker_agents WHERE workspace=? AND name=?",
                workspace,
                name,
            ),
        )?
        .is_none()
    {
        return Err(PyValueError::new_err(format!(
            "{name} was already used in this workspace; choose another name"
        )));
    }
    let token: String = b
        .py()
        .import("secrets")?
        .call_method1("token_urlsafe", (32,))?
        .extract()?;
    let key = format!("atb_{token}");
    let digest = b
        .py()
        .import("atmem.broker.core")?
        .call_method1("_digest", (&key,))?;
    let granted = |r: &str| i32::from(rights.iter().any(|s| s == r));
    b.getattr("_db")?.call_method1(
        "execute",
        (
            "INSERT INTO broker_agents VALUES (?,?,?,?,?,?,?,?,?)",
            (
                workspace,
                name,
                digest,
                granted("read"),
                granted("write"),
                granted("share"),
                granted("admin"),
                group,
                seq,
            ),
        ),
    )?;
    Ok(key)
}

#[pyfunction]
pub fn revoke(b: &Bound<'_, PyAny>, workspace: &str, name: &str) -> PyResult<()> {
    let done = b.getattr("_db")?.call_method1(
        "execute",
        (
            "UPDATE broker_agents SET key_sha256=NULL WHERE workspace=? AND name=?",
            (workspace, name),
        ),
    )?;
    if done.getattr("rowcount")?.extract::<i64>()? != 1 {
        return Err(PyValueError::new_err(format!("no agent named {name}")));
    }
    Ok(())
}

#[pyfunction]
pub fn identity<'py>(s: &Bound<'py, PyAny>, right: Option<&str>) -> PyResult<Bound<'py, PyAny>> {
    let me = s.getattr("_broker")?.call_method1(
        "_one",
        (
            "SELECT * FROM broker_agents WHERE key_sha256=?",
            s.getattr("_key")?,
        ),
    )?;
    if me.is_none() {
        return Err(refused(s.py(), "this key is not valid")?);
    }
    if let Some(r) = right {
        if !me.get_item(format!("can_{r}"))?.is_truthy()? {
            return Err(refused(
                s.py(),
                &format!("{} has no right to {r}", me.get_item("name")?),
            )?);
        }
    }
    Ok(me)
}
