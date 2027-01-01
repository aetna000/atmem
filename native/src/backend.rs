use super::mode;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use std::{fs, path::PathBuf};

// b1 and b2 writers hold the global exclusive lock. Deliveries may share
// it, but only one transaction can lease or confirm a given agent's inbox.
// PostgreSQL's two-integer locks occupy a separate namespace. A hash
// collision only serializes two unrelated inboxes.
#[pyfunction]
pub fn lock_delivery(conn: &Bound<'_, PyAny>, key: &str) -> PyResult<()> {
    conn.call_method1(
        "execute",
        ("SELECT pg_advisory_xact_lock_shared(1827015181)",),
    )?;
    conn.call_method1(
        "execute",
        (
            "SELECT pg_advisory_xact_lock(1827015181, hashtext(%s))",
            (key,),
        ),
    )?;
    Ok(())
}

pub fn current(py: Python<'_>) -> PyResult<(PathBuf, String)> {
    let home: PathBuf = py
        .import("atmem.home.layout")?
        .call_method0("resolve_home")?
        .extract()?;
    Ok((home.clone(), mode(home, None)?))
}

#[pyfunction]
pub fn stream_mode(py: Python<'_>) -> PyResult<String> {
    let selected = current(py)?.1;
    if selected == "classic" {
        return Err(PyValueError::new_err(
            "enable streaming or distributed with atmem mode",
        ));
    }
    Ok(selected)
}

pub fn check_subscription(session: &Bound<'_, PyAny>) -> PyResult<()> {
    let py = session.py();
    if stream_mode(py)? == "distributed"
        && !session
            .getattr("_broker")?
            .is_instance(&py.import("atmem.broker")?.getattr("PostgresBroker")?)?
    {
        return Err(PyValueError::new_err(
            "distributed subscriptions require a PostgreSQL broker",
        ));
    }
    Ok(())
}

#[pyfunction]
pub fn broker_route(
    py: Python<'_>,
    path: Option<PathBuf>,
    postgres: bool,
    action: &str,
) -> PyResult<Option<PathBuf>> {
    let (home, selected) = current(py)?;
    match selected.as_str() {
        "classic" if action == "watch" => Err(PyValueError::new_err(
            "select streaming or distributed with atmem mode first",
        )),
        "distributed" if path.is_some() => Err(PyValueError::new_err(
            "distributed mode uses ATMEM_BROKER_DSN",
        )),
        "distributed" => Ok(None),
        _ if postgres => Ok(None),
        _ if path.is_some() => Ok(path),
        "streaming" => {
            let dir = home.join("broker");
            if action == "create" {
                let mut builder = fs::DirBuilder::new();
                builder.recursive(true);
                #[cfg(unix)]
                {
                    use std::os::unix::fs::DirBuilderExt;
                    builder.mode(0o700);
                }
                builder.create(&dir)?;
            }
            Ok(Some(dir.join("streaming.db")))
        }
        _ => Err(PyValueError::new_err(
            "specify --db or --postgres for the Classic broker",
        )),
    }
}

#[pyfunction]
#[pyo3(signature=(session, after=0, query=None, threshold=0.6))]
pub fn events<'py>(
    py: Python<'py>,
    session: Py<PyAny>,
    after: i64,
    query: Option<&str>,
    threshold: f64,
) -> PyResult<Bound<'py, pyo3::types::PyDict>> {
    let mut stream = super::Subscription::new(py, session, after, query, threshold)?;
    let result = pyo3::types::PyDict::new(py);
    result.set_item("events", stream.poll(py)?)?;
    result.set_item("cursor", stream.cursor)?;
    Ok(result)
}
