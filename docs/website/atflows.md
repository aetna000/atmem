# AtFlows observability companion

[AtFlows](https://github.com/aetna000/atflows) shows your model calls, logs, tokens and costs on your own computer. AtMem keeps the memory and the encrypted record of each run. You can open both with one sign-in.

Install the optional AtFlows 0.1.8 companion with
`python -m pip install "atmem[atflows]==2.9.4b1"`. Installing the package alone does not run a server or
start collecting telemetry. Bun 1.1+ is needed to run AtFlows. If compatible
Bun is absent, `atmem init --with-atflows` tells you, downloads the official version, checks its SHA-256 and keeps
it under `~/.atmem/runtime/bun`. Your `PATH` stays as it is.

AtFlows opens in light mode, and you can switch to dark. Its sign-in and backups are readable only by your own user account.
On Windows, use WSL for the Hermes integration.

## Start local dashboards

```bash
atmem init --with-atflows
atmem status
```

**Activity → Resume work** shows workflow attempts and reported costs. Connect it with the
[continuity guide](../continuity.md). **Activity → Timeline** groups the latest 100 matching events by tool, service, model,
type or hour; select a bar to narrow the list. **Analytics** has daily token and cost charts. When a price is unknown,
AtFlows says so instead of showing zero.

`atmem init --with-atflows` starts the AtMem dashboard and an AtFlows instance using AtMem-owned sign-in. `atmem status` reports the actual dashboard and proxy URLs and clear errors if a companion is unavailable. It also reports an independently started AtFlows instance rather than taking it over. Initializing again keeps existing data and credentials. AtFlows shows a link back to AtMem in delegated mode; AtMem shows the validated healthy local AtFlows link in its persistent top navigation.

Connect a supported client explicitly to AtFlows' OTLP endpoint or model proxy; installing or initializing AtMem alone does not forward traces.

## One account for both dashboards

AtMem-managed startup configures this automatically. For a separately started AtFlows instance, start the AtMem dashboard first and use its actual numeric-loopback URL. Use `atflows init` on first setup, then `atflows start` on subsequent starts:

```bash
export ATFLOWS_ATMEM_AUTH_URL=http://127.0.0.1:8768  # use the URL from atmem status
atflows start
```

Keep the variable set for every AtFlows start; delegated mode is read at startup. Open both dashboards with `127.0.0.1`. Sign in at AtMem. AtFlows verifies the live AtMem session and role on protected requests, so revocation and account disablement take effect without a second user database. AtMem manages users and passwords; AtFlows' local user controls are hidden. Removing the setting and restarting AtFlows restores its standalone accounts. See [AtFlows access documentation](https://github.com/aetna000/atflows/blob/main/docs/users-and-access.md).

## Review a linked session

Use the run and session IDs from the recorded run. Set `START_MS` and `END_MS` to the start and end of its time window in Unix epoch milliseconds.

```bash
atmem atflows review RUN_ID --session-id SESSION_ID \
  --since-ms "$START_MS" --until-ms "$END_MS" \
  --base-url http://127.0.0.1:1337
```

This only reads. AtMem requires authorized evidence access and checks an exact session link in the selected run. A delegated AtFlows dashboard uses the same AtMem account credentials; standalone AtFlows uses its Administrator password. The report lists the errors AtFlows recorded in that session. Use the [compatibility and upgrades guide](compatibility.md) when changing package versions.
