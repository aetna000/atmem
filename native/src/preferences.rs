// Only resolve adjacent, explicit corrections. Audit order survives restarts
// and a missing record must break the chain, never expose an older choice.
use pyo3::prelude::*;

const ASK: &str = "Which option do you mean? Please name the one you prefer.";

#[derive(Debug, PartialEq)]
enum Intent {
    Choice {
        verb: String,
        value: String,
        topic: String,
        correction: bool,
    },
    Reference {
        first: bool,
    },
    Ambiguous,
}

fn parse(message: &str) -> Option<Intent> {
    if message.len() > 256 {
        return None;
    }
    let question = message.trim_end().ends_with('?');
    let text = message
        .trim()
        .trim_end_matches(['.', '!', '?'])
        .to_ascii_lowercase();
    let mut words = text.split_whitespace().collect::<Vec<_>>();
    let mut correction = false;
    while let Some(prefix) = words.first() {
        match prefix.trim_end_matches([',', '.', '!']) {
            "sorry" => (),
            "no" | "actually" => correction = true,
            _ => break,
        }
        words.remove(0);
    }
    let ["i", verb @ ("prefer" | "like"), rest @ ..] = words.as_slice() else {
        return None;
    };
    let rest = rest.strip_suffix(&["instead"]).map_or(rest, |r| {
        correction = true;
        r
    });
    let reference = rest.strip_prefix(&["the"]).unwrap_or(rest);
    let reference = match reference {
        [stem @ .., "better" | "more" | "best"] => stem,
        other => other,
    };
    // Named things such as Formula One are ordinary likes. Require a
    // demonstrative or an ordinal before treating "one" as a reference.
    let first = match reference {
        ["first" | "previous" | "former", "one" | "ones"] | ["former"] => Some(true),
        ["second" | "latter", "one" | "ones"] | ["latter"] => Some(false),
        ["that" | "it" | "this" | "first" | "second" | "previous" | "one"]
        | ["that" | "this" | "other" | "original" | "earlier" | "last" | "third" | "next", "one" | "ones"]
        | ["first" | "second" | "previous" | "other" | "original", "option" | "choice"] => {
            return Some(Intent::Ambiguous)
        }
        _ => None,
    };
    if let Some(first) = first {
        return Some(if question {
            Intent::Ambiguous
        } else {
            Intent::Reference { first }
        });
    }
    if question {
        return None;
    }
    // A common noun alone cannot establish a conflict (e.g. fast and blue).
    let [value, topic] = rest else {
        return None;
    };
    if !topic.bytes().all(|b| b.is_ascii_alphabetic())
        || !matches!(
            *value,
            "black"
                | "white"
                | "blue"
                | "red"
                | "green"
                | "yellow"
                | "orange"
                | "purple"
                | "brown"
                | "pink"
                | "grey"
                | "gray"
                | "silver"
                | "gold"
                | "teal"
        )
    {
        return None;
    }
    Some(Intent::Choice {
        verb: verb.to_string(),
        value: value.to_string(),
        topic: topic.to_string(),
        correction,
    })
}

impl Intent {
    fn replaces(&self, earlier: &Self) -> bool {
        matches!((self, earlier),
            (Self::Choice {verb, value, topic, correction: true},
             Self::Choice {verb: v, value: x, topic: t, ..})
            if verb == v && topic == t && value != x)
    }

    fn content(&self) -> Option<String> {
        match self {
            Self::Choice {
                verb, value, topic, ..
            } => Some(format!("User {verb}s {value} {topic}.")),
            _ => None,
        }
    }
}

struct Choice {
    id: String,
    content: String,
    intent: Intent,
    previous: Option<String>,
    replacement: Option<String>,
}

// Limit before filtering. A skipped, deleted, held, expired or foreign turn
// cannot silently disappear from the comparison. Never copy scoped metadata
// or turn a temporary preference into a permanent one.
const RECENT: &str = "
WITH recent AS (
    SELECT sequence, event_type, actor, record_id, json_extract(payload,'$.episode_id') AS ep
    FROM audit_log WHERE subject_id=?1 AND session_id=?2
    AND event_type IN ('episode.ingested','memory.record_created')
    ORDER BY sequence DESC LIMIT 4 OFFSET 1
)
SELECT a.event_type, a.actor, a.ep, e.message, r.id, r.content, r.status, r.supersedes_id,
       json_extract(r.raw,'$.superseded_by_id') AS replacement
