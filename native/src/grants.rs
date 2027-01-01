// Both broker generations write the same recipient and block tables. Install
// their feed hooks in the database so even a running b1 writer participates.
use pyo3::prelude::*;

#[pyfunction]
pub fn install_grant_hooks(db: &Bound<'_, PyAny>, postgres: bool) -> PyResult<()> {
    let execute = |sql: &str| db.call_method1("execute", (sql,));
    execute("CREATE TABLE IF NOT EXISTS broker_initial_share (receipt TEXT PRIMARY KEY)")?;
    let direct = "UPDATE broker_workspaces SET last_seq=last_seq+1 WHERE name=(
            SELECT workspace FROM broker_records WHERE receipt=NEW.receipt);
        INSERT INTO broker_stream_grants(workspace,agent,seq,receipt)
            SELECT w.name,NEW.agent,w.last_seq,NEW.receipt FROM broker_workspaces w
            JOIN broker_records r ON r.workspace=w.name WHERE r.receipt=NEW.receipt
            ON CONFLICT(receipt,agent) DO UPDATE SET seq=excluded.seq;";
    // Queue restored entitlements even while read rights are suspended. Poll
    // still requires MAY_READ, so a suspended reader cannot see or skip them.
    let entitled: String = db
        .py()
        .import("atmem.broker.core")?
        .getattr("ENTITLED")?
        .extract()?;
    let unblock = format!(
        "INSERT INTO broker_stream_grants(workspace,agent,seq,receipt)
        SELECT w.name,a.name,w.last_seq + ROW_NUMBER() OVER (ORDER BY r.seq),r.receipt
        FROM broker_workspaces w JOIN broker_agents a ON a.workspace=w.name
        JOIN broker_records r ON r.workspace=w.name
        WHERE w.name=OLD.workspace AND a.name=OLD.agent AND r.target=OLD.target
          AND r.reach <> 'agents' AND ({})
        ON CONFLICT(receipt,agent) DO UPDATE SET seq=excluded.seq;
        UPDATE broker_workspaces SET last_seq=COALESCE((
            SELECT MAX(seq) FROM broker_stream_grants WHERE workspace=OLD.workspace
            AND agent=OLD.agent AND seq>last_seq),last_seq) WHERE name=OLD.workspace;",
        entitled
    );
    if postgres {
        execute("DROP TRIGGER IF EXISTS broker_unblocked ON broker_blocks")?;
    } else {
        execute("DROP TRIGGER IF EXISTS broker_unblocked")?;
    }
    let late = "NOT EXISTS (SELECT 1 FROM broker_initial_share WHERE receipt=NEW.receipt)";
    for (name, action, table, condition, body) in [
        (
            "broker_late_grant",
            "INSERT",
            "broker_recipients",
            late,
            direct,
        ),
        (
            "broker_unblocked_v2",
            "DELETE",
            "broker_blocks",
            "TRUE",
            unblock.as_str(),
        ),
    ] {
        if postgres {
            // Called in the serialized migration transaction.
            execute(&format!("CREATE OR REPLACE FUNCTION {name}_event() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN IF {condition} THEN {body} END IF; RETURN NULL; END; $$"))?;
            execute(&format!("DROP TRIGGER IF EXISTS {name} ON {table}"))?;
            execute(&format!(
                "CREATE TRIGGER {name} AFTER {action} ON {table}
                FOR EACH ROW EXECUTE FUNCTION {name}_event()"
            ))?;
        } else {
            execute(&format!(
                "CREATE TRIGGER IF NOT EXISTS {name} AFTER {action} ON {table}
                FOR EACH ROW WHEN {condition} BEGIN {body} END"
            ))?;
        }
    }
    Ok(())
}
