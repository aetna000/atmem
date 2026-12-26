# AtMem OpenClaw bridge

This npm package connects OpenClaw to AtMem. AtMem installs it for you.

AtMem 2.9.4b2 pairs with bridge 2.9.4-beta.2.

Install AtMem and let it set up the bridge:

```bash
python -m pip install --upgrade atmem==2.9.4b2
atmem openclaw install
```

The installer pins the matching OpenClaw bridge, binds the exact `atmem` executable, copies existing OpenClaw memory, configures shadow mode, restarts the gateway and verifies the loaded plugin. Installing the npm package by hand skips these steps.

The bridge also supports AtMem's optional delegated context-provider mode. It
supplies authenticated owner/workspace bindings, contributes a verified result
as exactly one `prependContext` segment, confirms that segment at `llm_input`,
and suppresses native AtMem recall for the turn. Delegation is enabled only by
an AtMem registration; the bridge's `delegatedContext.userId` is an identity
mapping, not an activation switch.

Existing OpenClaw owners run `atmem openclaw upgrade` after upgrading the Python
package. This preserves the current memory mode and migration, verifies the new
bridge with a self-test flight, and rolls back the bridge on failure.

The bridge includes exact task-context delivery, the shared
calibrated retrieval decision, and delegated context correlation. When the host
supplies `taskId` in hook context, the bridge requests only that governed task,
checks its byte digest, contributes it separately from recalled memory, and
confirms exposure. With no `taskId`, task delivery stays off and existing
memory works as usual. The bridge reports guard findings and lets OpenClaw continue.

In shadow mode the bridge observes native-memory changes without injecting AtMem context. In active mode it exposes compatible memory search/get tools, model-semantic capture, bounded recall and native-path protection. `atmem control restore` restores the saved OpenClaw configuration and native memory.

The bridge also supplies Agent Black Box hooks. With default full capture it sends
exact host-observed prompts, model boundaries, tool arguments/results and supported
multimodal parts into AtMem's encrypted evidence vault, alongside digest-bound
lifecycle metadata. You can switch to metadata only, or turn the recorder off. See the
[Agent Black Box guide](../../docs/agent-blackbox.md).

See the repository [OpenClaw setup](../../docs/openclaw-setup.md) and [control-plane guarantees](../../docs/control-plane.md).


### Identity and tool records

In delegated mode the user must be the owner (`senderIsOwner: true`). `requireOwner: false` does not switch that check
off. A dedicated local CLI process can use the
[isolated mapping configuration](../../docs/delegated-context-provider.md#isolated-local-cli-identity) with the
matching workspace, agent and session. It needs a private state directory and an `agent --local` process without shared
channels. Turns from shared channels or other users are refused.

Each tool result is matched to its request by ID, tool, turn and scope. A run with a missing result is marked
`incomplete_evidence`. A run where a tool failed ends as `completed_with_tool_errors`.

### Recall settings

A memory is added to a message only when it answers the message directly (`recall.requireDirectSupport: true`). Set it to
`false` to also allow weaker matches. `persona.enabled: true` adds the user's persona to every message; it is off by
default. Searching memory works with either setting.