FROM recent a
LEFT JOIN episodes e ON e.id=a.ep AND e.subject_id=?1 AND e.session_id=?2 AND e.source_type='user_message'
LEFT JOIN records r ON r.id=a.record_id AND r.subject_id=?1 AND r.episode_id=e.id
    AND r.source_session_id=?2 AND r.source_type='user_message' AND r.trust_tier='trusted_user'
    AND r.scope='user_private' AND r.fact_key IS NULL AND r.deleted_at IS NULL
    AND json_extract(r.raw,'$.agent_id') IS ?3 AND json_extract(r.raw,'$.expires_at') IS NULL
    AND json_extract(r.raw,'$.metadata') IS NULL
    AND NOT EXISTS (SELECT 1 FROM retrieval_exclusions x WHERE x.subject_id=r.subject_id AND x.record_id=r.id)
ORDER BY a.sequence DESC";

fn choice(
    rows: &Bound<'_, PyAny>,
    index: usize,
    actor: &str,
    status: &str,
) -> PyResult<Option<Choice>> {
    if rows.len()? < index + 2 {
        return Ok(None);
    }
    let row = rows.get_item(index)?;
    let episode = rows.get_item(index + 1)?;
    if !row.get_item("event_type")?.eq("memory.record_created")?
        || !episode.get_item("event_type")?.eq("episode.ingested")?
        || !episode.get_item("actor")?.eq(actor)?
        || !episode.get_item("ep")?.eq(row.get_item("ep")?)?
        || !row.get_item("status")?.eq(status)?
    {
        return Ok(None);
    }
    let Some(intent) = parse(&row.get_item("message")?.extract::<String>()?) else {
        return Ok(None);
    };
    let content: String = row.get_item("content")?.extract()?;
    if !intent
        .content()
        .is_some_and(|c| c.eq_ignore_ascii_case(&content))
    {
        return Ok(None);
    }
    Ok(Some(Choice {
        id: row.get_item("id")?.extract()?,
        content,
        intent,
        previous: row.get_item("supersedes_id")?.extract()?,
        replacement: row.get_item("replacement")?.extract()?,
    }))
}

type Revision = (Option<String>, Option<String>, Option<&'static str>);
const UNCHANGED: Revision = (None, None, None);
const CLARIFY: Revision = (None, None, Some(ASK));

#[pyfunction]
#[pyo3(signature=(store, subject, session, actor, agent, text, scoped))]
pub fn preference_revision(
    store: &Bound<'_, PyAny>,
    subject: &str,
    session: Option<&str>,
    actor: &str,
    agent: Option<&str>,
    text: &str,
    scoped: bool,
) -> PyResult<Revision> {
    let intent = match parse(text) {
        None
        | Some(Intent::Choice {
            correction: false, ..
        }) => return Ok(UNCHANGED),
        Some(Intent::Ambiguous) => return Ok(CLARIFY),
        Some(i) => i,
    };
    let fallback = if matches!(intent, Intent::Reference { .. }) {
        CLARIFY
    } else {
        UNCHANGED
    };
    let Some(session) = session.filter(|s| !s.trim().is_empty() && !scoped) else {
        return Ok(fallback);
    };
    let conn = store.getattr("_conn")?;
    let rows = conn
        .call_method1("execute", (RECENT, (subject, session, agent)))?
        .call_method0("fetchall")?;
    let Some(current) = choice(&rows, 0, actor, "active")? else {
        return Ok(fallback);
    };
    let content = if let Intent::Reference { first } = intent {
        let Some(old) = choice(&rows, 2, actor, "superseded")? else {
            return Ok(CLARIFY);
        };
        if current.previous.as_ref() != Some(&old.id)
            || old.replacement.as_ref() != Some(&current.id)
            || old.previous.is_some()
            || !current.intent.replaces(&old.intent)
        {
            return Ok(CLARIFY);
        }
        if !first {
            return Ok((Some(current.content), None, None));
        }
        old.content
    } else if intent.replaces(&current.intent) {
        // Two independent likes do not identify which one was corrected.
        if let Some(other) = choice(&rows, 2, actor, "active")? {
            if intent.replaces(&other.intent) {
                return Ok(CLARIFY);
            }
        }
        intent.content().unwrap()
    } else {
        return Ok(UNCHANGED);
    };
    // Ordinary deduplication spans a whole subject. Never return an ID
    // belonging to another conversation in response to an indirect choice.
    let normalized = store
        .py()
        .import("atmem.core.policy")?
        .call_method1("normalize_content", (&content,))?;
    let duplicate = conn.call_method1("execute", (
        "SELECT 1 FROM records WHERE subject_id=? AND content_normalized=? AND status='active' LIMIT 1",
        (subject, normalized),
    ))?.call_method0("fetchone")?;
    if !duplicate.is_none() {
        return Ok(CLARIFY);
    }
    Ok((Some(content), Some(current.id), None))
}
