# AtBot 0.1.3

The companion release pairs with AtMem 2.3.18 for agent-first CLI/API/MCP setup.
It corrects outdated candidate labels, installation commands and compatibility
guidance. Provider behavior remains compatible with AtBot 0.1.2; model execution
and provider credentials stay on the user's infrastructure.

```sh
python -m pip install --upgrade atmem-atbot==0.1.3
atbot --version
```

Installing AtMem 2.3.18 selects this companion automatically. Existing provider
configuration and memory ownership remain unchanged. Command and remote-model
providers remain explicit opt-ins. The companion proposes and ranks; AtMem
authorizes and stores. No hosted agent or model worker is provisioned.

Validation includes the companion suite, installed-wheel dependency checks and
the paired 20-scenario Windows/macOS/Linux release qualification. These are not
claims that the separate production 100-case acceptance campaign is complete.
