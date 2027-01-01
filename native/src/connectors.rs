use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList, PyString};

fn screen(value: &Bound<'_, PyAny>, checker: &Bound<'_, PyAny>) -> PyResult<()> {
    if value.is_instance_of::<PyString>() {
        if !checker
            .call1((value,))?
            .getattr("admissible")?
            .is_truthy()?
        {
            return Err(PyValueError::new_err("untrusted Kafka content refused"));
        }
    } else if let Ok(obj) = value.cast::<PyDict>() {
        for (key, item) in obj.iter() {
            screen(&key, checker)?;
            screen(&item, checker)?;
        }
    } else if let Ok(items) = value.cast::<PyList>() {
        for item in items.iter() {
            screen(&item, checker)?;
        }
    }
    Ok(())
}

#[pyfunction]
pub fn ingest_kafka<'py>(
    source: &Bound<'py, PyAny>,
    msg: &Bound<'py, PyAny>,
) -> PyResult<Bound<'py, PyAny>> {
    let py = source.py();
    let topic = source.getattr("topic")?;
    if msg.call_method0("error")?.is_truthy()? || !msg.call_method0("topic")?.eq(&topic)? {
        return Err(PyRuntimeError::new_err(
            "Kafka poll failed or returned an unexpected topic",
        ));
    }
    let raw = msg.call_method0("value")?;
    if raw.is_none() || raw.len()? == 0 || raw.len()? > 65_536 {
        return Err(PyValueError::new_err("missing or oversized Kafka value"));
    }
    let json = py.import("json")?;
    let body = json.call_method1("loads", (raw.call_method1("decode", ("utf-8",))?,))?;
    screen(
        &body,
        &py.import("atmem.extract.validation")?
            .getattr("screen_content")?,
    )?;
    let position = json.call_method1(
        "dumps",
        ((
            topic,
            msg.call_method0("partition")?,
            msg.call_method0("offset")?,
        ),),
    )?;
    let digest = py
        .import("hashlib")?
        .call_method1("sha256", (position.call_method0("encode")?,))?
        .call_method0("hexdigest")?;
    let kw = PyDict::new(py);
    kw.set_item("agents", source.getattr("agents")?)?;
    kw.set_item("request_id", format!("kafka:{digest}"))?;
    let receipt = source
        .getattr("writer")?
        .call_method("share", (body,), Some(&kw))?;
    let args = PyDict::new(py);
    args.set_item("message", msg)?;
    args.set_item("asynchronous", false)?;
    let offsets = source
        .getattr("consumer")?
        .call_method("commit", (), Some(&args))?;
    if !offsets.is_truthy()? {
        return Err(PyRuntimeError::new_err("Kafka offset commit failed"));
    }
    for row in offsets.try_iter()? {
        if row?.getattr("error")?.is_truthy()? {
            return Err(PyRuntimeError::new_err("Kafka offset commit failed"));
        }
    }
    Ok(receipt)
}

#[pyfunction]
pub fn jetstream_notice<'py>(
    py: Python<'py>,
    subject: &str,
    receipt: &str,
) -> PyResult<(Bound<'py, PyBytes>, Bound<'py, PyDict>)> {
    let headers = PyDict::new(py);
    headers.set_item("Nats-Msg-Id", format!("{subject}:{receipt}"))?;
    Ok((PyBytes::new(py, receipt.as_bytes()), headers))
}

#[pyfunction]
pub fn check_ack(ack: &Bound<'_, PyAny>, stream: &str) -> PyResult<()> {
    if ack.getattr("stream")?.extract::<String>()? != stream || !ack.getattr("seq")?.is_truthy()? {
        return Err(PyRuntimeError::new_err("JetStream delivery unconfirmed"));
    }
    Ok(())
}

#[pyfunction]
pub fn probe<'py>(
    callback: &Bound<'py, PyAny>,
    argument: &Bound<'py, PyAny>,
) -> PyResult<(Bound<'py, PyAny>, bool)> {
    let py = callback.py();
    match callback.call1((argument,)) {
        Ok(value) => Ok((value, false)),
        Err(err) if err.is_instance(py, &py.import("subprocess")?.getattr("TimeoutExpired")?) => {
            Ok((py.None().into_bound(py), true))
        }
        Err(err) => Err(err),
    }
}
