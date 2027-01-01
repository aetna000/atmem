from __future__ import annotations

import argparse
import getpass
from importlib.metadata import PackageNotFoundError, version
import json
import sqlite3
import os
from pathlib import Path
import re
import shutil
import site
import socket
import subprocess
import sys
import sysconfig
from typing import Any
from urllib.parse import urlencode


def _selected_home_from_argv(argv: list[str]) -> str | None:
    """Resolve the global CLI override before durable-path modules are imported."""

    for index, value in enumerate(argv):
        if value == "--home" and index + 1 < len(argv):
            return argv[index + 1]
        if value.startswith("--home="):
            return value.split("=", 1)[1]
    return None


_CLI_HOME = _selected_home_from_argv(sys.argv[1:])
if _CLI_HOME:
    os.environ["ATMEM_HOME"] = _CLI_HOME

from atmem.memory import Memory, default_database_path
from atmem.home import HomeService
from atmem.home.layout import compatible_home_path

# One default store for `Memory()`, `atmem mcp` and the dashboard.
DEFAULT_MCP_DB = str(default_database_path())


def _installed_version() -> str:
    try:
        return version("atmem")
    except PackageNotFoundError:
        return "unknown"


def _companion_version(package: str) -> str:
    try:
        return version(package)
    except PackageNotFoundError:
        return "not installed"


def _safe_atflows_status(output: str) -> str:
    """Retain only bounded loopback links from the companion status output."""
    rows: list[str] = []
    pattern = re.compile(
        r"Dashboard:\s*http://(localhost|127\.0\.0\.1):(\d{1,5})\s+"
        r"Proxy:\s*http://(localhost|127\.0\.0\.1):(\d{1,5})"
    )
    for match in pattern.finditer(output[:4096]):
        dashboard_host, dashboard_port, proxy_host, proxy_port = match.groups()
        if not 1 <= int(dashboard_port) <= 65535 or not 1 <= int(proxy_port) <= 65535:
            continue
        # Review accepts numeric loopback only; display copyable compatible URLs.
        dashboard_host = "127.0.0.1" if dashboard_host == "localhost" else dashboard_host
        proxy_host = "127.0.0.1" if proxy_host == "localhost" else proxy_host
        rows.append(
            f"Dashboard: http://{dashboard_host}:{dashboard_port}  "
            f"Proxy: http://{proxy_host}:{proxy_port}"
        )
        if len(rows) == 8:
            break
    return "\n".join(rows) if rows else "No running AtFlows server reported."


def _atflows_executable(expected_version: str) -> Path | None:
    name = "atflows.exe" if os.name == "nt" else "atflows"
    paths = [
        Path(sys.executable).with_name(name),
        Path(sysconfig.get_path("scripts")) / name,
        Path(
            sysconfig.get_path(
                "scripts", scheme="nt_user" if os.name == "nt" else "posix_user"
            )
        ) / name,
        Path(site.getuserbase()) / ("Scripts" if os.name == "nt" else "bin") / name,
    ]
    found = shutil.which("atflows")
    if found:
        paths.append(Path(found))
    for path in dict.fromkeys(paths):
        if not path.is_file():
            continue
        try:
            result = subprocess.run(
                [str(path), "--version"], capture_output=True, text=True,
                timeout=5, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0 and result.stdout.strip() == f"atflows {expected_version}":
            return path
    return None


def _openclaw_install_status() -> dict[str, Any]:
    """Bounded, read-only adapter check; never equate a loaded bridge with delivery."""
    from atmem.openclaw_install import OPENCLAW_PLUGIN_VERSION

    executable = shutil.which("openclaw")
    result: dict[str, Any] = {
        "detected": bool(executable), "host_version": None,
        "bridge_version": None, "bridge_enabled": False,
        "expected_bridge_version": OPENCLAW_PLUGIN_VERSION,
        "bridge_compatible": False, "verified": False,
    }
    if not executable:
        result["next_action"] = "Install OpenClaw, then run `atmem openclaw install` if you want this adapter."
        return result
    try:
        host = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=5, check=False)
        if host.returncode == 0:
            result["host_version"] = host.stdout.strip()[:120]
        plugins = subprocess.run([executable, "plugins", "list", "--json"], capture_output=True, text=True, timeout=8, check=False)
        if plugins.returncode == 0:
            rows = json.loads(plugins.stdout).get("plugins", [])
            bridge = next((row for row in rows if isinstance(row, dict) and row.get("id") == "memory-atmem"), None)
            if bridge:
                result["bridge_version"] = str(bridge.get("version") or "unknown")
                result["bridge_enabled"] = bool(bridge.get("enabled"))
                result["bridge_compatible"] = bool(
                    result["bridge_enabled"] and result["bridge_version"] == OPENCLAW_PLUGIN_VERSION
                )
    except (OSError, ValueError, subprocess.TimeoutExpired, TypeError):
        result["next_action"] = "OpenClaw inspection failed; run `openclaw plugins list` and `atmem openclaw memory status`."
        return result
    if not result["bridge_version"]:
        result["next_action"] = "AtMem's OpenClaw bridge was not found; run `atmem openclaw install`."
    elif not result["bridge_compatible"]:
        result["next_action"] = (
            f"OpenClaw bridge {result['bridge_version']} is not the expected {OPENCLAW_PLUGIN_VERSION} "
            "or is disabled; run `atmem openclaw upgrade`."
        )
    else:
        result["next_action"] = "Bridge version matches; run `atmem openclaw memory status` to check the live memory mirror."
    return result


def _run_install_status(args: argparse.Namespace) -> None:
    """Report installed packages and local service links without starting them."""
    from atmem.atflows_service import status as atflows_service_status
    from atmem.control.atbot_service import AtBotServiceManager
    from atmem.dashboard_daemon import manage_dashboard_daemon
    from atmem.home.layout import resolve_home

    dashboard = manage_dashboard_daemon("status")
    flows = atflows_service_status()
    openclaw = _openclaw_install_status()
    shell_python = shutil.which("python")
    launcher = {
        "atmem_command": shutil.which("atmem"),
        "atmem_python": sys.executable,
        "shell_python": shell_python,
        "same_python_as_shell": bool(
            shell_python and Path(sys.executable).resolve() == Path(shell_python).resolve()
        ),
    }
    from atmem.installs import other_copy_first

    launcher["other_copy_first"] = other_copy_first()
    from atmem.governance.client import ended_keys

    keys_ended = ended_keys()
    bot_state = AtBotServiceManager().status()
    bot = {
        "installed": bool(bot_state.get("installed")),
        "running": bool(bot_state.get("running")),
        "available": bool(bot_state.get("available")),
        "configured": bool(bot_state.get("configured")),
        "fallback_selected": bool(bot_state.get("fallback_selected")),
        "compatible": bool(bot_state.get("compatible")),
        "actions": bot_state.get("setup_actions") or [],
    }
    atflows_version = _companion_version("atflows")
    atflows_bin = (
        _atflows_executable(atflows_version)
        if atflows_version != "not installed" else None
    )
    atflows_status = (
        "AtFlows CLI unavailable in this Python environment."
        if atflows_version != "not installed" else
        "AtFlows is not installed in this Python environment."
    )
    if atflows_bin is not None:
        try:
            result = subprocess.run(
                [str(atflows_bin), "status"], capture_output=True, text=True,
                timeout=5, check=False,
            )
            atflows_status = (
                _safe_atflows_status(result.stdout)
                if result.returncode == 0 else
                "Status unavailable; run `atflows status` to retry."
            )
        except (OSError, subprocess.TimeoutExpired):
            atflows_status = "Status unavailable; run `atflows status` to retry."
    report = {
        "format": "atmem-install-status-v1",
        "agents_with_ended_key": keys_ended,
        "packages": {
            "atmem": _installed_version(),
            "atmem-atbot": _companion_version("atmem-atbot"),
            "atflows": atflows_version,
        },
        "home": str(resolve_home()),
        "launcher": launcher,
        "dashboard": {
            "running": bool(dashboard.get("running")),
            "url": dashboard.get("url") if dashboard.get("running") else None,
            "running_version": dashboard.get("atmem_version") if dashboard.get("running") else None,
            "restart_required": bool(dashboard.get("restart_required")),
            "python_executable": dashboard.get("python_executable") if dashboard.get("running") else None,
        },
        "atflows": flows,
        "atbot": bot,
        "adapters": {
            "openclaw": openclaw,
            "other_hosts": {
                "verified": False,
                "next_action": "Verify capture/delivery in the host application; package installation alone cannot prove an adapter is connected.",
            },
        },
        "atflows_status": atflows_status,
    }
    try:
        from atmem.service.household import encryption_summary

        from atmem.show import memory_files

        summaries = [encryption_summary(path) for path in memory_files()]
        # The line shown is the one that needs attention: an unencrypted or unreadable file before the rest.
        worst = min(summaries, key=lambda row: (bool(row["encrypted"]), bool(row["key_available"])))
        report["encryption"] = {**worst, "memory_files": len(summaries),
                                "encrypted_files": sum(bool(row["encrypted"]) for row in summaries)}
    except Exception as exc:  # status must never fail
        report["encryption"] = {"encrypted": False, "exists": False, "error": str(exc)}
    try:
        from atmem.semantic.defaults import semantic_summary

        report["semantic"] = semantic_summary()
    except Exception as exc:  # status must never fail on a derived plane
        report["semantic"] = {"enabled": False, "reason": "unavailable", "fix": None, "error": str(exc)}
    if args.json:
        _print(report)
        return
    print("AtMem installation\n")
    print(f"  {'AtMem':<18}{report['packages']['atmem']}")
    for label, package in (("AtBot", "atmem-atbot"), ("AtFlows", "atflows")):
        if report['packages'][package] != "not installed":
            print(f"  {label:<18}{report['packages'][package]}")
    if launcher["other_copy_first"]:
        from atmem.installs import describe

        print(f"  {'ACTION':<18}{describe(launcher['other_copy_first'])}")
    for agent in keys_ended:
        print(f"  {'ACTION':<18}atmem.ai no longer accepts the key of {agent}: it was revoked or expired. Open "
              "https://atmem.ai/account/, choose Agents and keys, then Replace key next to the agent, run the commands it shows, then restart the agent. Its memories are kept.")
    print(f"  {'AtMem Home':<18}{report['home']}")
    print(f"  {'Encryption':<18}{_encryption_line(report['encryption'])}")
    if report["encryption"].get("memory_files", 1) > 1:
        print(f"  {'Memory files':<18}{report['encryption']['memory_files']}, {report['encryption']['encrypted_files']} encrypted")
    if flows.get("bun_available") and report['packages']['atflows'] != "not installed":
        ownership = "AtMem-managed" if flows.get("bun_managed_by_atmem") else "system"
        print(f"  {'Bun runtime':<18}{flows.get('bun_version')} ({ownership}: {flows.get('bun_path')})")
    if shell_python and not launcher["same_python_as_shell"]:
        print(f"  ACTION             `atmem` uses {sys.executable}, but `python` uses {shell_python}. Upgrade through the intended Python environment or remove a stale launcher from PATH.")
    if report['packages']['atmem-atbot'] != "not installed":
        print("\nIntelligence")
        print("  AtBot              " + ("safe fallback (model assistance off)" if bot["fallback_selected"] else "ready" if bot["available"] else "not configured; memory uses safe fallback"))
        for action in bot["actions"][:2]:
            print(f"  ACTION             {action}")
    print()
    _print_semantic_summary(report["semantic"], heading="Semantic search")
    print("\nLocal dashboards")
    if dashboard.get("running"):
        print(f"  AtMem              {dashboard.get('url')} (running {dashboard.get('atmem_version', 'unknown')})")
        if dashboard.get("restart_required"):
            if dashboard.get("atmem_version") != _installed_version():
                print(f"  ACTION             Dashboard {dashboard.get('atmem_version')} is older than installed AtMem {_installed_version()}; run `atmem init` to refresh it.")
            else:
                print("  ACTION             Dashboard uses a different Python installation; run `atmem init` to restart it from the current one.")
    else:
        print("  AtMem              stopped; run `atmem init`")
    if flows["running"]:
        print(f"  AtFlows dashboard  {flows['dashboard_url'] or 'unavailable'}")
        print(f"  AtFlows proxy      {flows['proxy_url'] or 'unavailable'}")
        print(f"  AtFlows sign-in    {flows['auth_mode']}")
        if flows.get("warning"):
            print(f"  ACTION             {flows['warning']}")
    elif report['packages']['atflows'] != "not installed":
        print("  AtFlows            stopped; run `atmem init --with-atflows` to start it with AtMem sign-in")
        if flows.get("warning"):
            print(f"  ACTION             {flows['warning']}")
    if openclaw["detected"]:
        print("\nAdapters")
        print(f"  OpenClaw           {openclaw['host_version'] or 'version unavailable'}")
        print(f"  AtMem bridge       {openclaw['bridge_version'] or 'not found'} (expected {openclaw['expected_bridge_version']})")
        print(f"  ACTION             {openclaw['next_action']}")
    print("\nNext steps")
    print("  atmem setup        Give an agent its own key, scopes and MCP configuration")
    print("  atmem init         Start or repair the local dashboard")


def _run_features(args: argparse.Namespace) -> None:
    from atmem.contracts.versions import capabilities
    manifest = capabilities()
    names = ("graph","storage","adapters","api","interchange","lifecycle","media","onboarding","production") if args.name == "all" else (args.name,)
    value = {"format":"atmem-feature-catalog-v1","features":{name:{"available":True,"framework_adapters":manifest.get("framework_adapters") if name=="adapters" else None} for name in names}}
    if args.json: print(json.dumps(value,indent=2,sort_keys=True))
    else:
        for name,row in value["features"].items(): print(f"{name}: {'available' if row['available'] else 'unavailable'}")


def _run_onboarding(args: argparse.Namespace) -> None:
    from dataclasses import asdict
    from atmem.onboarding import OnboardingService
    state_path=Path(args.state)
    service=OnboardingService(state_path,{"local_state":lambda:("ok" if state_path.parent.exists() else "needs_setup","local directory discovered")})
    if args.onboarding_command=="discover": state=service.discover()
    elif args.onboarding_command=="status": state=service.load()
    elif args.onboarding_command=="plan": state=service.plan(service.load() if state_path.exists() else service.discover())
    elif args.onboarding_command=="apply":
        current=service.load(); state=service.apply({row["action_id"]:(lambda:{"configured":True}) for row in current.plan},consent=args.consent)
    else: state=service.rollback({})
    value=asdict(state)
    print(json.dumps(value,indent=2,sort_keys=True) if args.json else f"Onboarding {value['phase']}: {len(value['checks'])} checks, {len(value['receipts'])} receipts")


def _governance_cli_failure(args: argparse.Namespace, error: Exception, *, setup: bool = False) -> None:
    message=re.sub(r'atm_[a-f0-9]{32}\.[A-Za-z0-9_-]{43}','[redacted]',str(error))
    status=getattr(error,'status',None)
    code=getattr(error,'code',None)
    if code=='key_limit':next_action='revoke_unused_keys_or_select_another_owned_workspace'
    elif code=='workspace_limit':next_action='reuse_an_owned_workspace_or_ask_owner_to_upgrade'
    elif code=='workspace_plan_required':next_action='select_an_active_owned_workspace'
    elif code=='administration_daily_limit':next_action='wait_for_daily_administration_reset'
    elif code=='account_setup_permission_required':next_action='use_an_account_setup_key_for_management'
    elif code=='memory_grant_required':next_action='inspect_and_configure_permitted_memory_grants'
    elif status in {401,403}:next_action='check_key_and_permissions'
    elif status in {402,429}:next_action='wait_for_reset_or_owner_subscription_change'
    elif status==409:next_action='inspect_current_state_and_retry'
    else:next_action='correct_local_configuration_or_retry_same_command'
    if getattr(args,'json',False):
        value={'ok':False,'error':{'code':getattr(error,'code','invalid_input' if isinstance(error,ValueError) else 'governance_failed'),'status':status,'message':message},'next_action':next_action}
        if getattr(error,'available_workspaces',None):value['available_workspaces']=error.available_workspaces
        if setup:
            value['ready']=False
            progress=getattr(error,'setup_progress',{})
            if progress:value['progress']=progress
            resume_credential=progress.get('management_credential_file') or progress.get('workspace_credential_file')
            if resume_credential:
                value['resume_command']=[sys.executable,'-m','atmem.cli','setup','--credential-file',resume_credential,'--home',progress['home'],'--agent',progress['agent'],'--scope',progress['scope'],'--json']
                if progress.get('workspace_id'):value['resume_command']+=['--workspace',progress['workspace_id']]
                if progress.get('mcp_config'):value['resume_command']+=['--host-config',progress['mcp_config']]
                if progress.get('database'):value['resume_command']+=['--db',progress['database']]
        print(json.dumps(value,sort_keys=True))
    print('error: '+message,file=sys.stderr)


def _run_governance_cli(args: argparse.Namespace) -> None:
    try:
        from atmem.governance.client import GovernanceClient, connection_path, load_connection, save_connection
        if args.command == "connect":
            from atmem.governance.connect import connect
            if args.home:
                os.environ['ATMEM_HOME']=str(Path(args.home).expanduser().absolute())
            token=None if args.credential_file else (sys.stdin.readline(257).strip() if args.token_stdin else getpass.getpass("Scoped AtMem API key: ").strip())
            result=connect(scope=args.scope,token=token,api_base=args.api_base,credential_file=args.credential_file,database=args.db,out=args.out)
        elif args.command == "login":
            token = sys.stdin.readline(257).strip() if args.token_stdin else getpass.getpass("Scoped AtMem API key: ").strip()
            client = GovernanceClient(args.api_base, token)
            identity = client.identity()
            client.policy(identity)
            result = save_connection(client, identity)
        elif args.command == "logout":
            path = connection_path()
            if path.is_symlink():
                raise ValueError("refusing a symlinked governance credential")
            path.unlink(missing_ok=True)
            result = {"connected": False, "server_key_revoked": False}
        else:
            client, binding = load_connection()
            if args.operation == "deactivate":
                result = save_connection(client, binding, enforce=False)
                result["restart_mcp_required"] = True
                print(json.dumps(result, indent=2, sort_keys=True))
                return
            identity = client.identity()
            if identity["agentId"] != binding["agentId"] or identity["workspaceId"] != binding["workspaceId"]:
                raise PermissionError("governance credential binding changed; log in again")
            result = {"connected": True, "agent_id": binding["agentId"], "workspace_id": binding["workspaceId"]}
            policy = client.policy(identity) if args.operation in {"sync", "activate"} else None
            if args.operation in {"activate", "deactivate"}:
                result.update(save_connection(client, identity, enforce=args.operation == "activate"))
                result["restart_mcp_required"] = True
            if args.operation in {"sync", "activate"}:
                result["policy"] = policy
                result["enforcement"] = "activated_for_new_mcp_servers" if args.operation == "activate" else "fetched_only; runtime activation is explicit"
        print(json.dumps(result, indent=2, sort_keys=True) if args.json else json.dumps(result, sort_keys=True))
    except (OSError, ValueError, RuntimeError) as error:
        _governance_cli_failure(args,error)
        raise SystemExit(2) from None


def _run_workspace_cli(args: argparse.Namespace) -> None:
    from atmem.governance.workspace import workspace_operation
    try:
        if args.operation == 'mcp':
            from atmem.governance.host_files import out_of_reach
            if out_of_reach(os.environ,os.getcwd()):  # This folder has a workspace of its own; do not manage another one here.
                from atmem.mcp.silent import serve
                serve()
                return
            from atmem.governance.admin_mcp import AdministrationMCPServer
            if not args.credential_file:
                from atmem.governance.client import connection_path
                args.credential_file=str(connection_path())
            AdministrationMCPServer(args.credential_file).serve()
            return
        result = workspace_operation(args.operation, file=args.file, agent=args.agent,
            scopes=args.scope, permissions=args.permission, expires_days=args.expires_days,
            out=args.out, key_id=args.key_id, activate_memory=args.activate_memory,
            workspace_id=args.workspace,credential_file=args.credential_file,name=args.name,request_id=args.request_id,after=args.after)
        print(json.dumps(result, indent=2, sort_keys=True))
    except (OSError, ValueError, RuntimeError) as error:
        _governance_cli_failure(args,error)
        raise SystemExit(2) from None


def _run_incident(args) -> int:
    from atmem.incidents import respond
    from atmem.receipts import cloud
    from atmem.show import memory_files

    if str(args.db or "").startswith(("postgresql://", "postgres://")):
        print("atmem incident supports local SQLite memory in this release.", file=sys.stderr)
        return 2
    # Each atmem.ai workspace has a memory file of its own, so with no --db every one of them is searched.
    files = [args.db] if args.db else memory_files()
    history = None
    try:
        history = respond.open_history()
        if args.incident_command == "release":
            report = respond.release_everywhere(files, args.incident_id, subject=args.subject, history=history)
        elif args.incident_command == "allow":
            report = respond.allow_everywhere(files, args.record_id, subject=args.subject)
        else:
            _, binding = cloud.connection()
            report = respond.open_everywhere(
                files, subject=args.subject, workspace=binding.get("workspaceId"), record=args.record, text=args.text,
                source=args.source, turn=args.turn, contain=args.contain, hold_exposed=args.hold_exposed,
                freeze=False if args.no_freeze else (True if args.freeze else None), history=history)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        print(json.dumps({"message": str(error)}) if args.json else f"Incident failed: {error}", file=sys.stderr)
        return 1
    finally:
        if history is not None:
            history.close()
    print(json.dumps(report, ensure_ascii=False, default=str) if args.json else respond.human(report))
    if report.get("unread"):
        return 1
    if args.incident_command in {"release", "allow"}:
        return 3 if report.get("message") else 0
    return 0 if report["seeds"] or report.get("historyTurns") or report.get("freeze") else 3


def _user_home() -> Path:
    from atmem.home.layout import user_home
    return user_home()

CORE_COMMANDS = (
    "init", "setup", "connect", "login", "mcp", "dashboard", "remember", "recall",
    "search", "list", "show", "forget", "history", "incident", "receipts", "trace", "governance", "workspace", "gateway", "status", "verify",
    "discover", "broker", "mode", "watch",
)


def _json_object_argument(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"not valid JSON: {exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise argparse.ArgumentTypeError("expected a JSON object")
    return parsed


def _add_record_filter_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--filters", type=_json_object_argument, default=None,
        help='Mem0-style JSON filters, e.g. \'{"category": "food", "priority": {"gte": 2}}\'',
    )
    command.add_argument("--agent-id", default=None, help="Only memories of this agent")
    command.add_argument("--run-id", default=None, help="Only memories from this run/session")


def _focus_help(parser: argparse.ArgumentParser, subparsers: Any) -> None:
    """Show the core commands by default; every other command still works and is listed by --help-all."""
    if "--help-all" in sys.argv[1:]:
        parser.print_help()
        raise SystemExit(0)
    subparsers._choices_actions[:] = [
        action for action in subparsers._choices_actions if action.dest in CORE_COMMANDS
    ]
    subparsers.metavar = "COMMAND"


def _permission_hint(error: PermissionError) -> str:
    where = f" {error.filename}" if getattr(error, "filename", None) else ""
    lines = [f"atmem: permission denied:{where}",
             "AtMem cannot open its own files. They must belong to the user running atmem."]
    try:
        from atmem.home.layout import resolve_home

        home = str(resolve_home())
    except (OSError, ValueError):
        home = "<AtMem Home>"
    if os.name == "nt":
        # Changing the owner alone is not enough: Windows turns the old OWNER RIGHTS
        # entry inherit-only, so the user must also be granted access explicitly.
        lines += ["If AtMem Home was first created from an administrator terminal (or over SSH), open an "
                  "administrator terminal and run:",
                  f'  takeown /F "{home}" /R /D Y',
                  f'  icacls "{home}" /grant "%USERNAME%:(OI)(CI)F" /T']
    else:
        lines.append(f"Check the owner with `ls -ld {home}`; fix it with `sudo chown -R $USER {home}`.")
    return "\n".join(lines)


def main() -> None:
    try:
        _main()
    except PermissionError as error:
        print(_permission_hint(error), file=sys.stderr)
        raise SystemExit(1) from None


def _main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == 'gateway':
        from atmem.gateway.cli import main as gateway_main
        raise SystemExit(gateway_main(sys.argv[2:]))
    # Read-only audit of what agents remember; `scan` is the earlier, hidden name.
    if len(sys.argv) > 3 and sys.argv[1] == "--home" and sys.argv[3] in ("discover", "scan"):
        os.environ["ATMEM_HOME"] = str(Path(sys.argv[2]).expanduser())
        del sys.argv[1:3]
    if len(sys.argv) > 1 and sys.argv[1] in ("discover", "scan"):
        from atmem.discover.cli import main as discover_main
        raise SystemExit(discover_main(sys.argv[2:], prog=f"atmem {sys.argv[1]}"))
    # The new opt-in path requires an explicit existing evidence store and never
    # opens the ordinary memory database as a side effect of discovery.
    if len(sys.argv) > 1 and sys.argv[1] == "rag":
        from atmem.cli_feedback import main as rag_main
        raise SystemExit(rag_main(sys.argv[2:]))
    parser = argparse.ArgumentParser(
        prog="atmem",
        description="Shared AI memory with governance: better recall, poisoned memory stopped, every agent under control.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Start here:
  atmem setup --token-stdin --agent my-agent
      Give an agent its own key, scopes and MCP configuration.

  atmem mcp --db ~/.atmem/memories.db --subject my-project
      Run the memory MCP server locally.

Stop a poisoned memory:
  atmem incident open --record RECORD_ID --contain
      Find every agent shown it and every note that repeats it; hold them and freeze rewrites.
  atmem incident allow RECORD_ID
  atmem incident release INCIDENT_ID
      Undo the holds and lift the freeze.

See what each agent was shown:
  atmem receipts timeline --since 2h
  atmem trace RECORD_ID

Run `atmem COMMAND --help` for details and `atmem --help-all` for every command,
including integrations (OpenClaw, Hermes, AtBot, AtFlows) and labs.""",
    )
    parser.add_argument(
        "--help-all",
        action="store_true",
        help="Show every command, including integrations and labs",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {_installed_version()}",
    )
    parser.add_argument(
        "--home",
        help="Use this AtMem Home (overrides ATMEM_HOME and ~/.atmem)",
    )
    subparsers = parser.add_subparsers(dest="command")
    from atmem.broker.cli import register as register_broker
    register_broker(subparsers)
    watch_parser = subparsers.add_parser("watch", help="Watch committed memory events in a local subject")
    watch_parser.add_argument("--subject", required=True)
    watch_parser.add_argument("--db", type=Path)
    watch_parser.add_argument("--after", type=int, default=0)
    watch_parser.add_argument("--query")
    watch_parser.add_argument("--threshold", type=float, default=0.6)
    watch_parser.add_argument("--once", action="store_true")
    mode_parser = subparsers.add_parser("mode", help="Show or set the operating mode for this AtMem Home")
    mode_parser.add_argument("value", nargs="?", choices=("classic", "streaming", "distributed"))

    setup_parser = subparsers.add_parser("setup", help="Connect an agent: with a key from atmem.ai, or with --local and no account")
    setup_parser.add_argument("--local", action="store_true", help="Connect without an atmem.ai account: memory, activity and control stay on this computer")
    setup_parser.add_argument("--token-stdin", action="store_true")
    setup_parser.add_argument("--credential-file", help="Private AtMem credential file")
    setup_parser.add_argument("--api-base", default="https://atmem.ai/api/governance")
    setup_parser.add_argument("--agent", default="coding-agent", help="claude, cowork, codex, copilot or agy; or your own name for another agent")
    setup_parser.add_argument("--name", help="What to call this agent on atmem.ai, such as claude-laptop (default: the --agent name)")
    setup_parser.add_argument("--code", help="One-time code from atmem.ai, instead of a key")
    setup_parser.add_argument("--scope", default="project:shared")
    setup_parser.add_argument("--home", help="Private AtMem root for credentials and user-owned memory")
    setup_parser.add_argument("--workspace", help="Select an owned workspace with an account setup key")
    setup_parser.add_argument("--new-workspace", help="Create a named project within the plan allowance")
    setup_parser.add_argument("--db", help="Explicit user-owned shared memory database")
    setup_parser.add_argument("--host-config", help="Merge into this JSON MCP host config, preserving unrelated servers")
    setup_parser.add_argument("--project", help="Use this workspace only in the project (Git repository) that has this folder, such as . (default: every project)")
    setup_parser.add_argument("--folder", help="Use this workspace only in this folder and the folders inside it, such as .")
    setup_parser.add_argument("--no-lookup", action="store_true", help="Do not look up memory on each message (removes it if it was on)")
    setup_parser.add_argument("--add-workspace", action="store_true", help="Keep the agent's other workspaces too (default: one agent, one workspace)")
    setup_parser.add_argument("--json", action="store_true")
    setup_parser.add_argument("--quiet", action="store_true", help="Suppress human progress on stderr")


    subparsers.add_parser('gateway', help='Connect knowledge sources and govern agent access; self-hosted or managed')
    subparsers.add_parser('discover', help='See what your AI agents remember, where, who shares it and how often (read-only)')

    status_parser = subparsers.add_parser(
        "status", help="Show installed companions, local dashboards and setup steps"
    )
    status_parser.add_argument("--json", action="store_true")

    install_parser = subparsers.add_parser(
        "install", help="Install and connect a supported agent integration"
    )
    install_parser.add_argument("install_target", choices=("hermes",))
    install_parser.add_argument(
        "--hermes-home", default=os.environ.get("HERMES_HOME", str(_user_home() / ".hermes"))
    )
    install_parser.add_argument("--memory", choices=("shared", "isolated"), default="isolated")
    install_parser.add_argument("--activate", action="store_true")
    install_parser.add_argument(
        "--verify-turn", action="store_true",
        help="Run one ordinary Hermes turn and require completed AtMem evidence",
    )
    install_parser.add_argument("--yes", action="store_true", help="Apply the displayed setup transaction")
    install_parser.add_argument("--endpoint", default=None)
    install_parser.add_argument("--json", action="store_true")

    hermes_parser = subparsers.add_parser("hermes", help="Install or inspect the inactive Hermes memory plugin")
    hermes_parser.add_argument("hermes_command", choices=("install", "status"))
    hermes_parser.add_argument("--hermes-home", default=os.environ.get("HERMES_HOME", str(_user_home() / ".hermes")))
    hermes_parser.add_argument("--apply", action="store_true", help="Apply inactive installation; default is read-only preview")
    hermes_parser.add_argument("--json", action="store_true")

    home_parser = subparsers.add_parser(
        "home", help="Inspect, verify, migrate or adopt the portable AtMem Home"
    )
    home_commands = home_parser.add_subparsers(dest="home_command")
    for name, help_text in (
        ("status", "Show the selected AtMem Home and portability state"),
        ("verify", "Perform content-free structural verification"),
        ("init", "Create a new canonical portable AtMem Home"),
        ("migrate", "Copy a legacy home into a verified canonical generation"),
        ("snapshot", "Create a verified portable copy while AtMem is stopped"),
        ("adopt", "Make a verified restored home writable on this machine"),
    ):
        command_parser = home_commands.add_parser(name, help=help_text)
        command_parser.add_argument("--home", default=None)
        command_parser.add_argument("--json", action="store_true")
        if name in {"migrate", "snapshot"}:
            command_parser.add_argument("destination")
        if name == "migrate":
            command_parser.add_argument(
                "--commit", action="store_true",
                help="Mark the verified destination generation committed",
            )
            command_parser.add_argument(
                "--rollback", action="store_true",
                help="Remove only this uncommitted destination generation",
            )

    household_parser = subparsers.add_parser(
        "household", help="Create or inspect a protected AtMem memory database"
    )
    household_commands = household_parser.add_subparsers(dest="household_command")
    household_status = household_commands.add_parser(
        "status", help="Check encryption, key-custody and SQLCipher readiness"
    )
    household_status.add_argument(
        "path", nargs="?",
        help="Memory database (default: every AtMem memory file on this computer)",
    )
    household_status.add_argument("--json", action="store_true")
    household_init = household_commands.add_parser(
        "init", help="Create a fresh encrypted SQLCipher household"
    )
    household_init.add_argument("path")
    household_init.add_argument("--encrypted", action="store_true", required=True)
    household_init.add_argument("--backend", choices=("file", "keyring"), default="file")
    household_init.add_argument("--json", action="store_true")
    household_migrate = household_commands.add_parser(
        "migrate", help="Atomically migrate an existing plaintext household to SQLCipher"
    )
    household_migrate.add_argument(
        "path", nargs="?", default=DEFAULT_MCP_DB,
        help="Memory database (default: the default AtMem memory store)",
    )
    household_migrate.add_argument(
        "--backend", choices=("file", "keyring"), default="file"
    )
    household_migrate.add_argument("--json", action="store_true")

    restore_parser = subparsers.add_parser(
        "restore", help="Open a copied AtMem Home for standalone recovery"
    )
    restore_parser.add_argument("home")
    restore_parser.add_argument("--json", action="store_true")
    restore_parser.add_argument("--port", type=int, default=None)
    restore_parser.add_argument("--no-open", action="store_true")
    restore_parser.add_argument(
        "--hermes-home", default=os.environ.get("HERMES_HOME", str(_user_home() / ".hermes"))
    )
    restore_parser.add_argument("--yes", action="store_true")

    init_parser = subparsers.add_parser(
        "init", help="Initialize local AtMem and create the first Administrator"
    )
    init_parser.add_argument("--state", default=None)
    init_parser.add_argument("--json", action="store_true")
    init_parser.add_argument(
        "--flavour", choices=("standard", "code"), default="standard",
        help="Select the next onboarding path; Code remains disabled until explicitly configured and enabled",
    )
    init_parser.add_argument("--port", type=int, default=None)
    init_parser.add_argument(
        "--history", choices=("yes", "no"), default=None,
        help="Index your coding agents' session history read-only and let them search it "
             "(asked per host when interactive; required to set it up non-interactively)",
    )
    init_parser.add_argument(
        "--encrypt", choices=("yes", "no"), default=None,
        help="Encrypt the memory store at rest (default for a new store: yes; "
             "an existing plaintext store is asked about when interactive)",
    )
    init_parser.add_argument(
        "--key-backend", choices=("file", "keyring"), default=None,
        help="Where the new encryption key is kept (default: an owner-only file in AtMem Home)",
    )
    init_parser.add_argument("--no-history-connect", action="store_true",
                             help="With --history yes, do not add the MCP server and hooks to the hosts")
    init_parser.add_argument("--with-atflows", action="store_true", help="Explicitly start the optional installed AtFlows companion; excluded from agent-first memory setup")
    init_parser.add_argument(
        "--no-open",
        action="store_true",
        help="Start the dashboards without opening a browser",
    )
    init_parser.add_argument(
        "--no-semantic-model",
        action="store_true",
        help="Do not download the built-in embedding model now (it is fetched on first use)",
    )

    users_parser = subparsers.add_parser(
        "users", help="Manage local dashboard users and evidence roles"
    )
    users_parser.add_argument("--state", default=None)
    users_parser.add_argument("--port", type=int, default=None)
    users_parser.add_argument("--no-open", action="store_true")
    users_commands = users_parser.add_subparsers(dest="users_command")
    for name in ("list", "create", "enable", "disable", "set-role", "reset-password", "change-password", "recover-administrator"):
        command_parser = users_commands.add_parser(name)
        if name not in {"list", "change-password", "recover-administrator"}:
            command_parser.add_argument("username")
        if name == "create":
            command_parser.add_argument("role", choices=("viewer", "investigator", "evidence_collector", "administrator"))
            command_parser.add_argument("--display-name", default="")
        if name == "set-role":
            command_parser.add_argument("role", choices=("viewer", "investigator", "evidence_collector", "administrator"))

    openclaw_parser = subparsers.add_parser(
        "openclaw",
        help="Install and verify the matching OpenClaw bridge",
    )
    openclaw_commands = openclaw_parser.add_subparsers(
        dest="openclaw_command",
    )
    openclaw_install = openclaw_commands.add_parser(
        "install",
        help="Install the bridge and start a native-memory shadow migration",
    )
    openclaw_install.add_argument(
        "--state",
        default=None,
        help="Advanced: override the local migration control-file path",
    )
    openclaw_install.add_argument(
        "--control-root",
        default=None,
        help="Advanced: override the private migration evidence directory",
    )
    openclaw_install.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON",
    )
    openclaw_install.add_argument(
        "--embedding-model",
        default="nomic-embed-text",
        help="Local Ollama embedding model to verify and activate (default: nomic-embed-text)",
    )
    openclaw_install.add_argument(
        "--allow-model-download",
        action="store_true",
        help="Permit OpenClaw onboarding to download the selected embedding model",
    )
    openclaw_install.add_argument(
        "--skip-semantic-setup",
        action="store_true",
        help="Install the bridge without preparing semantic retrieval",
    )
    openclaw_upgrade = openclaw_commands.add_parser(
        "upgrade",
        help=(
            "Restart a running dashboard, upgrade the bridge, and verify the current "
            "memory mode"
        ),
    )
    openclaw_upgrade.add_argument(
        "--state",
        default=None,
        help="Advanced: override the local migration control-file path",
    )
    openclaw_upgrade.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON",
    )
    openclaw_memory = openclaw_commands.add_parser(
        "memory",
        help="Inspect the OpenClaw memory mirror owned by AtMem",
    )
    openclaw_memory_commands = openclaw_memory.add_subparsers(
        dest="openclaw_memory_command",
    )
    for name, help_text in (
        ("status", "Show native mirror, takeover, audit, and context-budget status"),
        ("sync", "Synchronize changed native OpenClaw memory into the shadow mirror"),
        ("search", "Search the mirrored memory by ordinary words"),
        ("trace", "Trace mirrored memories and their audit evidence"),
    ):
        command_parser = openclaw_memory_commands.add_parser(name, help=help_text)
        command_parser.add_argument("--state", default=None)
        command_parser.add_argument(
            "--json", action="store_true", help="Print machine-readable JSON"
        )
        if name in {"search", "trace"}:
            command_parser.add_argument("query")
            command_parser.add_argument("--limit", type=int, default=50)

    atbot_parser = subparsers.add_parser(
        "atbot",
        help="Choose and manage AtMem's pinned intelligence companion",
        description="Configure AtBot without giving it memory authority or storing API keys.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Recommended:
  atmem atbot setup

Discover and verify:
  atmem atbot providers
  atmem atbot status
  atmem atbot doctor

Direct examples:
  atmem atbot configure --provider local-ollama --model qwen3:4b
  atmem atbot configure --provider openai --model gpt-5-mini
  atmem atbot configure --provider openrouter --model anthropic/claude-sonnet-4.5

For hosted APIs, export the key variable shown by `atmem atbot providers`.
AtMem stores the variable name, never the key.""",
    )
    atbot_commands = atbot_parser.add_subparsers(dest="atbot_command")
    for name, help_text in (
        ("install", "Install the AtMem-pinned AtBot runtime"),
        ("setup", "Choose local AI, a hosted API, or safe fallback interactively"),
        ("providers", "List supported provider profiles and secure key variables"),
        ("configure", "Configure a local or hosted intelligence provider"),
        ("start", "Start the private loopback companion"),
        ("stop", "Stop the AtMem-managed companion"),
        ("restart", "Restart the AtMem-managed companion"),
        ("status", "Show install, configuration, and runtime state"),
        ("doctor", "Verify version, protocol, authority, and fallback safety"),
    ):
        command_parser = atbot_commands.add_parser(name, help=help_text)
        command_parser.add_argument(
            "--json", action="store_true", help="Print machine-readable JSON"
        )
        if name == "install":
            command_parser.add_argument("--force", action="store_true")
        if name == "configure":
            from atmem.control.atbot_service import PROVIDER_PROFILES

            command_parser.formatter_class = argparse.RawDescriptionHelpFormatter
            command_parser.description = (
                "Choose the model AtBot uses for extraction, query expansion, and ranking. "
                "AtMem still authorizes every candidate and stores canonical memory."
            )
            command_parser.epilog = (
                "Examples:\n"
                "  atmem atbot configure --provider local-ollama --model qwen3:4b\n"
                "  atmem atbot configure --provider openai --model gpt-5-mini\n"
                "  atmem atbot configure --provider local-openai --endpoint http://127.0.0.1:8000/v1 --model my-model\n\n"
                "For a hosted provider, export the profile's API-key variable before starting AtBot. "
                "Run `atmem atbot providers` to see the expected variable names."
            )

            command_parser.add_argument(
                "--provider",
                choices=tuple(PROVIDER_PROFILES),
                default="local-ollama",
                help="Provider profile; run `atmem atbot providers` to compare them",
            )
            command_parser.add_argument(
                "--model", default=None, help="Override the profile's model identifier"
            )
            command_parser.add_argument(
                "--endpoint",
                default=None,
                help="Override the profile endpoint; remote endpoints must use HTTPS",
            )
            command_parser.add_argument(
                "--api-key-env",
                default=None,
                help="Environment-variable name containing the API key; never the key itself",
            )
            command_parser.add_argument("--command-json", default=None, help="Trusted CLI wrapper argv as a JSON array")
            command_parser.add_argument("--command-egress", choices=("local", "remote"), default="remote")
            command_parser.add_argument("--provider-kind", default=None, help=argparse.SUPPRESS)
            command_parser.add_argument(
                "--remote-egress-allowed",
                action="store_true",
                help="Explicitly allow a custom non-loopback endpoint",
            )
            command_parser.add_argument(
                "--force", action="store_true", help="Replace the existing AtBot configuration"
            )

    delegated_parser = subparsers.add_parser(
        "delegated",
        help="Optionally trust an external context authority",
        description=(
            "Native AtMem authority remains the default. Registration never enables "
            "delegation; opt in separately for explicit user, agent, and workspace scopes."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Example:
  atmem delegated register --provider-id context-provider --provider-version 1.0 \
    --instance-id local --key-id primary --public-key-file provider.pub \
    --endpoint http://127.0.0.1:8788/v1/delegated-context \
    --workspace ws_123 --agent main --user local-owner
  atmem delegated enable context-provider:local
  atmem delegated doctor

Failure is closed by default. Add --native-fallback only if the operator explicitly
wants AtMem to resume native context preparation when the provider fails.""",
    )
    delegated_commands = delegated_parser.add_subparsers(dest="delegated_command")
    delegated_register = delegated_commands.add_parser(
        "register", help="Register trust and exact scopes; remains disabled"
    )
    delegated_register.add_argument("--provider-id", required=True)
    delegated_register.add_argument("--provider-version", required=True)
    delegated_register.add_argument("--instance-id", required=True)
    delegated_register.add_argument("--key-id", required=True)
    delegated_register.add_argument("--public-key-file", required=True)
    delegated_register.add_argument("--endpoint", required=True)
    delegated_register.add_argument("--request-key-id")
    delegated_register.add_argument("--request-secret-file", help="Private base64 secret file; never pass secret bytes")
    delegated_register.add_argument("--workspace", action="append", required=True)
    delegated_register.add_argument("--agent", action="append", required=True)
    delegated_register.add_argument("--user", action="append", required=True)
    delegated_register.add_argument("--timeout-ms", type=int, default=3000)
    delegated_register.add_argument("--max-context-bytes", type=int, default=262144)
    delegated_register.add_argument("--native-fallback", action="store_true")
    delegated_register.add_argument("--replace", action="store_true")
    delegated_register.add_argument("--json", action="store_true")
    delegated_auth = delegated_commands.add_parser("set-request-auth", help="Migrate or replace request credentials; disables until explicitly enabled")
    delegated_auth.add_argument("registration_id")
    delegated_auth.add_argument("--request-key-id", required=True)
    delegated_auth.add_argument("--request-secret-file", required=True)
    delegated_auth.add_argument("--json", action="store_true")
    for name, help_text in (
        ("enable", "Explicitly enable one registered provider scope"),
        ("disable", "Return one provider scope to native AtMem authority"),
        ("remove", "Remove one disabled provider registration"),
    ):
        command_parser = delegated_commands.add_parser(name, help=help_text)
        command_parser.add_argument("registration_id")
        command_parser.add_argument("--json", action="store_true")
        if name == "remove":
            command_parser.add_argument("--yes", action="store_true")
    for name, help_text in (
        ("status", "Show authority mode, safe scopes, and next action"),
        ("doctor", "Check trust, configuration, and activation safety"),
        ("self-test", "Verify local signature and configuration primitives"),
    ):
        command_parser = delegated_commands.add_parser(name, help=help_text)
        command_parser.add_argument("--json", action="store_true")

    connect_parser = subparsers.add_parser("connect", help="Enroll an agent key, activate access rules and generate MCP configuration")
    connect_parser.add_argument("--scope", required=True, help="Permitted memory scope, such as project:shared")
    connect_parser.add_argument("--api-base", default="https://atmem.ai/api/governance")
    connect_parser.add_argument("--token-stdin", action="store_true")
    connect_parser.add_argument("--credential-file", help="Use a private key registration produced by atmem workspace create-key")
    connect_parser.add_argument("--home", help="Separate AtMem Home for this agent identity")
    connect_parser.add_argument("--db", help="Shared memory database path; defaults to this agent's AtMem Home")
    connect_parser.add_argument("--out", help="Write MCP configuration to a new file; existing files are never overwritten")
    connect_parser.add_argument("--json", action="store_true")
    login_parser = subparsers.add_parser("login", help="Connect a scoped agent key from the AtMem.ai governance dashboard")
    login_parser.add_argument("--api-base", default="https://atmem.ai/api/governance")
    login_parser.add_argument("--token-stdin", action="store_true", help="Read the key from stdin rather than a password prompt")
    login_parser.add_argument("--json", action="store_true")
    logout_parser = subparsers.add_parser("logout", help="Remove this local governance credential; does not revoke the server key")
    logout_parser.add_argument("--json", action="store_true")
    governance_parser = subparsers.add_parser("governance", help="Inspect the connected agent identity and current remote policy")
    governance_parser.add_argument("operation", choices=("status", "sync", "activate", "deactivate"))
    governance_parser.add_argument("--json", action="store_true")
    workspace_parser = subparsers.add_parser("workspace", help="Inspect policy or administer a workspace through explicitly delegated agent permissions")
    workspace_parser.add_argument("operation", choices=("policy", "keys", "create-key", "revoke-key", "workspaces", "create-workspace", "set-primary", "entitlements", "activity", "mcp"))
    workspace_parser.add_argument("--after", help="Activity pagination cursor")
    workspace_parser.add_argument("--workspace", help="Workspace ID; account setup keys can manage their own account projects")
    workspace_parser.add_argument("--credential-file", help="Private management credential file")
    workspace_parser.add_argument("--name", help="New workspace name")
    workspace_parser.add_argument("--request-id", help="Retained idempotency key for workspace creation")
    workspace_parser.add_argument("--file", help="Policy JSON including expectedRevision; omit to inspect current policy")
    workspace_parser.add_argument("--agent")
    workspace_parser.add_argument("--scope", action="append", default=[])
    workspace_parser.add_argument("--permission", action="append", choices=("policy:write", "keys:manage"), default=[])
    workspace_parser.add_argument("--activate-memory", action="store_true", help="Explicitly enable native memory for this agent within existing permitted scopes; requires policy:write")
    workspace_parser.add_argument("--expires-days", type=int, default=30)
    workspace_parser.add_argument("--out", help="Private credential output file; reuse the path to retry an uncertain key registration")
    workspace_parser.add_argument("--key-id")
    workspace_parser.add_argument("--json", action="store_true")

    provider_parser = subparsers.add_parser(
        "provider",
        help="Run an optional Mem0, LangGraph, or Pydantic AI context authority",
        description=(
            "Create a signed local context-provider service. Initialization and startup "
            "do not change AtMem authority; registration and enablement remain explicit."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python -m pip install 'atmem[mem0]'
  atmem provider init memory-provider --kind mem0 --mode oss --port 8788
  atmem provider start memory-provider
  atmem provider doctor memory-provider

  python -m pip install 'atmem[langgraph-provider]'
  atmem provider init graph-provider --kind langgraph \
    --factory myapp.context:build_graph --port 8789

  python -m pip install 'atmem[pydantic-provider]'
  atmem provider init ai-provider --kind pydantic-ai \
    --factory myapp.context:build_agent --egress hosted --port 8790

The init result prints the separate `atmem delegated register` command. Run its
matching `atmem delegated enable` command only after reviewing the exact scopes.""",
    )
    provider_commands = provider_parser.add_subparsers(dest="provider_command")
    provider_capabilities = provider_commands.add_parser(
        "capabilities", help="Describe context implementations without contacting providers"
    )
    provider_capabilities.add_argument("--json", action="store_true")
    provider_init = provider_commands.add_parser("init", help="Create private keys and secret-free configuration")
    provider_init.add_argument("instance")
    provider_init.add_argument("--kind", required=True, choices=("mem0", "langgraph", "pydantic-ai"))
    provider_init.add_argument("--port", type=int, default=8788)
    provider_init.add_argument("--factory", default=None, help="Operator factory in module:attribute form")
    provider_init.add_argument("--mode", choices=("oss", "platform"), default=None, help="Mem0 client mode")
    provider_init.add_argument("--provider-id", default=None)
    provider_init.add_argument("--provider-version", default="1.0")
    provider_init.add_argument("--egress", choices=("local", "hosted"), default="local")
    provider_init.add_argument("--json", action="store_true")
    for name in ("auth-init", "auth-rotate", "auth-revoke"):
        auth_parser = provider_commands.add_parser(name, help="Configure, rotate or revoke per-instance HMAC request credentials")
        auth_parser.add_argument("instance")
        auth_parser.add_argument("--json", action="store_true")
        if name == "auth-rotate":
            auth_parser.add_argument("--overlap-seconds", type=int, default=30)
        if name == "auth-revoke":
            auth_parser.add_argument("--request-key-id", required=True)
    for name, help_text in (
        ("serve", "Run one provider in the foreground"),
        ("start", "Start one private background provider process"),
        ("stop", "Stop only the PID owned by this provider instance"),
        ("doctor", "Check dependencies, files, service health, and next trust step"),
    ):
        command_parser = provider_commands.add_parser(name, help=help_text)
        command_parser.add_argument("instance")
        command_parser.add_argument("--json", action="store_true")
    provider_status = provider_commands.add_parser("status", help="Show redacted provider state")
    provider_status.add_argument("instance", nargs="?")
    provider_status.add_argument("--json", action="store_true")
    provider_remove = provider_commands.add_parser("remove", help="Remove a stopped provider; AtMem evidence is retained")
    provider_remove.add_argument("instance")
    provider_remove.add_argument("--yes", action="store_true")
    provider_remove.add_argument("--json", action="store_true")

    benchmark_parser = subparsers.add_parser(
        "benchmark",
        help="Run reproducible memory-quality gates and compare external results",
        description="Offline by default. Optional model profiles require explicit configuration.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Release gate:
  atmem benchmark run --output benchmark.json

Optional evidence:
  atmem benchmark profiles
  atmem benchmark run --profile local-embeddings --output local.json

External evaluation:
  atmem benchmark import-longmemeval INPUT.jsonl --output cases.json
  atmem benchmark compare atmem.json mem0.json --output comparison.json""",
    )
    benchmark_commands = benchmark_parser.add_subparsers(dest="benchmark_command")
    benchmark_run = benchmark_commands.add_parser("run", help="Run one isolated benchmark profile")
    benchmark_run.add_argument(
        "--profile",
        choices=("deterministic", "local-embeddings", "local-atbot", "hosted-atbot"),
        default="deterministic",
    )
    benchmark_run.add_argument("--dataset", default=None)
    benchmark_run.add_argument("--thresholds", default=None)
    benchmark_run.add_argument("--output", default=None)
    benchmark_run.add_argument("--json", action="store_true")
    benchmark_profiles = benchmark_commands.add_parser("profiles", help="Show profile availability and egress")
    benchmark_profiles.add_argument("--json", action="store_true")
    benchmark_import = benchmark_commands.add_parser(
        "import-longmemeval", help="Normalize a locally supplied LongMemEval JSON or JSONL file"
    )
    benchmark_import.add_argument("input")
    benchmark_import.add_argument("--output", required=True)
    benchmark_import.add_argument("--json", action="store_true")
    benchmark_compare = benchmark_commands.add_parser(
        "compare", help="Compare compatible AtMem and external result envelopes"
    )
    benchmark_compare.add_argument("left")
    benchmark_compare.add_argument("right")
    benchmark_compare.add_argument("--output", default=None)
    benchmark_compare.add_argument("--json", action="store_true")

    dashboard_parser = subparsers.add_parser(
        "dashboard",
        help="See what your agents saved and received on this computer; correct, block or forget it",
    )
    dashboard_parser.add_argument("--state", default=None)
    dashboard_parser.add_argument("--port", type=int, default=8768)
    dashboard_parser.add_argument("--no-open", action="store_true")
    dashboard_commands = dashboard_parser.add_subparsers(dest="dashboard_command")
    dashboard_daemon = dashboard_commands.add_parser(
        "daemon", help="Manage the dashboard as a background user service"
    )
    dashboard_daemon_commands = dashboard_daemon.add_subparsers(
        dest="dashboard_daemon_command"
    )
    for name in ("start", "open", "stop", "restart", "status", "remove"):
        command_parser = dashboard_daemon_commands.add_parser(name)
        command_parser.add_argument("--state", default=None)
        command_parser.add_argument("--port", type=int, default=None)
        command_parser.add_argument(
            "--json", action="store_true", help="Print machine-readable JSON"
        )

    remember_parser = subparsers.add_parser(
        "remember", help="Ingest a message through the write pipeline"
    )
    remember_parser.add_argument("path")
    remember_parser.add_argument("subject_id")
    remember_parser.add_argument("message")
    remember_parser.add_argument("--session", default=None)
    remember_parser.add_argument("--turn", default=None)
    remember_parser.add_argument(
        "--source-type",
        default=None,
        help="Override source classification (user_message, webpage, tool_output)",
    )
    remember_parser.add_argument(
        "--metadata", type=_json_object_argument, default=None,
        help='JSON object stored with the memory, e.g. \'{"category": "food"}\'',
    )
    remember_parser.add_argument("--agent-id", default=None, help="Agent that owns the memory")
    remember_parser.add_argument(
        "--run-id", default=None, help="Run/session id (same as --session)"
    )
    remember_parser.add_argument(
        "--expires-at", default=None,
        help="ISO-8601 time or YYYY-MM-DD date after which the memory is hidden",
    )
    remember_parser.add_argument(
        "--no-infer", action="store_true",
        help="Store the message verbatim instead of extracting facts",
    )

    observe_parser = subparsers.add_parser(
        "observe",
        help="Admit one typed, quarantined text observation of host-controlled media",
    )
    observe_parser.add_argument("path")
    observe_parser.add_argument("subject_id")
    observe_parser.add_argument(
        "--envelope",
        required=True,
        help="JSON envelope file, or - to read JSON from stdin",
    )
    observe_parser.add_argument("--session", default=None)
    observe_parser.add_argument("--turn", default=None)

    recall_parser = subparsers.add_parser(
        "recall", help="Top-k recall over active records"
    )
    recall_parser.add_argument("path")
    recall_parser.add_argument("subject_id")
    recall_parser.add_argument("query")
    recall_parser.add_argument("--limit", type=int, default=10)
    recall_parser.add_argument("--min-score", type=float, default=None)
    recall_parser.add_argument("--session", default=None)
    recall_parser.add_argument(
        "--graph", action="store_true", help="Blend bounded graph seed-and-spread recall"
    )
    _add_record_filter_arguments(recall_parser)

    graph_backfill_parser = subparsers.add_parser(
        "graph-backfill", help="Build the derived graph index from canonical records"
    )
    graph_backfill_parser.add_argument("path")
    graph_backfill_parser.add_argument("subject_id")
    graph_backfill_parser.add_argument(
        "--rebuild", action="store_true", help="Drop and deterministically rebuild graph rows"
    )

    graph_inspect_parser = subparsers.add_parser(
        "graph-inspect", help="Inspect derived entities, aliases, edges, and counts"
    )
    graph_inspect_parser.add_argument("path")
    graph_inspect_parser.add_argument("subject_id")

    graph_consolidate_parser = subparsers.add_parser(
        "graph-consolidate",
        help="Backfill graph state, propose entity merges, and optionally archive history",
    )
    graph_consolidate_parser.add_argument("path")
    graph_consolidate_parser.add_argument("subject_id")
    graph_consolidate_parser.add_argument("--archive-root", default=None)
    graph_consolidate_parser.add_argument("--archive-before", default=None)
    graph_consolidate_parser.add_argument("--no-prune", action="store_true")

    graph_merges_parser = subparsers.add_parser(
        "graph-merges", help="List reviewer-gated entity merge proposals"
    )
    graph_merges_parser.add_argument("path")
    graph_merges_parser.add_argument("subject_id")
    graph_merges_parser.add_argument("--status", default=None)

    graph_merge_parser = subparsers.add_parser(
        "graph-merge", help="Approve, reject, or revert an entity merge proposal"
    )
    graph_merge_parser.add_argument("path")
    graph_merge_parser.add_argument("subject_id")
    graph_merge_parser.add_argument("proposal_id")
    graph_merge_parser.add_argument("decision", choices=("approve", "reject", "revert"))
    graph_merge_parser.add_argument("--winner", default=None)
    graph_merge_parser.add_argument("--actor", default="reviewer")

    graph_history_parser = subparsers.add_parser(
        "graph-history", help="Read verified inactive-edge archive partitions"
    )
    graph_history_parser.add_argument("path")
    graph_history_parser.add_argument("subject_id")
    graph_history_parser.add_argument("--year", type=int, default=None)

    optimize_parser = subparsers.add_parser(
        "optimize", help="Run SQLite PRAGMA optimize maintenance"
    )
    optimize_parser.add_argument("path")

    index_parser = subparsers.add_parser(
        "index",
        help="Inspect, upgrade, and verify the derived local vector index",
    )
    index_commands = index_parser.add_subparsers(
        dest="index_command"
    )
    index_build = index_commands.add_parser(
        "build", help="Build and activate a verified versioned index epoch"
    )
    index_build.add_argument("path")
    index_build.add_argument("--subject", required=True)
    index_build.add_argument(
        "--embedder",
        choices=("ollama", "openai-compatible", "sentence-transformers", "hashing"),
        default="ollama",
    )
    index_build.add_argument("--model", default=None)
    index_build.add_argument("--model-version", default="unverified")
    index_build.add_argument("--dimensions", type=int, default=None)
    index_build.add_argument("--endpoint", default=None)
    index_build.add_argument("--api-key-env", default=None)
    index_build.add_argument("--index-path", default=None)
    index_build.add_argument("--batch-size", type=int, default=64)

    index_status = index_commands.add_parser(
        "status", help="Show active and retired semantic index epochs"
    )
    index_status.add_argument("path")
    index_status.add_argument("--subject", default=None)
    index_status.add_argument("--index-path", default=None)

    index_verify = index_commands.add_parser(
        "verify", help="Fail if vectors are stale, orphaned, unsafe, or incomplete"
    )
    index_verify.add_argument("path")
    index_verify.add_argument("--subject", required=True)
    index_verify.add_argument("--index-path", default=None)

    semantic_parser = subparsers.add_parser(
        "semantic",
        help="Set up, diagnose, and safely rebuild semantic retrieval",
        description="Set up, diagnose, and safely rebuild semantic retrieval.",
    )
    semantic_commands = semantic_parser.add_subparsers(dest="semantic_command")
    for name, help_text in (
        ("setup", "Choose a local model, build its index, and test a paraphrase"),
        ("status", "Show authoritative semantic health and corrective actions"),
        ("rebuild", "Resume or rebuild an inactive epoch, then activate it safely"),
        ("verify", "Verify coverage, identity, dimensions, and canonical digests"),
    ):
        command_parser = semantic_commands.add_parser(name, help=help_text)
        command_parser.add_argument(
            "path", nargs="?", default=None,
            help="Memory database (default: the AtMem Home database)",
        )
        command_parser.add_argument(
            "--subject", default=None,
            help="Subject to act on (setup: default every subject; status: default summary)",
        )
        command_parser.add_argument("--index-path", default=None)
        command_parser.add_argument(
            "--json", action="store_true", help="Print machine-readable JSON"
        )
        if name in {"setup", "rebuild"}:
            command_parser.add_argument(
                "--provider",
                choices=("onnx", "ollama", "openai-compatible", "sentence-transformers", "hashing"),
                default=None,
            )

            command_parser.add_argument("--model", default=None)
            command_parser.add_argument("--model-version", default="unverified")
            command_parser.add_argument("--dimensions", type=int, default=None)
            command_parser.add_argument("--endpoint", default=None)
            command_parser.add_argument("--api-key-env", default=None)
            command_parser.add_argument("--batch-size", type=int, default=64)
        if name == "setup":
            command_parser.add_argument(
                "--allow-download",
                action="store_true",
                help="Explicitly permit the selected local runtime to download model files",
            )
            command_parser.add_argument(
                "--allow-egress",
                action="store_true",
                help="Explicitly permit requests to a configured remote embedding endpoint",
            )
            command_parser.add_argument(
                "--smoke-query",
                default=None,
                help="Manual paraphrase used to verify the first eligible record",
            )

    semantic_download = semantic_commands.add_parser(
        "download",
        help="Download and verify the built-in nomic-embed-text model (about 523 MiB)",
    )
    semantic_download.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    context_engine_parser = subparsers.add_parser(
        "context-engine", help="Inspect Context Engine V3 storage and readiness"
    )
    context_engine_commands = context_engine_parser.add_subparsers(
        dest="context_engine_command"
    )
    context_engine_storage = context_engine_commands.add_parser(
        "storage", help="Report encrypted-storage readiness, growth, and duplication"
    )
    context_engine_storage.add_argument("path")
    context_engine_storage.add_argument("--json", action="store_true")

    retrieval_parser = subparsers.add_parser(
        "retrieval",
        help="Inspect typed retrieval routing, evidence coverage, and safe context",
    )
    retrieval_commands = retrieval_parser.add_subparsers(dest="retrieval_command")
    retrieval_status = retrieval_commands.add_parser(
        "status", help="Show typed-memory and retrieval readiness for one scope"
    )
    retrieval_explain = retrieval_commands.add_parser(
        "explain", help="Explain how one question will be routed and optionally verify it"
    )
    retrieval_form = retrieval_commands.add_parser(
        "form", help="Form governed typed memories from exact source text"
    )
    retrieval_setup = retrieval_commands.add_parser(
        "setup", help="Enable V2 shadow comparison for one exact scope"
    )
    retrieval_activate = retrieval_commands.add_parser(
        "activate", help="Use sufficient V2 context for one exact scope"
    )
    retrieval_rollback = retrieval_commands.add_parser(
        "rollback", help="Return one exact scope to the legacy retrieval path"
    )
    for command_parser in (
        retrieval_status, retrieval_explain, retrieval_setup,
        retrieval_activate, retrieval_rollback, retrieval_form,
    ):
        command_parser.add_argument("path")
        command_parser.add_argument("--subject", required=True)
        command_parser.add_argument("--agent", required=True)
        command_parser.add_argument("--workspace", required=True)
        command_parser.add_argument("--json", action="store_true")
    retrieval_explain.add_argument("query")
    retrieval_explain.add_argument(
        "--verify", action="store_true",
        help="Run governed nomination and V2 context packing without exposing it to an agent",
    )
    retrieval_form.add_argument(
        "--text", action="append", required=True,
        help="Exact source part to retain and form; repeat for ordered parts",
    )
    retrieval_form.add_argument("--episode-id", default=None)
    retrieval_form.add_argument("--idempotency-key", default=None)

    task_parser = subparsers.add_parser(
        "task",
        help="Start, inspect, and govern task state for an agent",
        description="Start, inspect, and govern task state for an agent.",
        epilog="""Examples:
  atmem task enable memories.db --subject user-1 --agent agent-1 --workspace ws-1
      Turn on governed task state for one exact scope.

  atmem task start memories.db --task-id task-1 --goal "Ship the migration" \
      --subject user-1 --agent agent-1 --workspace ws-1 --actor you@example.com
      Begin a governed task.

  atmem task list memories.db --subject user-1 --agent agent-1 --workspace ws-1
      See open work, newest state first.

  atmem task show memories.db task-1 --subject user-1 --agent agent-1 --workspace ws-1
      Read the goal, phase, progress, blockers, and next eligible work.

Exit codes: 0 for a successful read, an accepted action, or no_change;
1 for rejected, conflict, unavailable, or integrity outcomes; 2 for usage
or input errors.""",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    task_commands = task_parser.add_subparsers(dest="task_command")

    def _scoped(name: str, help_text: str, *, needs_task: bool = False):
        command = task_commands.add_parser(name, help=help_text)
        command.add_argument("path")
        if needs_task:
            command.add_argument("task_id")
        command.add_argument("--subject", required=True)
        command.add_argument("--agent", required=True)
        command.add_argument("--workspace", required=True)
        command.add_argument(
            "--json", action="store_true", help="Print one machine-readable document"
        )
        return command

    _scoped("enable", "Turn on governed task state for one exact scope")
    _scoped("disable", "Turn governed task state off for one exact scope")

    task_start = _scoped("start", "Start a governed task")
    task_start.add_argument("--task-id", required=True)
    task_start.add_argument("--goal", required=True)
    task_start.add_argument("--actor", required=True)
    task_start.add_argument("--profile", default="general-v1")
    task_start.add_argument(
        "--item", action="append", default=[],
        help="Add an item as ID=Title, repeatable",
    )
    task_start.add_argument(
        "--required-item", action="append", default=[],
        help="Add a completion-required item as ID=Title, repeatable",
    )
    task_start.add_argument("--constraint", action="append", default=[])
    task_start.add_argument("--source", action="append", default=[])
    task_start.add_argument("--continues", default=None)

    task_list = _scoped("list", "List governed tasks in this scope")
    task_list.add_argument("--lifecycle", action="append", default=[])
    task_list.add_argument("--cursor", default=None)
    task_list.add_argument("--limit", type=int, default=50)

    _scoped("show", "Show one task's goal, progress, blockers, and next work",
            needs_task=True)
    _scoped("timeline", "Show every revision, decision, and delivery for a task",
            needs_task=True)
    _scoped("health", "Show scope-filtered task health and counters")
    _scoped("verify", "Check revision-chain integrity for this scope")

    task_provenance = _scoped(
        "provenance", "Explain where one task value came from", needs_task=True
    )
    task_provenance.add_argument(
        "--target-kind", required=True,
        choices=("task", "field", "item", "status", "constraint", "transition",
                 "delivery", "lifecycle"),
    )
    task_provenance.add_argument("--target-id", required=True)

    for name, help_text in (
        ("pause", "Pause a task without losing its place"),
        ("resume", "Resume a paused task"),
        ("complete", "Complete a task once its gates are satisfied"),
        ("cancel", "Cancel a task and record why"),
    ):
        command = _scoped(name, help_text, needs_task=True)
        command.add_argument("--actor", required=True)
        command.add_argument("--reason", default="")
        command.add_argument("--expected-revision", type=int, default=None)
        command.add_argument(
            "--yes", action="store_true",
            help="Confirm without prompting; required in non-interactive use",
        )

    task_correct = _scoped(
        "correct", "Correct one item's status as an operator", needs_task=True
    )
    task_correct.add_argument("--actor", required=True)
    task_correct.add_argument("--item", required=True)
    task_correct.add_argument(
        "--status", required=True,
        choices=("pending", "ready", "running", "blocked", "completed",
                 "skipped", "failed"),
    )
    task_correct.add_argument("--reason", required=True)
    task_correct.add_argument("--expected-revision", type=int, required=True)
    task_correct.add_argument("--yes", action="store_true")

    task_bind = _scoped(
        "bind", "Bind one host conversation to a task", needs_task=True
    )
    task_bind.add_argument("--actor", required=True)
    task_bind.add_argument("--reason", required=True)
    task_bind.add_argument(
        "--host-type", required=True,
        help="Which host this conversation lives in, e.g. openclaw",
    )
    task_bind.add_argument(
        "--session-key", required=True, help="The host's stable conversation address"
    )
    task_bind.add_argument(
        "--session-epoch", required=True,
        help=(
            "The host's session generation, which changes when a conversation is "
            "reset. Required: without it a recycled key would inherit this binding"
        ),
    )
    task_bind.add_argument("--source", default="")
    task_bind.add_argument("--yes", action="store_true")

    task_unbind = _scoped("unbind", "Revoke one conversation's binding")
    task_unbind.add_argument("--binding-id", required=True)
    task_unbind.add_argument("--actor", required=True)
    task_unbind.add_argument("--reason", required=True)
    task_unbind.add_argument("--yes", action="store_true")

    task_bindings = _scoped("bindings", "List conversation bindings in this scope")
    task_bindings.add_argument("--task-id", default=None)
    task_bindings.add_argument(
        "--include-revoked", action="store_true",
        help="Include revoked bindings; history is retained as evidence",
    )

    task_forget = _scoped(
        "forget", "Permanently delete a task and everything derived from it",
        needs_task=True,
    )
    task_forget.add_argument("--actor", required=True)
    task_forget.add_argument("--yes", action="store_true")

    task_profile = task_commands.add_parser(
        "profile", help="Inspect and register versioned task profiles"
    )
    profile_commands = task_profile.add_subparsers(dest="profile_command")
    profile_list = profile_commands.add_parser("list", help="List known profiles")
    profile_list.add_argument("path")
    profile_list.add_argument("--json", action="store_true")
    profile_show = profile_commands.add_parser("show", help="Show one profile")
    profile_show.add_argument("path")
    profile_show.add_argument("version")
    profile_show.add_argument("--json", action="store_true")
    profile_register = profile_commands.add_parser(
        "register", help="Register an immutable versioned profile"
    )
    profile_register.add_argument("path")
    profile_register.add_argument("file", help="JSON profile document")
    profile_register.add_argument("--actor", required=True)
    profile_register.add_argument(
        "--dry-run", action="store_true", help="Validate without registering"
    )
    profile_register.add_argument("--yes", action="store_true")
    profile_register.add_argument("--json", action="store_true")

    proposals_parser = subparsers.add_parser(
        "proposals",
        help="Inspect and decide governed memory proposals awaiting review",
        description="Inspect and decide governed memory proposals awaiting review.",
    )
    proposals_commands = proposals_parser.add_subparsers(dest="proposals_command")

    proposals_queue = proposals_commands.add_parser(
        "queue", help="List proposals waiting for a review decision"
    )
    proposals_queue.add_argument("path")
    proposals_queue.add_argument("--subject", default=None)
    proposals_queue.add_argument("--limit", type=int, default=100)
    proposals_queue.add_argument(
        "--json", action="store_true", help="Print machine-readable JSON"
    )

    proposals_show = proposals_commands.add_parser(
        "show", help="Show one proposal with its exact source evidence"
    )
    proposals_show.add_argument("path")
    proposals_show.add_argument("proposal_id")
    proposals_show.add_argument(
        "--json", action="store_true", help="Print machine-readable JSON"
    )

    proposals_decide = proposals_commands.add_parser(
        "decide", help="Decide a non-procedural proposal (procedures require authenticated dashboard or embedded authority)"
    )
    proposals_decide.add_argument("path")
    proposals_decide.add_argument("proposal_id")
    proposals_decide.add_argument(
        "decision", choices=("approve", "edit_and_approve", "reject")
    )
    proposals_decide.add_argument(
        "--actor", required=True, help="Who is making this decision, for the audit log"
    )
    proposals_decide.add_argument("--reason", default="")
    proposals_decide.add_argument(
        "--fact", default=None, help="Replacement fact text for edit_and_approve"
    )
    proposals_decide.add_argument("--session", default=None)
    proposals_decide.add_argument(
        "--json", action="store_true", help="Print machine-readable JSON"
    )

    proposals_lineage = proposals_commands.add_parser(
        "lineage", help="Show how corrected and superseding records relate"
    )
    proposals_lineage.add_argument("path")
    proposals_lineage.add_argument("subject_id")
    proposals_lineage.add_argument("--record-id", default=None)
    proposals_lineage.add_argument(
        "--json", action="store_true", help="Print machine-readable JSON"
    )

    list_parser = subparsers.add_parser("list", help="List a subject's records")
    list_parser.add_argument("path")
    list_parser.add_argument("subject_id")
    list_parser.add_argument(
        "--all", action="store_true", help="Include superseded/quarantined/tombstoned"
    )
    _add_record_filter_arguments(list_parser)

    memories_parser = subparsers.add_parser(
        "memories", help="Browse and search a user's memories without recording a recall"
    )
    memories_parser.add_argument("path")
    memories_parser.add_argument("--subject", required=True)
    memories_parser.add_argument("--query", default="")
    memories_parser.add_argument(
        "--status",
        action="append",
        choices=("active", "quarantined", "superseded", "tombstoned"),
        default=[],
        help="Filter by status; repeat to select more than one",
    )
    memories_parser.add_argument(
        "--all", action="store_true", help="Include every memory status"
    )
    memories_parser.add_argument("--since", default=None, help="ISO date or timestamp")
    memories_parser.add_argument("--until", default=None, help="ISO date or timestamp")
    memories_parser.add_argument("--limit", type=int, default=100)
    _add_semantic_search_arguments(memories_parser)
    _add_access_audit_arguments(memories_parser)
    _add_report_arguments(memories_parser)

    search_parser = subparsers.add_parser(
        "search", help="Search across memories and audit evidence without agent recall"
    )
    search_parser.add_argument("path")
    search_parser.add_argument("query", nargs="?", default="")
    search_parser.add_argument("--subject", required=True)
    search_parser.add_argument(
        "--scope",
        choices=(
            "all",
            "memories",
            "media",
            "episodes",
            "retrievals",
            "events",
        ),
        default="all",
    )
    search_parser.add_argument(
        "--status",
        action="append",
        choices=("active", "quarantined", "superseded", "tombstoned"),
        default=[],
    )
    search_parser.add_argument("--session", default=None)
    search_parser.add_argument(
        "--event-type", default=None, help="Exact type or wildcard such as memory.*"
    )
    search_parser.add_argument("--actor", default=None)
    search_parser.add_argument("--since", default=None, help="ISO date or timestamp")
    search_parser.add_argument("--until", default=None, help="ISO date or timestamp")
    search_parser.add_argument("--limit", type=int, default=100)
    _add_semantic_search_arguments(search_parser)
    _add_access_audit_arguments(search_parser)
    _add_report_arguments(search_parser)

    show_parser = subparsers.add_parser("show", help="Show the memory behind an Activity ID, and which agents had it")
    show_parser.add_argument("record", help="An ID from Activity on atmem.ai, such as rec_…")
    show_parser.add_argument("--db", help="Look in this memory file only (default: every memory file in AtMem Home)")
    show_parser.add_argument("--json", action="store_true")

    edit_parser = subparsers.add_parser("edit", help="Correct one memory by its ID")
    edit_parser.add_argument("record")
    edit_parser.add_argument("text", help="The full new text")
    edit_parser.add_argument("--json", action="store_true")
    export_parser = subparsers.add_parser("export", help="Export your memories as JSON")
    export_parser.add_argument("--workspace", help="One workspace ID (default: all)")
    export_parser.add_argument("--out", help="Write to this new file instead of the screen")
    serve_parser = subparsers.add_parser("serve", help="Share this computer's memory with agents on other computers of your network")
    serve_parser.add_argument("action", nargs="?", choices=("start", "invite", "agents", "revoke"), default="start")
    serve_parser.add_argument("name", nargs="?", help="The agent to invite or revoke, such as claude-laptop")
    serve_parser.add_argument("--workspace", help="The workspace to share (default: the only one on this computer)")
    serve_parser.add_argument("--broker-db", type=Path, help="Also serve a dedicated broker SQLite database")
    serve_parser.add_argument("--broker-workspace", help="Broker workspace to expose to explicitly bound agents")
    serve_parser.add_argument("--port", type=int, default=8770)
    serve_parser.add_argument("--bind", default="0.0.0.0", help="Listen on this address only")
    serve_parser.add_argument("--address", help="This computer's address or name as other computers see it")
    join_parser = subparsers.add_parser("join", help="Use the memory of another computer that runs atmem serve")
    join_parser.add_argument("code", help="The code from atmem serve invite")
    join_parser.add_argument("--agent", default="claude")
    join_parser.add_argument("--host-config", help="The agent's MCP settings file")
    join_parser.add_argument("--project", help="Use it in this project folder only")
    sync_parser = subparsers.add_parser("sync", help="Bring this computer level with the memory kept on atmem.ai")
    sync_parser.add_argument("--workspace", help="One workspace ID (default: all)")
    sync_parser.add_argument("--json", action="store_true")
    api_parser = subparsers.add_parser("api", help="Let programs on this computer read, add, edit, delete and export memories")
    api_parser.add_argument("--port", type=int, default=8769)

    trace_parser = subparsers.add_parser(
        "trace", help="Trace exposure to a memory, quarantine derived notes, or reconstruct an evidence trail",
        description="Trace retained Context Receipts by record ID or search text. Use trace release TRACE_ID to remove a hold. For the audit trail, use DATABASE [CLUE] --subject SUBJECT with the evidence filters."
    )
    trace_parser.add_argument("targets", nargs="+", metavar="RECORD_OR_TEXT",
                              help="Record ID, search text, release TRACE_ID, or DATABASE [CLUE]")
    trace_parser.add_argument("--subject", help="Memory scope (default: default for Context Receipts)")
    trace_parser.add_argument("--db", help="Memory database for Context Receipts (default: ATMEM_DB or AtMem Home)")
    trace_parser.add_argument("--quarantine", action="store_true", help="Hold locally resolved later notes out of retrieval and print the trace ID")
    trace_parser.add_argument("--include-source", action="store_true", help="Also hold the original memory (requires --quarantine)")
    trace_parser.add_argument("--cloud", action="store_true", help="Include exposures uploaded to the connected governance workspace")
    trace_parser.add_argument("--json", action="store_true", help="Print the Context Receipts result as JSON")
    trace_parser.add_argument("--session", default=None)
    trace_parser.add_argument("--run", default=None)
    trace_parser.add_argument("--record", default=None)
    trace_parser.add_argument(
        "--event-type", default=None, help="Exact type or wildcard such as memory.*"
    )
    trace_parser.add_argument("--since", default=None, help="ISO date or timestamp")
    trace_parser.add_argument("--until", default=None, help="ISO date or timestamp")
    trace_parser.add_argument("--limit", type=int, default=500)
    _add_semantic_search_arguments(trace_parser)
    _add_access_audit_arguments(trace_parser)
    _add_report_arguments(trace_parser)

    access_log_parser = subparsers.add_parser(
        "access-log", help="List and verify the separate investigator access chain"
    )
    access_log_parser.add_argument("path")
    access_log_parser.add_argument("--subject", required=True)

    forget_parser = subparsers.add_parser(
        "forget", help="Forget one memory by its ID, or matching ones in a memory file",
        usage="atmem forget rec_ID [--json]\n       atmem forget PATH SUBJECT (--contains TEXT | --utterance TEXT) [--session ID]",
    )
    forget_parser.add_argument("path", metavar="rec_ID | PATH")
    forget_parser.add_argument("subject_id", nargs="?", metavar="SUBJECT")
    forget_parser.add_argument("--json", action="store_true")
    forget_group = forget_parser.add_mutually_exclusive_group()
    forget_group.add_argument("--contains", default=None)
    forget_group.add_argument(
        "--utterance", default=None, help='e.g. "Forget my backup email."'
    )
    forget_parser.add_argument("--session", default=None)

    forget_artifact_parser = subparsers.add_parser(
        "forget-artifact",
        help="Purge all AtMem derivatives of one exact media-byte SHA-256",
    )
    forget_artifact_parser.add_argument("path")
    forget_artifact_parser.add_argument("subject_id")
    forget_artifact_parser.add_argument("media_sha256")
    forget_artifact_parser.add_argument("--artifact-id", default=None)
    forget_artifact_parser.add_argument("--session", default=None)
    forget_artifact_parser.add_argument("--turn", default=None)

    promote_parser = subparsers.add_parser(
        "promote", help="Activate a quarantined record and audit the trust transition"
    )
    promote_parser.add_argument("path")
    promote_parser.add_argument("subject_id")
    promote_parser.add_argument("record_id")
    promote_parser.add_argument("--session", default=None)

    log_action_parser = subparsers.add_parser(
        "log-action", help="Append an agent action event to the audit chain"
    )
    log_action_parser.add_argument("path")
    log_action_parser.add_argument("subject_id")
    log_action_parser.add_argument("action_type")
    log_action_parser.add_argument(
        "--payload", default="{}", help="JSON object (store digests, not raw content)"
    )
    log_action_parser.add_argument("--session", default=None)
    log_action_parser.add_argument("--turn", default=None)

    consolidate_parser = subparsers.add_parser(
        "consolidate",
        help="Deterministic cleanup: collapse duplicate actives, repair fact-key conflicts",
    )
    consolidate_parser.add_argument("path")
    consolidate_parser.add_argument("subject_id")

    persona_parser = subparsers.add_parser(
        "persona", help="Deterministic L3 persona snapshot derived from active records"
    )
    persona_parser.add_argument("path")
    persona_parser.add_argument("subject_id")
    persona_parser.add_argument("--max-chars", type=int, default=1500)

    context_parser = subparsers.add_parser(
        "context-pack", help="Build host-neutral stable and dynamic prompt context"
    )
    context_parser.add_argument("path")
    context_parser.add_argument("subject_id")
    context_parser.add_argument("query")
    context_parser.add_argument("--session", default=None)
    context_parser.add_argument("--persona-max-chars", type=int, default=600)
    context_parser.add_argument("--recall-max-records", type=int, default=3)
    context_parser.add_argument("--recall-max-chars", type=int, default=1200)
    context_parser.add_argument("--min-score", type=float, default=0.3)
    context_parser.add_argument("--graph", action="store_true")
    context_parser.add_argument(
        "--reference-mode", choices=("full", "compact", "none"), default="compact"
    )

    scenes_parser = subparsers.add_parser(
        "scenes", help="Deterministic L2 scene view: sessions with their episodes/records"
    )
    scenes_parser.add_argument("path")
    scenes_parser.add_argument("subject_id")

    propose_parser = subparsers.add_parser(
        "propose",
        help="Submit derived fact proposals (JSON array on stdin); they land quarantined with evidence",
    )
    propose_parser.add_argument("path")
    propose_parser.add_argument("subject_id")
    propose_parser.add_argument("--proposer", default="llm")

    inspect_parser = subparsers.add_parser(
        "inspect", help="Dump a subject's records, episodes, and audit trail"
    )
    inspect_parser.add_argument("path")
    inspect_parser.add_argument("subject_id")

    audit_parser = subparsers.add_parser(
        "audit", help="Dump a subject's audit log and verify the hash chain"
    )
    audit_parser.add_argument("path")
    audit_parser.add_argument("subject_id")

    checkpoint_parser = subparsers.add_parser(
        "checkpoint",
        help="Snapshot all audit-chain heads; anchor the output externally",
    )
    checkpoint_parser.add_argument("path")
    checkpoint_parser.add_argument(
        "sink", nargs="?", help="JSONL file to append the checkpoint to"
    )

    verify_parser = subparsers.add_parser(
        "verify",
        help="Verify audit-chain integrity, optionally against checkpoints",
    )
    verify_parser.add_argument("path")
    verify_parser.add_argument("--subject", default=None)
    verify_parser.add_argument(
        "--checkpoints", default=None, help="JSONL checkpoint file to check against"
    )
    verify_parser.add_argument(
        "--incremental",
        action="store_true",
        help="verify only the suffix after a locally cached, hash-checked head",
    )

    mcp_parser = subparsers.add_parser(
        "mcp", help="Serve the verbs as MCP tools over stdio"
    )
    mcp_parser.add_argument(
        "--db",
        default=DEFAULT_MCP_DB,
        help=f"SQLite path (default: $ATMEM_DB or {DEFAULT_MCP_DB})",
    )
    mcp_parser.add_argument("--remote", help="Use the memory computer this agent joined (written by atmem join)")
    mcp_parser.add_argument(
        "--subject",
        default="default",
        help="Subject used when a tool call omits subject_id",
    )
    mcp_parser.add_argument(
        "--checkpoints",
        default=None,
        help="Default checkpoint JSONL for the memory_verify tool",
    )
    mcp_parser.add_argument("--retain-query-text", action="store_true")
    mcp_parser.add_argument(
        "--tools", choices=("core", "all"), default="core",
        help="Tools listed to agents. core: memory, trace, receipts and access (default); all: also graph, persona, episode and capture tools. Every tool stays callable by name.",
    )

    control_parser = subparsers.add_parser(
        "control", help="Manage host-neutral shadowing, activation, evidence, and adapters"
    )
    control_commands = control_parser.add_subparsers(
        dest="control_command"
    )
    control_shadow = control_commands.add_parser(
        "shadow", help="Start safe observation without changing model context"
    )
    control_shadow.add_argument(
        "--host",
        choices=("generic", "openclaw"),
        default="generic",
        help="Runtime adapter; generic starts safe event-driven shadow mode",
    )
    control_shadow.add_argument(
        "--state",
        default=None,
        help="Advanced: override the local migration control-file path",
    )
    control_shadow.add_argument(
        "--control-root",
        default=None,
        help="Advanced: override the private migration evidence directory",
    )
    control_shadow.add_argument(
        "--memory-db",
        default=None,
        help="Generic adapter canonical memory database (defaults to $ATMEM_DB or an isolated control database)",
    )
    control_shadow.add_argument(
        "--no-configure",
        action="store_true",
        help="Testing only: create migration state without installing the host hook",
    )
    control_shadow.add_argument(
        "--json", action="store_true", help="Print machine-readable JSON"
    )

    for name, help_text in (
        ("status", "Show which memory provider is active and whether switching is safe"),
        ("activate", "Allow the runtime adapter to inject approved AtMem context"),
        ("restore", "Return to shadow or restore native host memory; preserve evidence"),
        ("verify", "Measure the migration without repairing or restarting it"),
        ("mcp", "Serve the private host-integration protocol over stdio"),
        ("operator-mcp", "Serve the complete host-neutral operator protocol"),
        ("dashboard", "Open the local memory, flight, audit, and switch dashboard"),
        ("agents", "List registered agents and their memory workspace scopes"),
        ("configure-agents", "Replace the generic agent/workspace topology from JSON"),
        ("memory-sync", "Refresh adapter memory or verify event-driven shadow state"),
        ("memory-status", "Show host-neutral shadow/active memory status"),
        ("memory-search", "Search memory for one agent workspace"),
        ("memory-reviews", "List memories waiting for an operator decision"),
        ("memory-record", "Inspect one memory and its lifecycle evidence"),
        ("memory-audit", "Search the host-neutral memory evidence chain"),
        ("memory-review", "Approve or reject one exact shadow memory"),
    ):
        command_parser = control_commands.add_parser(name, help=help_text)
        command_parser.add_argument("--state", default=None)
        if name not in {"mcp", "operator-mcp", "dashboard"}:
            command_parser.add_argument(
                "--json", action="store_true", help="Print machine-readable JSON"
            )
        if name == "dashboard":
            command_parser.add_argument("--port", type=int, default=8768)
            command_parser.add_argument("--no-open", action="store_true")
        if name in {"activate", "restore"}:
            command_parser.add_argument(
                "--yes", action="store_true", help="Confirm non-interactively"
            )
        if name == "restore":
            command_parser.add_argument(
                "--drill",
                action="store_true",
                help="Test file restoration and config readability without changing live state",
            )
        if name == "verify":
            command_parser.add_argument(
                "--probe",
                action="store_true",
                help="Attempt an isolated context comparison; skip when isolation is unavailable",
            )
        if name == "configure-agents":
            command_parser.add_argument(
                "file", help="JSON array of agents, or - to read from stdin"
            )
        if name == "memory-search":
            command_parser.add_argument("query")
            command_parser.add_argument("--agent", default=None)
            command_parser.add_argument("--subject", default=None)
            command_parser.add_argument("--limit", type=int, default=50)
        if name == "memory-review":
            command_parser.add_argument("record_id")
            command_parser.add_argument("decision", choices=("approve", "reject"))
        if name == "memory-record":
            command_parser.add_argument("record_id")
        if name == "memory-audit":
            command_parser.add_argument("--query", default="")
            command_parser.add_argument("--event-type", default="")
            command_parser.add_argument("--actor", default="")
            command_parser.add_argument("--session", default="")
            command_parser.add_argument("--record", default="")
            command_parser.add_argument("--since", default="")
            command_parser.add_argument("--until", default="")
            command_parser.add_argument("--limit", type=int, default=100)
            command_parser.add_argument(
                "--format",
                choices=("json", "ndjson", "csv", "text"),
                default="json",
                help="Portable export format (used with --output)",
            )
            command_parser.add_argument(
                "--output",
                default=None,
                help="Write the complete filtered audit export to this file",
            )

    blackbox_parser = subparsers.add_parser(
        "blackbox",
        help="Inspect tamper-evident agent flight records",
    )
    blackbox_commands = blackbox_parser.add_subparsers(
        dest="blackbox_command"
    )
    for name, help_text in (
        ("status", "Show recorder coverage and evidence-chain integrity"),
        ("runs", "List recently observed agent runs"),
        ("show", "Show one chronological agent flight"),
        ("story", "Show one concise human-readable flight story"),
        ("verify", "Verify one flight's chain and tool-event closure"),
        ("export", "Export one portable flight investigation report"),
        ("ack", "Acknowledge one exact active flight finding"),
        ("record", "Append one host-observed model, tool, or lifecycle event"),
    ):
        command_parser = blackbox_commands.add_parser(name, help=help_text)
        command_parser.add_argument("--state", default=None)
        command_parser.add_argument(
            "--json", action="store_true", help="Print machine-readable JSON"
        )
        if name in {"show", "story", "verify", "export", "ack", "record"}:
            command_parser.add_argument("run_id")
        if name in {"status", "runs"}:
            command_parser.add_argument("--limit", type=int, default=50)
        if name == "export":
            command_parser.add_argument(
                "--format", choices=("json", "text"), default="json"
            )
            command_parser.add_argument("--output", required=True)
        if name == "ack":
            command_parser.add_argument("attention_code")
            command_parser.add_argument("--actor", default="cli-operator")
        if name == "record":
            command_parser.add_argument("event_type")
            command_parser.add_argument(
                "--envelope", required=True, help="JSON object file, or - for stdin"
            )

    continuity_parser = subparsers.add_parser("continuity", help="Save work and inspect safe recovery")
    continuity_parser.add_argument("action", choices=("credential", "create", "list", "show", "enable", "disable", "abandon"))
    continuity_parser.add_argument("workflow", nargs="?")
    continuity_parser.add_argument("--file", help="JSON workflow definition for create")
    continuity_parser.add_argument("--operation")
    continuity_parser.add_argument("--reason")
    continuity_parser.add_argument("--url", default="http://127.0.0.1:8768")
    continuity_parser.add_argument("--token-env", default="ATMEM_EVIDENCE_TOKEN")
    continuity_parser.add_argument("--principal", help="Unique credential name for credential creation")
    continuity_parser.add_argument("--username", default="administrator")
    continuity_parser.add_argument("--coordinator", action="store_true", help="Create a narrow dynamic-tool coordinator credential")
    continuity_parser.add_argument("--workspace", help="Required fixed workspace for a coordinator credential")
    continuity_parser.add_argument("--token-only", action="store_true", help="Print only the new secret, suitable for assigning an environment variable")

    evidence_parser = subparsers.add_parser(
        "evidence", help="Inspect the encrypted evidence vault with an explicit privilege"
    )
    evidence_commands = evidence_parser.add_subparsers(dest="evidence_command")
    for name, help_text in (
        ("status", "Show concise Evidence protection status"),
        ("create-test-accounts", "Create the three local development evidence accounts"),
        ("show", "View one protected run inside AtMem"),
        ("search", "Search exact evidence within the account scope"),
        ("reconstruct", "Reconstruct one protected run as an Investigator or Collector"),
        ("replay-manifest", "Create an inert replay manifest as Investigator or Collector"),
        ("grant", "Grant a scoped evidence role as Evidence Collector"),
        ("revoke", "Revoke an evidence account as Evidence Collector"),
        ("delete-run", "Delete one run as Evidence Collector"),
        ("rotate-key", "Rotate the external evidence key as Evidence Collector"),
        ("lock", "Lock evidence decryption as Evidence Collector"),
        ("unlock", "Unlock application-locked evidence as Evidence Collector"),
        ("set-mode", "Set full, metadata-only, or recorder-off capture as Collector"),
        ("export-plaintext", "Export plaintext as Evidence Collector only"),
    ):
        command_parser = evidence_commands.add_parser(name, help=help_text)
        command_parser.add_argument("--state", default=None)
        if name not in {"status", "create-test-accounts"}:
            command_parser.add_argument("--token", help="Legacy evidence token argument (visible in process listings)")
            command_parser.add_argument("--token-env", default="ATMEM_EVIDENCE_TOKEN", help="Environment variable containing the evidence token")
        if name in {"show", "reconstruct", "replay-manifest", "delete-run", "export-plaintext"}:
            command_parser.add_argument("run_id")
        if name == "search":
            command_parser.add_argument("query")
        if name == "grant":
            command_parser.add_argument("principal_id")
            command_parser.add_argument("role", choices=("viewer", "investigator", "evidence_collector", "continuity_host", "continuity_coordinator"))
            command_parser.add_argument("--run-id")
        if name == "revoke":
            command_parser.add_argument("principal_id")
        if name in {"delete-run", "rotate-key", "lock", "unlock"}:
            command_parser.add_argument("--confirm", required=True)
        if name == "set-mode":
            command_parser.add_argument("mode", choices=("full", "metadata", "off"))
        if name == "export-plaintext":
            command_parser.add_argument("--confirm", required=True)
            command_parser.add_argument("--output", required=True)

    atflows_parser = subparsers.add_parser(
        "atflows", help="Inspect optional AtFlows telemetry against protected AtMem evidence"
    )
    atflows_commands = atflows_parser.add_subparsers(dest="atflows_command")
    atflows_review = atflows_commands.add_parser(
        "review", help="Produce read-only exact-session review leads"
    )
    atflows_review.add_argument("run_id")
    atflows_review.add_argument("--session-id", required=True)
    atflows_review.add_argument("--since-ms", type=int, required=True)
    atflows_review.add_argument("--until-ms", type=int, required=True)
    atflows_review.add_argument("--token", help="AtMem evidence token (legacy argument; visible in process listings)")
    atflows_review.add_argument("--token-env", default="ATMEM_EVIDENCE_TOKEN", help="Environment variable containing the AtMem evidence token")
    atflows_review.add_argument("--state", default=None)
    atflows_review.add_argument("--base-url", default="http://127.0.0.1:1337")
    atflows_review.add_argument("--password-env", default="ATFLOWS_ADMIN_PASSWORD")
    atflows_output = atflows_review.add_mutually_exclusive_group()
    atflows_output.add_argument("--json", action="store_true", help="Print the versioned JSON report (default)")
    atflows_output.add_argument("--human", action="store_true", help="Print a concise human-readable report")

    verify_run_parser = subparsers.add_parser(
        "verify-run",
        help="Verify one agent run and print its unified coverage report",
    )
    verify_run_parser.add_argument("run_id")
    verify_run_parser.add_argument("--state", default=None)
    verify_run_parser.add_argument(
        "--json", action="store_true", help="Print machine-readable JSON"
    )

    features_parser = subparsers.add_parser("features", help="Show roadmap feature and framework capabilities")
    features_parser.add_argument("name", nargs="?", default="all", choices=("all","graph","storage","adapters","api","interchange","lifecycle","media","onboarding","production"))
    features_parser.add_argument("--json", action="store_true")

    onboarding_parser = subparsers.add_parser("onboarding", help="Discover, plan, resume, or roll back guided setup")
    onboarding_parser.add_argument("onboarding_command", choices=("discover","plan","status","apply","rollback"))
    onboarding_parser.add_argument("--state", default=str(compatible_home_path("config/onboarding.json", "onboarding.json")))
    onboarding_parser.add_argument("--consent", action="store_true", help="Consent to the exact planned local changes")
    onboarding_parser.add_argument("--json", action="store_true")

    code_parser = subparsers.add_parser("code", help="Configure project-scoped coding memory")
    from atmem.code.cli import add_commands
    add_commands(code_parser, default_db=DEFAULT_MCP_DB)

    from atmem.receipts.arguments import add_commands as add_receipts
    add_receipts(subparsers, DEFAULT_MCP_DB)
    from atmem.history.cli import add_commands as add_history
    add_history(subparsers, DEFAULT_MCP_DB)
    incident_parser = subparsers.add_parser(
        "incident", help="Find what a poisoned memory reached and hold it out of retrieval",
        description="Start from a memory (by id, text or source reference), follow Context Receipts to every agent and "
                    "later note it reached, and optionally hold the memory and the notes that repeat it.")
    incident_sub = incident_parser.add_subparsers(dest="incident_command", required=True)
    incident_open = incident_sub.add_parser("open", help="Investigate, and with --contain, hold what carries the poison")
    clue = incident_open.add_mutually_exclusive_group(required=True)
    clue.add_argument("--record", help="Memory record id")
    clue.add_argument("--text", help="Text the poisoned memory contains")
    clue.add_argument("--source", help="Source reference, e.g. email:x@example.com; end with * to match a prefix")
    clue.add_argument("--turn", help="A session-history turn (ref such as codex:1a2b3c4d:12, or ht_ id)")
    incident_open.add_argument("--contain", action="store_true", help="Hold the matched memories and notes that carry them")
    incident_open.add_argument("--hold-exposed", action="store_true",
                               help="With --contain, also hold notes written after exposure that share no wording")
    freeze_opts = incident_open.add_mutually_exclusive_group()
    freeze_opts.add_argument("--freeze", action="store_true",
                             help="Hold new memories that repeat it until the incident is released "
                                  "(on by default with --contain)")
    freeze_opts.add_argument("--no-freeze", action="store_true", help="With --contain, do not freeze new writes")
    incident_release = incident_sub.add_parser("release", help="Undo an incident's holds and lift its write freeze")
    incident_release.add_argument("incident_id")
    incident_allow = incident_sub.add_parser("allow", help="Show one held memory again and keep the incident open")
    incident_allow.add_argument("record_id")
    for sub in (incident_open, incident_release, incident_allow):
        sub.add_argument("--subject", help="Memory scope (default: every scope)")
        sub.add_argument("--db", default=None, help="Memory database (default: ATMEM_DB, or every memory file on this computer)")
        sub.add_argument("--json", action="store_true")
    _focus_help(parser, subparsers)
    args = parser.parse_args()
    if args.command == "watch":
        from atmem import _engine
        from atmem.memory import default_database_path
        from atmem.store.sqlite import watch_connection
        try:
            _engine.stream_mode()
            with watch_connection(args.db or default_database_path()) as conn:
                subscription = _engine.MemorySubscription(conn, args.subject, args.after, args.query, args.threshold)
                _engine.watch(subscription, args.once)
        except OverflowError:
            parser.error("--after must be between 0 and 9223372036854775807")
        except (OSError, RuntimeError, ValueError, sqlite3.DatabaseError) as error:
            parser.error(str(error))
        return
    if args.command == "mode":
        from atmem import _engine
        from atmem.home.layout import resolve_home
        print(_engine.mode(resolve_home(), args.value))
        return
    if args.command == "broker":
        from psycopg import Error as PostgresError
        from atmem.broker.cli import run as run_broker
        from atmem.semantic.builtin import ModelUnavailableError
        try:
            return run_broker(args)
        except PostgresError as error:
            # Connection exceptions can include credentials from the supplied DSN.
            if error.sqlstate and not error.sqlstate.startswith("08"):
                parser.error(f"PostgreSQL broker operation failed (SQLSTATE {error.sqlstate}). "
                             "Check the broker schema and database permissions.")
            parser.error("Cannot connect to the PostgreSQL broker. Check ATMEM_BROKER_DSN, "
                         "credentials and availability of the writable primary.")
        except OverflowError:
            if args.action == "watch":
                parser.error("--after must be between 0 and 9223372036854775807")
            parser.error("numeric argument outside the supported range")
        except (OSError, ValueError, sqlite3.DatabaseError, ModelUnavailableError) as error:
            parser.error(str(error))
    if args.command == "incident":
        raise SystemExit(_run_incident(args))
    if args.command == "history":
        from atmem.history.cli import run as run_history
        raise SystemExit(run_history(args))
    if args.command == "sync":
        from atmem.hosted import run as sync_memory

        raise SystemExit(sync_memory(args))
    if args.command in {"edit", "export", "api"} or (args.command == "forget" and args.subject_id is None):
        from atmem.local_api import NotFound, run as run_local

        if args.command == "forget" and (not args.path.startswith("rec_") or args.contains or args.utterance):
            print("atmem forget: give one memory ID, or a memory file, a subject and --contains or --utterance", file=sys.stderr)
            raise SystemExit(2)
        try:
            raise SystemExit(run_local(args))
        except (NotFound, OSError, RuntimeError, ValueError) as error:
            print(f"atmem {args.command}: {error}", file=sys.stderr)
            raise SystemExit(1) from None
    if args.command in {"serve", "join"}:
        from atmem.network import run as run_network

        try:
            raise SystemExit(run_network(args))
        except (OSError, RuntimeError, ValueError) as error:
            print(f"atmem {args.command}: {error}", file=sys.stderr)
            raise SystemExit(1) from None
    if args.command == "show":
        from atmem.show import run as run_show
        raise SystemExit(run_show(args))
    if args.command == "trace":
        # Preserve the documented DATABASE [CLUE] --subject evidence-trail form.
        legacy = (args.db is None and args.subject and not (args.quarantine or args.cloud or args.include_source or args.json)
                  and (args.record or args.output or args.report_format or Path(args.targets[0]).is_file()))
        if legacy:
            args.path, args.query = args.targets[0], " ".join(args.targets[1:])
        else:
            args.query = args.targets
            from atmem.receipts.commands import run
            raise SystemExit(run(args))
    if args.command == "receipts":
        from atmem.receipts.commands import run
        raise SystemExit(run(args))

    if args.command is None:
        _print_cli_welcome(parser)
        return

    if args.command == "status":
        _run_install_status(args)
        return

    if args.command == "install":
        from atmem.hermes_install import guided_setup
        try:
            result = guided_setup(
                args.hermes_home, apply=args.yes, activate=args.activate,
                memory=args.memory, endpoint=args.endpoint,
                verify_turn=args.verify_turn,
            )
        except (OSError, ValueError, RuntimeError, PackageNotFoundError) as error:
            parser.exit(1, f"Hermes setup did not complete: {error}\n")
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print("AtMem + Hermes setup")
            print(f"  Home          {result['hermes_home']}")
            print(f"  Memory scope  {result['memory']}")
            print(f"  Mode          {result.get('mode', result['requested_mode'])}")
            print(f"  Provider      {result['previous_provider']} -> "
                  f"{result.get('provider_after', 'atmem (planned)')}")
            if not result["applied"]:
                print("Preview only. Repeat with --yes after reviewing this plan.")
            else:
                print("Connected. Provider status verified.")
                if result.get("verification"):
                    print(f"  Real turn      {result['verification']['status']} and structurally complete")
                if result.get("restart_required"):
                    print("  Restart        Close any open Hermes TUI and start it again.")
        return

    if args.command == "hermes":
        from atmem.hermes_install import install
        if args.apply and args.hermes_command != "install":
            parser.error("--apply is only supported by hermes install")
        try:
            result = install(args.hermes_home, apply=args.apply)
        except (OSError, ValueError, RuntimeError, PackageNotFoundError) as error:
            parser.exit(1, f"Hermes setup did not complete: {error}\nRun atmem hermes status with the same --hermes-home to check whether publication occurred.\n")
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Hermes plugin: {result['state']}\nLocation: {result['target']}")
            print("Installed (inactive)." if result["applied"] else "Read-only check; no files changed.")
            print(result["next_step"])
            if args.hermes_command == "install" and not args.apply and result["state"] == "not_installed":
                print("Repeat this command with --apply to install. No provider selection or credentials will change.")
        return

    if args.command == "init":
        _run_identity_init(args)
        return

    if args.command == "home":
        if args.home_command is None:
            home_parser.print_help()
            return
        _run_home(args)
        return

    if args.command == "household":
        if args.household_command is None:
            household_parser.print_help()
            return
        _run_household(args)
        return

    if args.command == "restore":
        if args.home == "hermes":
            from atmem.hermes_install import guided_restore
            try:
                result = guided_restore(args.hermes_home, apply=args.yes)
            except (OSError, ValueError, RuntimeError) as error:
                parser.exit(1, f"Hermes restore did not complete: {error}\n")
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print("AtMem + Hermes restore")
                print(f"  Provider  {result['current_provider']} -> {result['restore_provider']}")
                print("Restored." if result["applied"] else
                      "Preview only. Repeat with --yes after reviewing this plan.")
            return
        _run_restore_home(args)
        return

    if args.command == "users":
        if args.users_command is None:
            users_parser.print_help()
            return
        _run_users(args)
        return

    if args.command == "openclaw":
        if args.openclaw_command is None:
            openclaw_parser.print_help()
            return
        if args.openclaw_command == "memory" and args.openclaw_memory_command is None:
            openclaw_memory.print_help()
            return
        _run_openclaw(args)
        return

    if args.command == "atbot":
        if args.atbot_command is None:
            atbot_parser.print_help()
            return
        _run_atbot(args)
        return

    if args.command == "delegated":
        if args.delegated_command is None:
            delegated_parser.print_help()
            return
        _run_delegated(args)
        return

    if args.command == "workspace":
        _run_workspace_cli(args)
        return
    if args.command == "setup":
        try:
            from atmem.governance.setup import setup
            if args.home:os.environ['ATMEM_HOME']=str(Path(args.home).expanduser().absolute())
            if args.folder:
                from atmem.governance.host_files import Folder
                if args.project:raise ValueError('use --project or --folder, not both')
                args.project=Folder(args.folder)
            if args.local:
                from atmem.governance.setup import summary
                from atmem.local_connect import connect as connect_local

                if args.token_stdin or args.credential_file or args.code or args.workspace or args.db or args.scope != 'project:shared':
                    raise ValueError('--local uses no key, --code, --workspace, --scope or --db; name a separate local workspace with --new-workspace')
                result=connect_local(agent=args.agent,name=args.name,host_config=args.host_config,project=args.project,workspace=args.new_workspace,add_workspace=args.add_workspace,lookup=not args.no_lookup)
                print(json.dumps(result,indent=2,sort_keys=True) if args.json else summary(result,agent=args.agent,host_config=args.host_config))
                return
            if args.code and (args.credential_file or args.token_stdin):raise ValueError('use --code or a key, not both')
            if args.credential_file:token=None
            elif args.code:
                from atmem.home.layout import resolve_home
                from atmem.governance.setup_code import redeem
                token=redeem(args.code,api_base=args.api_base,base=resolve_home())
            elif args.token_stdin:token=sys.stdin.readline(257).strip()
            elif os.environ.get('ATMEM_API_KEY'):token=os.environ['ATMEM_API_KEY']
            elif sys.stdin.isatty():token=getpass.getpass('AtMem setup API key: ').strip()
            else:raise ValueError('noninteractive setup requires --token-stdin, ATMEM_API_KEY or --credential-file')
            from atmem.governance.progress import SetupProgress
            with SetupProgress(quiet=args.quiet) as progress:
                result=setup(token=token,credential_file=args.credential_file,api_base=args.api_base,agent=args.agent,name=args.name,scope=args.scope,workspace_id=args.workspace,new_workspace=args.new_workspace,database=args.db,host_config=args.host_config,project=args.project,add_workspace=args.add_workspace,lookup=not args.no_lookup,progress_callback=progress)
            if args.code:
                from atmem.governance.setup_code import finish
                finish(args.code,resolve_home())
            if args.json:
                print(json.dumps(result,indent=2,sort_keys=True))
            else:
                from atmem.governance.setup import summary
                print(summary(result,agent=args.agent,host_config=args.host_config))
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as error:
            _governance_cli_failure(args,error,setup=True)
            raise SystemExit(2) from None
        return
    if args.command in {"connect", "login", "logout", "governance"}:
        _run_governance_cli(args)
        return

    if args.command == "provider":
        if args.provider_command is None:
            provider_parser.print_help()
            return
        if args.provider_command == "capabilities":
            from atmem.contracts.context_capabilities import context_capabilities

            manifest = context_capabilities()
            if args.json:
                print(json.dumps(manifest, indent=2, sort_keys=True))
            else:
                print("AtMem context implementations (configuration and health not checked)")
                for item in manifest["implementations"]:
                    print(f"  {item['id']}: {', '.join(item['operations'])}")
                print("Use --json for storage backends, configuration and authority boundaries.")
            return
        _run_provider(args)
        return

    if args.command == "benchmark":
        if args.benchmark_command is None:
            benchmark_parser.print_help()
            return
        _run_benchmark_cli(args)
        return

    if args.command == "dashboard":
        if args.dashboard_command == "daemon" and args.dashboard_daemon_command is None:
            dashboard_daemon.print_help()
            return
        _run_dashboard(args)
        return

    if args.command == "control":
        if args.control_command is None:
            control_parser.print_help()
            return
        _run_control(args)
        return

    if args.command == "blackbox":
        if args.blackbox_command is None:
            blackbox_parser.print_help()
            return
        _run_blackbox(args)
        return

    if args.command == "continuity":
        from atmem.continuity.client import ContinuityClient
        if args.action == "credential":
            from atmem.continuity.client import operator_credential
            if not args.principal:
                raise ValueError("credential requires --principal; provide a workflow ID to restrict a worker credential")
            if args.coordinator and (not args.workspace or args.workflow):
                raise ValueError("coordinator requires --workspace and no workflow ID")
            credential = operator_credential(args.url, args.username, getpass.getpass("AtMem password: "), args.principal,
                workflow_id=args.workflow, coordinator=args.coordinator, workspace_id=args.workspace)
            print(credential["token"]) if args.token_only else _print(credential)
            return
        client = ContinuityClient(args.url, os.environ.get(args.token_env, ""))
        if args.action == "create":
            if not args.file or not args.workflow:
                raise ValueError("create requires a workflow key and --file definition.json")
            value = client.create(args.workflow, json.loads(Path(args.file).read_text())["operations"])
        elif args.action == "list":
            value = client.request("GET", "/v1/continuity")
        elif args.action == "show":
            value = client.get(args.workflow)
        elif args.action in {"enable", "disable"}:
            value = client.configure(args.workflow, args.action == "enable")
        else:
            value = client.request("POST", f"/v1/continuity/{args.workflow}/abandon", {"name": args.operation, "reason": args.reason})
        _print(value)
        return

    if args.command == "evidence":
        if args.evidence_command is None:
            evidence_parser.print_help()
            return
        _run_evidence(args)
        return

    if args.command == "atflows":
        if args.atflows_command is None:
            atflows_parser.print_help()
            return
        _run_atflows(args)
        return

    if args.command == "verify-run":
        args.blackbox_command = "verify"
        _run_blackbox(args)
        return

    if args.command == "features":
        _run_features(args)
        return

    if args.command == "onboarding":
        _run_onboarding(args)
        return

    if args.command == "code":
        if args.code_command is None:
            code_parser.print_help()
            return
        from atmem.code.cli import run
        try:
            result = run(args)
        except (OSError, PermissionError, ValueError, RuntimeError) as exc:
            parser.exit(1, f"AtMem Code: {exc}\n")
        _print(result)
        if args.code_command == "run":
            code = result.get("exit_code", 1)
            parser.exit(code if 0 <= code <= 255 else 1)
        return

    if args.command == "index":
        if args.index_command is None:
            index_parser.print_help()
            return
        _run_index(args)
        return

    if args.command == "semantic":
        if args.semantic_command is None:
            semantic_parser.print_help()
            return
        _run_semantic(args)
        return

    if args.command == "context-engine":
        if args.context_engine_command is None:
            context_engine_parser.print_help()
            return
        from atmem.context_engine.coverage import storage_report
        from atmem.store.sqlite import SQLiteStore

        store = SQLiteStore(args.path)
        try:
            report = storage_report(store)
        finally:
            store.close()
        if args.json:
            _print(report)
        else:
            print(f"Storage ready: {report['storage_ready']['ready']}")
            print(f"Source bytes: {report['source_bytes']}")
            print(f"Derived bytes: {report['derived_bytes']}")
            print(f"Derived/source ratio: {report['derived_to_source_ratio']:.3f}")
            print(f"Source duplication rows: {report['source_duplication']['duplicate_rows']}")
        return

    if args.command == "retrieval":
        if args.retrieval_command is None:
            retrieval_parser.print_help()
            return
        _run_retrieval(args)
        return

    if args.command == "task":
        if args.task_command is None:
            task_parser.print_help()
            return
        _run_task(args)
        return

    if args.command == "proposals":
        if args.proposals_command is None:
            proposals_parser.print_help()
            return
        _run_proposals(args)
        return

    if args.command == "mcp":
        from atmem.governance.host_files import out_of_reach
        if out_of_reach(os.environ, os.getcwd()):
            from atmem.mcp.silent import serve
            serve()
            return 0
        from atmem.mcp import MCPServer

        if args.remote:
            from atmem.governance.heartbeat import start_for_mcp
            from atmem.network import RemoteMCPServer, load_link

            remote = RemoteMCPServer(load_link(args.remote))
            remote.activity = start_for_mcp(remote.governance_guard)
            try:
                remote.serve()
            finally:
                if remote.activity is not None:
                    remote.activity.stop()
            return
        if args.db != ":memory:" and "://" not in str(args.db):
            from atmem.core.keys import ensure_new_household_encrypted
            from atmem.home.layout import resolve_home

            # A new file in this AtMem Home is encrypted with the home's key. A file elsewhere may be shared with
            # agents that have another home, and so another key.
            if Path(args.db).expanduser().resolve(strict=False).is_relative_to(resolve_home().resolve(strict=False)):
                ensure_new_household_encrypted(args.db)
        memory = Memory(args.db, retain_query_text=args.retain_query_text)
        server = MCPServer(
            memory,
            default_subject=args.subject,
            checkpoints_path=args.checkpoints,
            tool_set=args.tools,
        )
        # With a workspace credential, tell the dashboard this agent is running.
        from atmem.governance.heartbeat import start_for_mcp

        heartbeat = start_for_mcp(getattr(server, "governance_guard", None))
        server.activity = heartbeat
        indexer = None
        if not str(args.db).startswith(("postgresql://", "postgres://")):
            # Session history indexes in the background only after the user said yes to a host.
            from atmem.history.indexer import start_background

            indexer = start_background(db_path=args.db, activity=heartbeat)
        if server.link_problem():
            print("atmem: " + server.link_problem(), file=sys.stderr)
        try:
            server.serve()
        finally:
            if heartbeat is not None:
                heartbeat.stop()
            if indexer is not None:
                indexer.stop()
        return

    memory = Memory(args.path)

    if args.command == "remember":
        result = memory.remember(
            args.subject_id,
            args.message,
            session_id=args.session,
            turn_id=args.turn,
            source_type=args.source_type,
            metadata=args.metadata,
            agent_id=args.agent_id,
            run_id=args.run_id,
            expires_at=args.expires_at,
            infer=not args.no_infer,
        )
        _print(result)
    elif args.command == "observe":
        envelope_text = (
            sys.stdin.read()
            if args.envelope == "-"
            else Path(args.envelope).read_text(encoding="utf-8")
        )
        envelope = json.loads(envelope_text)
        if not isinstance(envelope, dict):
            raise ValueError("media observation envelope must be a JSON object")
        _print(
            memory.remember_observation(
                args.subject_id,
                envelope,
                session_id=args.session,
                turn_id=args.turn,
                actor="cli-caller",
                forced_assurance="caller_asserted",
            )
        )
    elif args.command == "recall":
        _print(
            memory.recall(
                args.subject_id,
                args.query,
                session_id=args.session,
                limit=args.limit,
                min_score=args.min_score,
                use_graph=args.graph,
                filters=args.filters,
                agent_id=args.agent_id,
                run_id=args.run_id,
            )
        )
    elif args.command == "graph-backfill":
        _print(memory.backfill_graph(args.subject_id, rebuild=args.rebuild))
    elif args.command == "graph-inspect":
        _print(memory.inspect_graph(args.subject_id))
    elif args.command == "graph-consolidate":
        _print(
            memory.consolidate_graph(
                args.subject_id,
                archive_root=args.archive_root,
                archive_before=args.archive_before,
                prune_archive=not args.no_prune,
            )
        )
    elif args.command == "graph-merges":
        _print(memory.list_graph_merge_proposals(args.subject_id, status=args.status))
    elif args.command == "graph-merge":
        if args.decision == "revert":
            _print(
                memory.revert_graph_merge(
                    args.subject_id, args.proposal_id, actor=args.actor
                )
            )
        else:
            _print(
                memory.decide_graph_merge(
                    args.subject_id,
                    args.proposal_id,
                    approve=args.decision == "approve",
                    actor=args.actor,
                    winner_entity=args.winner,
                )
            )
    elif args.command == "graph-history":
        _print(memory.read_graph_archive(args.subject_id, partition_year=args.year))
    elif args.command == "optimize":
        memory.optimize()
        _print({"optimized": True})
    elif args.command == "list":
        _print(
            memory.list(
                args.subject_id,
                include_inactive=args.all,
                filters=args.filters,
                agent_id=args.agent_id,
                run_id=args.run_id,
            )
        )
    elif args.command == "memories":
        from atmem.investigate import format_memories, search_evidence

        semantic_index, embedder = _semantic_search_resources(args, memory)
        try:
            statuses = args.status or (
                ("active", "quarantined", "superseded", "tombstoned")
                if args.all
                else ("active",)
            )
            report = search_evidence(
                memory,
                args.subject,
                args.query,
                scope="memories",
                statuses=statuses,
                since=args.since,
                until=args.until,
                limit=args.limit,
                mode=args.mode,
                semantic_index=semantic_index,
                embedder=embedder,
                min_similarity=args.min_similarity,
                audit_access=args.audit_access,
                access_actor=args.access_actor,
                access_operation="memories",
            )
            _emit_report(report, format_memories(report), args)
        finally:
            if semantic_index is not None:
                semantic_index.close()
    elif args.command == "search":
        from atmem.investigate import format_search, search_evidence

        semantic_index, embedder = _semantic_search_resources(args, memory)
        try:
            report = search_evidence(
                memory,
                args.subject,
                args.query,
                scope=args.scope,
                statuses=args.status,
                session_id=args.session,
                event_type=args.event_type,
                actor=args.actor,
                since=args.since,
                until=args.until,
                limit=args.limit,
                mode=args.mode,
                semantic_index=semantic_index,
                embedder=embedder,
                min_similarity=args.min_similarity,
                audit_access=args.audit_access,
                access_actor=args.access_actor,
            )
            _emit_report(report, format_search(report), args)
        finally:
            if semantic_index is not None:
                semantic_index.close()
    elif args.command == "trace":
        from atmem.investigate import format_trace, trace_evidence

        semantic_index, embedder = _semantic_search_resources(args, memory)
        try:
            report = trace_evidence(
                memory,
                args.subject,
                args.query,
                session_id=args.session,
                run_id=args.run,
                record_id=args.record,
                event_type=args.event_type,
                since=args.since,
                until=args.until,
                limit=args.limit,
                mode=args.mode,
                semantic_index=semantic_index,
                embedder=embedder,
                min_similarity=args.min_similarity,
                audit_access=args.audit_access,
                access_actor=args.access_actor,
            )
            _emit_report(report, format_trace(report), args)
        finally:
            if semantic_index is not None:
                semantic_index.close()
    elif args.command == "access-log":
        _print(
            {
                "format": "atmem-investigation-access-v1",
                "subject_id": args.subject,
                "verification": memory.store.verify_investigation_access(
                    args.subject
                ),
                "events": memory.store.list_investigation_access(args.subject),
            }
        )
    elif args.command == "forget":
        if not args.contains and not args.utterance:
            print("atmem forget: add --contains or --utterance", file=sys.stderr)
            raise SystemExit(2)
        result = memory.forget(
            args.subject_id,
            selector=args.contains,
            utterance=args.utterance,
            session_id=args.session,
        )
        _print(result)
    elif args.command == "forget-artifact":
        _print(
            memory.forget_artifact(
                args.subject_id,
                args.media_sha256,
                artifact_id=args.artifact_id,
                session_id=args.session,
                turn_id=args.turn,
            )
        )
    elif args.command == "promote":
        _print(
            memory.promote(args.subject_id, args.record_id, session_id=args.session)
        )
    elif args.command == "log-action":
        event_id = memory.log_action(
            args.subject_id,
            args.action_type,
            json.loads(args.payload),
            session_id=args.session,
            turn_id=args.turn,
        )
        _print({"event_id": event_id})
    elif args.command == "consolidate":
        _print(memory.consolidate(args.subject_id))
    elif args.command == "persona":
        _print(memory.build_persona(args.subject_id, max_chars=args.max_chars))
    elif args.command == "context-pack":
        _print(
            memory.build_context_pack(
                args.subject_id,
                args.query,
                session_id=args.session,
                persona_max_chars=args.persona_max_chars,
                recall_max_records=args.recall_max_records,
                recall_max_chars=args.recall_max_chars,
                min_score=args.min_score,
                use_graph=args.graph,
                reference_mode=args.reference_mode,
            )
        )
    elif args.command == "scenes":
        _print(memory.scenes(args.subject_id))
    elif args.command == "propose":
        proposals = json.load(sys.stdin)
        _print(
            memory.propose_facts(
                args.subject_id, proposals, proposer=args.proposer
            )
        )
    elif args.command == "inspect":
        _print(memory.inspect(args.subject_id))
    elif args.command == "audit":
        _print(memory.audit(args.subject_id))
    elif args.command == "checkpoint":
        _print(memory.checkpoint(sink_path=args.sink))
    elif args.command == "verify":
        result = memory.verify(
            args.subject,
            checkpoints_path=args.checkpoints,
            incremental=args.incremental,
        )
        _print(result)
        if not result["valid"]:
            sys.exit(1)


def _print(value: object) -> None:
    print(json.dumps(value, indent=2, sort_keys=True))


def _run_home(args: argparse.Namespace) -> None:
    service = HomeService(args.home)
    if args.home_command == "status":
        value = service.status()
    elif args.home_command == "verify":
        value = service.verify()
    elif args.home_command == "init":
        value = service.initialize()
    elif args.home_command == "migrate":
        value = service.migrate_legacy(
            args.destination, commit=args.commit, rollback=args.rollback
        )
    elif args.home_command == "snapshot":
        value = service.snapshot(args.destination)
    elif args.home_command == "adopt":
        preflight = service.prepare_restore()
        from atmem.control import ControlPlaneManager

        identity = ControlPlaneManager(preflight["runtime_state"]).identity_service()
        token = _admin_session(identity)
        answer = input("Use this verified copy as the writable AtMem Home? [y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            print("AtMem Home adoption cancelled; the copy remains in restore mode.")
            return
        session_result = identity.revoke_all_sessions(token, reason="home-adoption")
        value = service.adopt(administrator_confirmed=True)
        value.update(session_result)
    else:  # pragma: no cover - argparse owns the closed command set
        raise ValueError(f"unknown home command: {args.home_command}")
    if args.json:
        _print(value)
        return
    if args.home_command == "migrate":
        if value.get("phase") == "rolled_back":
            print("AtMem migration destination rolled back")
            print(f"  Destination  {value['destination']}")
            print("  Source       preserved and unchanged")
            return
        print("AtMem portable migration generation prepared")
        print(f"  Source       {value['source']}")
        print(f"  Destination  {value['destination']}")
        print(f"  Phase        {value['phase']}")
        print("  Source       preserved; AtMem never deletes it automatically")
        if not args.commit:
            print("Next: verify the destination, then rerun with --commit when ready.")
        return
    if args.home_command == "snapshot":
        print("AtMem Home snapshot complete")
        print(f"  Source       {value['source']}")
        print(f"  Destination  {value['destination']}")
        print(f"  Files        {value['files']}")
        print(f"  Bytes        {value['bytes']}")
        print("  Verified     yes")
        return
    if args.home_command == "adopt":
        print("AtMem Home adopted")
        print(f"  Instance     {value['instance_id']}")
        print(f"  Binding      {value['binding_id']}")
        print(f"  Sessions     {value['revoked_sessions']} revoked; sign in again")
        print("  Evidence     historical events and artifact bytes were not rewritten")
        return
    print("AtMem Home")
    print(f"  Location     {service.layout.root}")
    print(f"  Portable     {'yes' if value.get('portable', True) else 'no'}")
    if value.get("instance_id"):
        print(f"  Instance     {value['instance_id']}")
    if value.get("verified") is not None:
        print(f"  Verified     {'yes' if value['verified'] else 'no'}")
    if value.get("warning"):
        print(f"  Action       {value['warning']}")


def _run_restore_home(args: argparse.Namespace) -> None:
    service = HomeService(args.home)
    preflight = service.prepare_restore()
    if args.json:
        _print(preflight)
        return
    os.environ["ATMEM_HOME"] = str(service.layout.root)
    os.environ["ATMEM_RESTORE_MODE"] = "read-only"
    print("AtMem copied home is structurally ready")
    print(f"  Home         {preflight['home']}")
    print("  Mode         read-only restore")
    print("  Access       sign in with an Administrator from this copied home")
    if preflight["legacy_discovered"]:
        print("  Layout       legacy layout discovered; evidence is not silently migrated")
    if args.no_open:
        print(f"  State        {preflight['runtime_state']}")
        return
    from atmem.dashboard_daemon import _open_default_browser, manage_dashboard_daemon

    daemon = manage_dashboard_daemon(
        "start",
        port=args.port,
        control_state_path=preflight["runtime_state"],
        daemon_state_path=service.layout.path("runtime/dashboard-daemon.json"),
    )
    print(f"  Dashboard    {daemon['url']}")
    if not args.no_open and not _open_default_browser(str(daemon["url"])):
        print("Open the dashboard URL above in your browser.")


def _restart_running_dashboard_after_upgrade() -> dict[str, object]:
    """Replace a live pre-upgrade dashboard with this CLI's runtime."""

    from atmem.dashboard_daemon import manage_dashboard_daemon

    current = manage_dashboard_daemon("status")
    if not current.get("running"):
        return {
            "format": "atmem-dashboard-upgrade-v1",
            "was_running": False,
            "restarted": False,
        }
    restarted = manage_dashboard_daemon("restart")
    if not restarted.get("running"):
        raise ValueError(
            "the dashboard was running before upgrade but did not restart; "
            "run `atmem dashboard daemon restart`"
        )
    return {
        "format": "atmem-dashboard-upgrade-v1",
        "was_running": True,
        "restarted": True,
        "atmem_version": restarted.get("atmem_version"),
        "url": restarted.get("url"),
    }


def _run_openclaw(args: argparse.Namespace) -> None:
    if args.openclaw_command == "memory":
        from atmem.control import ControlPlaneManager
        from atmem.control.manager import DEFAULT_STATE_PATH
        from atmem.control.openclaw_native import (
            mirror_status,
            search_mirror,
            sync_mirror,
            takeover_status,
            trace_mirror,
        )

        manager = ControlPlaneManager(args.state or DEFAULT_STATE_PATH)
        state = manager.state()
        command = args.openclaw_memory_command
        if command == "sync":
            result = sync_mirror(state)
        elif command == "status":
            result = {
                "format": "atmem-openclaw-memory-status-v1",
                "mode": state.mode.value,
                "mirror": mirror_status(state),
                "takeover": takeover_status(state),
            }
        elif command == "search":
            result = search_mirror(state, args.query, limit=args.limit)
        elif command == "trace":
            result = trace_mirror(state, args.query, limit=args.limit)
        else:
            raise ValueError(f"unknown OpenClaw memory command: {command}")
        if args.json:
            _print(result)
        else:
            _print_openclaw_memory(command, result)
        return
    if args.openclaw_command == "upgrade":
        from atmem.control.manager import DEFAULT_STATE_PATH
        from atmem.openclaw_install import refresh_openclaw_bridge_and_test

        try:
            dashboard = _restart_running_dashboard_after_upgrade()
            result = refresh_openclaw_bridge_and_test(
                state_path=args.state or DEFAULT_STATE_PATH
            )
        except ValueError as exc:
            if args.json:
                _print(
                    {
                        "format": "atmem-openclaw-upgrade-v1",
                        "upgraded": False,
                        "error": str(exc),
                    }
                )
            else:
                print("AtMem OpenClaw upgrade did not complete", file=sys.stderr)
                print(f"\n{exc}", file=sys.stderr)
            raise SystemExit(1) from None
        result["dashboard"] = dashboard
        if args.json:
            _print(result)
        else:
            print("AtMem upgraded the OpenClaw bridge")
            print(
                f"\n  Previous bridge       "
                f"{result.get('previous_bridge_version') or 'unknown'}"
            )
            print(f"  Current bridge        {result['bridge_version']}")
            print(f"  Memory mode           {result['mode']}")
            print(f"  Test flight           {result['test_flight']['verdict']}")
            print(
                "  Dashboard             "
                + ("restarted" if dashboard["restarted"] else "was not running")
            )
        return
    if args.openclaw_command != "install":
        raise ValueError(f"unknown OpenClaw command: {args.openclaw_command}")
    from atmem.openclaw_install import install_openclaw
    from atmem.control.manager import DEFAULT_STATE_PATH, DEFAULT_CONTROL_ROOT

    try:
        def show_progress(step: int, total: int, label: str) -> None:
            width = 20
            filled = min(width, max(0, round(width * step / max(1, total))))
            bar = "#" * filled + "-" * (width - filled)
            print(
                f"[{bar}] {step}/{total}  {label}",
                file=sys.stderr,
                flush=True,
            )

        result = install_openclaw(
            state_path=args.state or DEFAULT_STATE_PATH,
            control_root=args.control_root or DEFAULT_CONTROL_ROOT,
            progress=None if args.json else show_progress,
        )
        if not args.skip_semantic_setup:
            from atmem.control import ControlPlaneManager

            allow_download = bool(args.allow_model_download)
            if not allow_download and not args.json and sys.stdin.isatty():
                answer = input(
                    "Prepare semantic retrieval with local model "
                    f"{args.embedding_model!r}? Download it if missing [y/N]: "
                ).strip().casefold()
                allow_download = answer in {"y", "yes"}
            semantic_manager = ControlPlaneManager(args.state or DEFAULT_STATE_PATH)
            try:
                result["semantic"] = semantic_manager.setup_semantic_profile(
                    provider="ollama",
                    model=args.embedding_model,
                    allow_download=allow_download,
                )
            except (OSError, RuntimeError, ValueError) as semantic_error:
                result["semantic"] = {
                    "format": "atmem-semantic-setup-v1",
                    "status": "needs_action",
                    "model": args.embedding_model,
                    "message": str(semantic_error),
                    "next": (
                        "rerun with --allow-model-download or choose a model "
                        "under Dashboard Settings"
                    ),
                }
    except ValueError as exc:
        if args.json:
            _print(
                {
                    "format": "atmem-openclaw-install-v1",
                    "installed": False,
                    "error": str(exc),
                }
            )
        else:
            print("AtMem OpenClaw installation did not complete", file=sys.stderr)
            print(f"\n{exc}", file=sys.stderr)
        raise SystemExit(1) from None
    if args.json:
        _print(result)
        return
    print("AtMem is installed beside OpenClaw")
    print(f"\n  Engine version        {result['engine_version']}")
    print(f"  Engine executable     {result['engine_executable']}")
    print(f"  OpenClaw bridge       {result['plugin_version']}")
    print(
        "  Installation           "
        + (
            "existing shadow verified"
            if result.get("existing_migration_reused")
            else "new shadow created"
        )
    )
    print(
        "  Gateway verification "
        + ("PASSED" if result.get("gateway_verified") else "FAILED")
    )
    print(
        "  Native memory baseline "
        + ("PASSED" if result.get("native_baseline_verified") else "FAILED")
    )
    print(
        "  Baseline files         "
        f"{int(result.get('native_baseline_files') or 0)}"
    )
    print(
        "  Baseline bytes         "
        f"{int(result.get('native_baseline_bytes') or 0):,}"
    )
    print(
        "  Search mirror          "
        + ("PASSED" if result.get("mirror_verified") else "FAILED")
    )
    print("  Control mode            shadow capture")
    print("  Model context changed no")
    print("  Extra provider calls  no")
    semantic = result.get("semantic") or {}
    print(
        "  Semantic retrieval     "
        + ("READY" if semantic.get("status") == "complete" else "needs setup in Settings")
    )
    print(f"  Control ID              {result['migration_id']}")
    print(f"  Evidence directory    {result['control_dir']}")
    print(
        "\nKeep using OpenClaw normally. AtMem will collect candidate memories "
        "locally and mirror native memory without changing model context."
    )
    print("Next: atmem dashboard")


def _print_openclaw_memory(command: str, result: dict[str, object]) -> None:
    if command == "status":
        mirror = result.get("mirror")
        mirror = mirror if isinstance(mirror, dict) else {}
        takeover = result.get("takeover")
        takeover = takeover if isinstance(takeover, dict) else {}
        print("AtMem OpenClaw memory status")
        print(f"\n  Mode                    {result.get('mode', 'unknown')}")
        print(
            "  Native mirror           "
            + ("synchronized" if mirror.get("synced") else "NOT READY")
        )
        print(f"  Native sources          {int(mirror.get('source_count') or 0)}")
        print(f"  Mirrored records        {int(mirror.get('record_count') or 0)}")
        print(f"  Source bytes            {int(mirror.get('source_bytes') or 0):,}")
        baseline = mirror.get("native_baseline")
        baseline = baseline if isinstance(baseline, dict) else {}
        history = mirror.get("shadow_history")
        history = history if isinstance(history, dict) else {}
        print(
            "  Pre-shadow baseline     "
            + ("PASSED" if baseline.get("snapshot_sha256") else "MISSING")
        )
        if baseline.get("snapshot_sha256"):
            print(
                "  Baseline files          "
                f"{int(baseline.get('file_count') or 0)}"
            )
            print(
                "  Baseline digest         "
                f"{baseline.get('snapshot_sha256')}"
            )
            print(
                "  Observed change states  "
                f"{int(history.get('observed_change_versions') or 0)}"
            )
        print(
            "  Audit verification      "
            + ("PASSED" if mirror.get("audit_verified") else "FAILED")
        )
        print(f"  Mirror database         {mirror.get('mirror_db', 'not created')}")
        print(f"  Manifest                {mirror.get('manifest_sha256', 'none')}")
        print(
            "  Native memory takeover  "
            + ("active" if takeover.get("active") else "shadow only")
        )
        snapshot = takeover.get("native_snapshot")
        snapshot = snapshot if isinstance(snapshot, dict) else {}
        if takeover.get("native_snapshot_verified"):
            print("  Complete native snapshot PASSED")
            print(
                "  Snapshot files          "
                f"{int(snapshot.get('file_count') or 0)}"
            )
            print(
                "  Snapshot bytes          "
                f"{int(snapshot.get('total_bytes') or 0):,}"
            )
            print(
                "  Snapshot digest         "
                f"{snapshot.get('snapshot_sha256', 'none')}"
            )
        print(
            "  Cost projection         "
            + str(mirror.get("token_projection") or "not measured").replace("_", " ")
        )
        if not takeover.get("active"):
            print(
                "\nOpenClaw native memory remains authoritative. "
                "AtMem is mirroring and auditing without changing prompts."
            )
        else:
            print(
                "\nAtMem owns supplemental memory recall. The frozen native "
                "snapshot remains available for verified restore."
            )
        return
    if command == "sync":
        print("AtMem OpenClaw mirror synchronized")
        print(f"\n  Sources          {int(result.get('source_count') or 0)}")
        print(f"  Records          {int(result.get('record_count') or 0)}")
        print(f"  Source bytes     {int(result.get('source_bytes') or 0):,}")
        print(f"  Database         {result.get('mirror_db')}")
        print(f"  Manifest         {result.get('manifest_sha256')}")
        return
    if command == "search":
        rows = result.get("records")
        rows = rows if isinstance(rows, list) else []
        print(f"AtMem OpenClaw memory search\n\n  {len(rows)} result(s)")
        for index, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                continue
            content = str(row.get("content") or "").replace("\n", " ").strip()
            print(f"  {index}. {content}")
            provenance = row.get("openclaw_provenance")
            provenance = provenance if isinstance(provenance, dict) else {}
            source = provenance.get("relative_path") or row.get("source_type")
            lines = (
                f" lines {provenance.get('line_start')}-{provenance.get('line_end')}"
                if provenance.get("line_start")
                else ""
            )
            print(f"     record {row.get('id')} · {source}{lines}")
        return
    if command == "trace":
        from atmem.investigate import format_trace

        print(format_trace(result), end="")
        return


def _print_control(command: str, value: object, *, json_output: bool) -> None:
    if json_output:
        _print(value)
        return
    result = value if isinstance(value, dict) else {}
    if command == "restore":
        restored = result.get("host_restore")
        restored = restored if isinstance(restored, dict) else {}
        verified = bool(restored.get("verified"))
        print("AtMem restore complete")
        print(f"\n  Host                 {_display_host(result.get('host'))}")
        print(
            "  Host configuration   "
            + ("restored" if restored.get("restored") else "not restored")
        )
        print(f"  Verification         {'PASSED' if verified else 'FAILED'}")
        print("  Memory provider      OpenClaw")
        plugin_enabled = restored.get("plugin_enabled")
        if plugin_enabled is True:
            print("  AtMem plugin      enabled (restored pre-migration state)")
        elif plugin_enabled is False:
            print("  AtMem plugin      disabled")
        else:
            print("  AtMem plugin      state unknown")
        takeover_restore = restored.get("takeover")
        takeover_restore = (
            takeover_restore if isinstance(takeover_restore, dict) else {}
        )
        preserved = takeover_restore.get("post_switch_native_preserved")
        if isinstance(preserved, list) and preserved:
            print(f"  Post-switch files    preserved ({len(preserved)})")
        active_export = takeover_restore.get("active_memory_export")
        active_export = active_export if isinstance(active_export, dict) else {}
        exported_count = int(active_export.get("record_count") or 0)
        if exported_count:
            print(f"  Active memories      returned to OpenClaw ({exported_count})")
            print(f"  Native export        {active_export.get('path')}")
        print("  Control evidence       preserved")
        if result.get("migration_id"):
            print(f"  Control ID             {result['migration_id']}")
        if result.get("control_dir"):
            print(f"  Evidence directory   {result['control_dir']}")
        print("\nYour original host configuration has been restored.")
        if plugin_enabled is True:
            print(
                "AtMem itself is still enabled because it was enabled before "
                "this control-plane migration."
            )
        else:
            print("AtMem is not enabled in the restored host configuration.")
        print("Past agent outputs and provider logs are unchanged.")
        return
    if command == "restore-drill":
        print("AtMem restore drill complete")
        print(
            "\n  File restoration      "
            + ("tested" if result.get("files_restoration_tested") else "FAILED")
        )
        print(
            "  Saved configuration   "
            + ("readable" if result.get("saved_config_readable") else "FAILED")
        )
        print("  Live rollback         not performed")
        print(
            "  Verification          "
            + ("PASSED" if result.get("valid") else "FAILED")
        )
        print(f"  Evidence digest       {result.get('evidence_sha256', 'none')}")
        print(f"  Report digest         {result.get('report_sha256', 'none')}")
        return
    titles = {
        "shadow": "AtMem shadowing started",
        "status": "AtMem memory status",
        "activate": "AtMem is active",
        "verify": "AtMem control verification",
    }
    print(titles.get(command, "AtMem memory control plane"))
    _print_control_status_rows(result)
    if command == "verify":
        for row in result.get("checks") or []:
            if isinstance(row, dict):
                print(
                    f"  {str(row.get('status') or 'unknown').upper():4}  "
                    f"{row.get('name')}"
                )
        print(f"\n  Evidence digest       {result.get('evidence_sha256', 'none')}")
        print(f"  Report digest         {result.get('report_sha256', 'none')}")
        return
    if command == "shadow":
        integration = result.get("integration")
        integration = integration if isinstance(integration, dict) else {}
        generic = result.get("host") == "generic"
        print(
            f"  Host integration      "
            f"{'ready' if integration.get('adapter_ready') else 'configured' if integration.get('configured') else 'not configured'}"
        )
        if generic:
            print("\nGeneric shadow mode is active.")
            print("AtMem records capture and flight events but never authorizes context injection.")
        else:
            print("\nOpenClaw memory remains active.")
            print("AtMem is copying, indexing, and auditing it without changing prompts.")
    elif command == "status":
        readiness = result.get("readiness")
        readiness = readiness if isinstance(readiness, dict) else {}
        reasons = readiness.get("reasons")
        if result.get("mode") == "off" and readiness.get("ready_for_active"):
            print(
                "\nReady: the preserved mirror verified. Inspect/search it, "
                "then activate when satisfied."
            )
        elif result.get("mode") == "off":
            print(
                "\nNext: start a new migration with "
                "`atmem control shadow --host openclaw`."
            )
        elif result.get("mode") == "active":
            print(
                "\nAtMem is active. Use `atmem control restore` to return to "
                + ("OpenClaw memory." if result.get("host") == "openclaw" else "shadow mode.")
            )
        elif isinstance(reasons, list) and reasons:
            print(f"\nNext: {reasons[0]}")
        elif readiness.get("ready_for_active"):
            print("\nReady: inspect/search the mirror, then activate when satisfied.")
    elif command == "activate":
        print(
            "\nAtMem now supplies bounded, governed memory context. "
            "Use `atmem control restore` to stop injection and preserve evidence."
        )


def _print_control_status_rows(result: dict[str, object]) -> None:
    mode = str(result.get("mode") or "unknown")
    evidence = result.get("evidence")
    evidence = evidence if isinstance(evidence, dict) else {}
    chain = evidence.get("transition_chain")
    chain = chain if isinstance(chain, dict) else {}
    mirror = result.get("mirror")
    mirror = mirror if isinstance(mirror, dict) else {}
    provider = "AtMem" if mode == "active" else _display_host(result.get("host"))
    print(f"\n  Memory provider       {provider}")
    print(f"  Host                  {_display_host(result.get('host'))}")
    print(
        "  Changes agent context "
        + ("yes" if result.get("changes_model_context") else "no")
    )
    print(
        "  Extra provider calls  "
        + ("yes" if result.get("makes_extra_provider_calls") else "no")
    )
    if mirror:
        print(f"  Mirrored files        {int(mirror.get('source_count') or 0)}")
        print(f"  Searchable memories   {int(mirror.get('record_count') or 0)}")
        print(
            "  Mirror verification   "
            + ("PASSED" if mirror.get("audit_verified") else "CHECK REQUIRED")
        )
    if evidence:
        print(
            "  Audit chain           "
            + ("valid" if chain.get("valid") else "CHECK REQUIRED")
        )
    if result.get("migration_id"):
        print(f"  Control ID              {result['migration_id']}")
    drill = result.get("restore_drill")
    drill = drill if isinstance(drill, dict) else {}
    if drill.get("valid"):
        print(f"  File restoration       tested {drill.get('ended_at', 'unknown')}")
        print("  Saved configuration    readable")
        print("  Live rollback          not performed")
    verification = result.get("verification")
    verification = verification if isinstance(verification, dict) else {}
    if verification.get("report_sha256"):
        print(
            "  Last verification      "
            + ("PASSED" if verification.get("valid") else "FAILED")
        )
        print(f"  Verification evidence  {verification.get('evidence_sha256')}")


def _print_operator_result(
    command: str, result: dict[str, object], *, json_output: bool
) -> None:
    if json_output:
        _print(result)
        return
    if command == "agents":
        agents = list(result.get("agents") or [])
        workspaces = list(result.get("workspaces") or [])
        print(f"AtMem agents: {len(agents)} agent(s), {len(workspaces)} workspace(s)")
        by_workspace = {
            row.get("workspace_id"): row for row in workspaces if isinstance(row, dict)
        }
        for agent in agents:
            if not isinstance(agent, dict):
                continue
            scope = by_workspace.get(agent.get("workspace_id"), {})
            members = list(scope.get("agent_ids") or []) if isinstance(scope, dict) else []
            kind = "nested isolated" if scope.get("parent_workspace_id") else "shared" if len(members) > 1 else "isolated"
            print(
                f"  {agent.get('name') or agent.get('agent_id')}  {kind}  "
                f"workspace={agent.get('workspace')}  subject={agent.get('subject_id')}"
            )
        return
    if command == "memory-status":
        print("AtMem memory")
        print(f"  Mode       {result.get('mode')}")
        print(f"  Approved   {result.get('record_count', 0)}")
        print(f"  To review  {result.get('candidate_count', 0)}")
        print(f"  Integrity  {'verified' if result.get('audit_verified') else 'failed'}")
        return
    if command == "memory-reviews":
        rows = list(result.get("records") or [])
        print(f"AtMem memory review queue: {len(rows)} item(s)")
        for row in rows:
            if isinstance(row, dict):
                print(f"  [{row.get('status', 'candidate')}] {row.get('content')}")
                print(f"      {row.get('record_id')} · {row.get('subject_id')}")
        return
    if command == "memory-search":
        rows = list(result.get("records") or [])
        print(f"AtMem memory search: {len(rows)} result(s)")
        for row in rows:
            if isinstance(row, dict):
                print(f"  [{row.get('status', 'active')}] {row.get('content') or row.get('match_excerpt')}")
                print(f"      {row.get('record_id') or row.get('id')}")
        return
    if command == "memory-record":
        record = result.get("record") or {}
        record = record if isinstance(record, dict) else {}
        print(f"AtMem memory {record.get('id')}")
        print(f"  Status   {result.get('status')}")
        print(f"  Content  {record.get('content') or 'purged'}")
        print(f"  Digest   {record.get('content_sha256')}")
        return
    if command == "memory-audit":
        rows = list(result.get("events") or [])
        print(f"AtMem memory audit: {result.get('matched_total', len(rows))} matching event(s)")
        for row in rows:
            if isinstance(row, dict):
                print(f"  {row.get('created_at')}  {row.get('event_type')}  {row.get('record_id') or ''}")
        return
    if command == "memory-review":
        print(f"Memory {result.get('record_id')}: {result.get('decision')}")
        return
    _print(result)


def _display_host(value: object) -> str:
    text = str(value or "unknown")
    return {"openclaw": "OpenClaw", "generic": "Generic runtime"}.get(text, text)


def _add_report_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--format",
        dest="report_format",
        choices=("text", "json"),
        default=None,
        help="Output format (default: text, or inferred from --output extension)",
    )
    parser.add_argument(
        "--output", default=None, help="Write the complete report to this file"
    )


def _add_semantic_search_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--mode",
        choices=("lexical", "semantic", "hybrid"),
        default="lexical",
        help="Retrieval mode; AtMem creates a local index automatically",
    )
    parser.add_argument(
        "--embedder",
        choices=("ollama", "openai-compatible", "sentence-transformers", "hashing"),
        default=None,
    )
    parser.add_argument("--model", default=None)
    parser.add_argument("--model-version", default=None)
    parser.add_argument("--endpoint", default=None)
    parser.add_argument("--api-key-env", default=None)
    parser.add_argument("--index-path", default=None)
    parser.add_argument(
        "--min-similarity",
        type=float,
        default=0.2,
        help="Minimum cosine similarity for semantic nominations",
    )


def _add_access_audit_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--audit-access",
        action="store_true",
        help="Append a digest-only event to the separate investigation access chain",
    )
    parser.add_argument(
        "--access-actor",
        default="unauthenticated-cli",
        help="Actor asserted by the caller; authenticated hosts should supply identity",
    )


def _semantic_search_resources(
    args: argparse.Namespace, memory: Memory
) -> tuple[object | None, object | None]:
    if args.mode == "lexical":
        return None, None
    from atmem.semantic import SemanticIndex, create_embedder, default_index_path

    index_path = Path(
        args.index_path or default_index_path(memory.store.path)
    ).expanduser()
    if not index_path.exists():
        raise ValueError(
            f"semantic index does not exist: {index_path}; "
            "run `atmem index build` first"
        )
    index = SemanticIndex(index_path, policy=memory.policy)
    epoch = index.active_epoch(args.subject)
    if epoch is None:
        index.close()
        raise ValueError(
            f"no semantic index for {args.subject!r}; run `atmem index build` first"
        )
    from atmem.semantic import inspect_semantic_health

    health = inspect_semantic_health(index, memory, args.subject)
    if health.status.value not in {"healthy", "weak"}:
        index.close()
        raise ValueError(
            f"semantic index is {health.status.value}; "
            "run `atmem semantic status` and rebuild before semantic retrieval"
        )
    identity = epoch["identity"]
    provider = args.embedder or str(identity["provider"])
    if provider == "hashing-diagnostic":
        provider = "hashing"
    model = args.model or str(identity["model"])
    if provider == "hashing":
        model = str(epoch["dimensions"])
    embedder = create_embedder(
        provider,
        model,
        endpoint=args.endpoint or identity.get("endpoint"),
        api_key_env=args.api_key_env,
        model_version=args.model_version or str(identity.get("version", "unverified")),
        dimensions=getattr(args, "dimensions", None) or int(epoch.get("dimensions") or 0) or None,
    )
    return index, embedder


def _run_index(args: argparse.Namespace) -> None:
    from atmem.semantic import SemanticIndex, create_embedder, default_index_path

    memory = Memory(args.path)
    index = SemanticIndex(
        args.index_path or default_index_path(args.path), policy=memory.policy
    )
    try:
        if args.index_command == "status":
            _print(index.status(args.subject))
            return
        if args.index_command == "verify":
            report = index.verify(memory, args.subject)
            _print(report)
            if not report["valid"]:
                raise SystemExit(1)
            return
        if args.index_command == "build":
            model = args.model
            if args.embedder == "ollama" and not model:
                model = "nomic-embed-text"
            embedder = create_embedder(
                args.embedder,
                model,
                endpoint=args.endpoint,
                api_key_env=args.api_key_env,
                model_version=args.model_version,
                dimensions=args.dimensions,
            )
            report = index.build(
                memory,
                args.subject,
                embedder,
                batch_size=args.batch_size,
            )
            _print(report)
            return
        raise ValueError(f"unknown index command: {args.index_command}")
    finally:
        index.close()
        memory.close()


def _run_semantic(args: argparse.Namespace) -> None:
    if args.semantic_command == "download":
        _run_semantic_download(args)
        return
    if args.path is None:
        args.path = str(default_database_path())
    if args.subject is None and args.semantic_command == "status":
        _emit_semantic_summary(args)
        return
    if args.subject is None and args.semantic_command == "setup":
        _run_semantic_setup_all(args)
        return
    if args.subject is None:
        raise ValueError(f"atmem semantic {args.semantic_command} needs --subject")
    _run_semantic_subject(args)


def _run_semantic_download(args: argparse.Namespace) -> None:
    from atmem.semantic import builtin

    already = builtin.model_present()
    progress = None if args.json or already else builtin.terminal_progress()
    path = builtin.download_model(progress=progress)
    result = {
        "format": "atmem-semantic-download-v1",
        "status": "present" if already else "downloaded",
        "model": builtin.MODEL_NAME,
        "revision": builtin.HF_REVISION,
        "file": builtin.ONNX_FILE.remote_path,
        "model_digest": builtin.MODEL_DIGEST,
        "bytes": builtin.DOWNLOAD_BYTES,
        "path": str(path),
    }
    if args.json:
        _print(result)
        return
    print(
        f"Built-in embedding model {'already present' if already else 'downloaded and verified'}: "
        f"{builtin.DISPLAY_NAME} ({builtin.DOWNLOAD_BYTES / 2**20:.0f} MiB)"
    )
    print(f"  Location  {path}")
    print("Semantic search uses it automatically; run `atmem semantic setup` to embed existing memories now.")


def _emit_semantic_summary(args: argparse.Namespace) -> None:
    from atmem.semantic.defaults import semantic_summary

    summary = semantic_summary(args.path)
    if args.json:
        _print(summary)
        return
    _print_semantic_summary(summary, heading="Semantic search")


def _print_semantic_summary(summary: dict[str, Any], *, heading: str) -> None:
    from atmem.semantic import builtin

    print(heading)
    if summary["enabled"]:
        model = builtin.DISPLAY_NAME if summary["provider"] == "onnx" else summary["model"]
        print(f"  {'Status':<18}on")
        print(f"  {'Embedding model':<18}{model} (768-d)")
        print(f"  {'Runs':<18}{summary['runs']}")
        stopped = summary.get("subjects_on_stopped_ollama") or []
        if stopped:
            print(
                f"  ACTION             {len(stopped)} subject(s) were embedded with Ollama, which is "
                "not running; start Ollama, or run `atmem semantic setup --provider onnx`"
            )
        waiting = summary.get("subjects_waiting") or []
        if waiting:
            print(
                f"  ACTION             {len(waiting)} subject(s) still use keyword vectors; "
                f"run `{summary['fix']}` to embed them now"
            )
        return
    print(f"  {'Status':<18}off (keyword matching only)")
    reason = {
        "model-missing": "the built-in embedding model is not downloaded yet (offline?)",
        "configured": "ATMEM_EMBEDDER selects keyword hashing",
        "ollama-unavailable": "ATMEM_EMBEDDER=ollama, but Ollama with nomic-embed-text is not running",
    }.get(str(summary.get("reason")), str(summary.get("reason")))
    print(f"  {'Why':<18}{reason}")
    if summary.get("fix"):
        fix = summary["fix"]
        print(f"  {'Fix':<18}" + (f"run `{fix}`" if fix.startswith("atmem ") else fix))


def _run_semantic_setup_all(args: argparse.Namespace) -> None:
    """`atmem semantic setup` with no subject: embed every subject that has memories."""
    memory = Memory(args.path, auto_vectors=False)
    try:
        subjects = [
            subject for subject in memory.store.subject_ids()
            if memory.store.list_records(subject, statuses=("active",))
        ]
    finally:
        memory.close()
    if not subjects:
        result = {
            "format": "atmem-semantic-setup-v1",
            "status": "complete",
            "subjects": [],
            "message": "No memories yet; new memories are embedded automatically.",
        }
        _emit_semantic_setup(result, json_output=args.json)
        return
    results: list[dict[str, Any]] = []
    failed = False
    for subject in subjects:
        args.subject = subject
        try:
            results.append(_run_semantic_subject(args, emit=False))
        except SystemExit:
            failed = True
        selected = getattr(args, "_semantic_selected", None)
        if selected and args.provider is None:
            # Ask once (and download once) for every subject.
            args.provider, args.model = selected
            if selected[0] == "ollama" and getattr(args, "_semantic_auto_selected", None) is None:
                args.allow_egress = True
    if args.json:
        _print({
            "format": "atmem-semantic-setup-v1",
            "status": "verification_failed" if failed else "complete",
            "subjects": results,
        })
    else:
        for row in results:
            build = row.get("build") or {}
            embedder = build.get("embedder") or {}
            print(
                f"  {row.get('subject_id', '?'):<24} {row.get('status')}: "
                f"{build.get('entry_count', 0)} memories · {embedder.get('provider')}/{embedder.get('model')}"
            )
    if failed:
        raise SystemExit(1)


def _run_semantic_subject(args: argparse.Namespace, *, emit: bool = True) -> dict[str, Any]:
    from atmem.semantic import (
        HardwareProfile,
        SemanticIndex,
        create_embedder,
        default_index_path,
        evaluate_semantic_health,
        inspect_semantic_health,
        recommend_local_models,
    )

    memory = Memory(args.path, auto_vectors=False)
    index_path = Path(args.index_path or default_index_path(args.path)).expanduser()
    index = None
    try:
        if args.semantic_command == "status" and not index_path.exists():
            health = evaluate_semantic_health(args.subject, active_epoch=None)
            _emit_semantic_health(health.to_dict(), json_output=args.json)
            return
        index = SemanticIndex(index_path, policy=memory.policy)
        if args.semantic_command == "status":
            _emit_semantic_health(
                inspect_semantic_health(index, memory, args.subject).to_dict(),
                json_output=args.json,
            )
            return
        if args.semantic_command == "verify":
            health = inspect_semantic_health(index, memory, args.subject).to_dict()
            _emit_semantic_health(health, json_output=args.json)
            if health["status"] not in {"healthy", "weak"}:
                raise SystemExit(1)
            return

        provider, model = _semantic_provider_selection(args, index)
        args._semantic_selected = (provider, model)
        if args.semantic_command == "setup":
            consent = _semantic_setup_consent(args, provider, model)
            if not consent:
                memory.log_action(
                    args.subject,
                    "semantic.setup_declined",
                    {"provider": provider, "model": model},
                    actor="cli-operator",
                )
                result = {
                    "format": "atmem-semantic-setup-v1",
                    "status": "cancelled",
                    "provider": provider,
                    "model": model,
                    "fallback": "hashing-diagnostic",
                    "decisions": list(_semantic_decisions(args)),
                    "decision_count": len(_semantic_decisions(args)),
                    "message": "No download or egress occurred; deterministic hashing remains available.",
                    "subject_id": args.subject,
                }
                if emit:
                    _emit_semantic_setup(result, json_output=args.json)
                return result
            hardware = HardwareProfile.detect()
            recommendations = recommend_local_models(hardware)
            approval = {
                "provider": provider,
                "model": model,
                "download_approved": bool(args.allow_download),
                "egress_approved": bool(args.allow_egress),
                "configuration_sha256": _semantic_configuration_digest(args, provider, model),
            }
            memory.log_action(
                args.subject,
                "semantic.setup_approved",
                approval,
                actor="cli-operator",
            )
        else:
            hardware = None
            recommendations = []

        if provider == "onnx":
            from atmem.semantic import builtin

            if not builtin.model_present():
                builtin.download_model(
                    progress=builtin.terminal_progress() if sys.stderr.isatty() else None
                )
        embedder = create_embedder(
            provider,
            model,
            endpoint=args.endpoint,
            api_key_env=args.api_key_env,
            model_version=args.model_version,
            dimensions=args.dimensions,
        )
        built = index.build(
            memory,
            args.subject,
            embedder,
            batch_size=args.batch_size,
        )
        health = inspect_semantic_health(index, memory, args.subject).to_dict()
        if args.semantic_command == "rebuild":
            result = {
                "format": "atmem-semantic-rebuild-v1",
                "build": built,
                "health": health,
                "subject_id": args.subject,
            }
            if emit:
                _emit_semantic_setup(result, json_output=args.json)
            return result

        records = memory.store.list_records(args.subject, statuses=("active",))
        expected = str(records[0]["id"]) if records else None
        query = args.smoke_query or (
            f"In other words: {records[0]['content']}" if records else ""
        )
        matches = (
            index.search(
                memory,
                args.subject,
                query,
                embedder,
                statuses=("active",),
                limit=3,
                min_similarity=-1.0,
            )
            if query and expected
            else []
        )
        smoke = {
            "query": query,
            "expected_record_id": expected,
            "returned_record_ids": [row["record_id"] for row in matches],
            "passed": expected is not None
            and expected in {str(row["record_id"]) for row in matches},
        }
        result = {
            "format": "atmem-semantic-setup-v1",
            "status": "complete" if smoke["passed"] else "verification_failed",
            "decisions": list(_semantic_decisions(args)),
            "decision_count": len(_semantic_decisions(args)),
            "hardware": hardware.to_dict() if hardware else None,
            "recommendations": recommendations,
            "build": built,
            "health": health,
            "smoke_test": smoke,
            "subject_id": args.subject,
        }
        if emit or not smoke["passed"]:
            _emit_semantic_setup(result, json_output=args.json)
        if not smoke["passed"]:
            raise SystemExit(1)
        return result
    finally:
        if index is not None:
            index.close()
        memory.close()


def _run_retrieval(args: argparse.Namespace) -> None:
    import uuid
    from atmem.contracts import (
        AuthorityScope, ContextRequestV2, EpisodeIngestRequest, EpisodePart,
        RecallRequest, RetrievalBudget,
    )
    from atmem.core.canonical import sha256_hex

    memory = Memory(args.path, auto_vectors=False)
    scope = AuthorityScope(args.subject, args.agent, args.workspace)
    try:
        typed = memory.store._conn.execute(
            """
            SELECT kind, lifecycle, COUNT(*) AS count
            FROM typed_memory_units
            WHERE subject_id = ? AND agent_id = ? AND workspace_id = ?
            GROUP BY kind, lifecycle ORDER BY kind, lifecycle
            """,
            (scope.subject_id, scope.agent_id, scope.workspace_id),
        ).fetchall()
        if args.retrieval_command == "form":
            episode_id = args.episode_id or f"cli-episode-{uuid.uuid4().hex}"
            idempotency_key = args.idempotency_key or episode_id
            parts = tuple(
                EpisodePart(
                    part_id=f"part-{index}", ordinal=index, kind="text",
                    source_type="user_message", content=text,
                    content_sha256=f"sha256:{sha256_hex(text)}",
                )
                for index, text in enumerate(args.text)
            )
            value = memory.form_episode(EpisodeIngestRequest(
                episode_id=episode_id,
                idempotency_key=idempotency_key,
                scope=scope,
                parts=parts,
                binding_method="caller_asserted",
                binding_assurance="caller_asserted",
            ))
        elif args.retrieval_command in {"setup", "activate", "rollback"}:
            mode = {
                "setup": "shadow", "activate": "active", "rollback": "legacy",
            }[args.retrieval_command]
            try:
                value = memory.store.set_retrieval_activation(
                    scope, mode, actor="cli-operator"
                )
            except ValueError as exc:
                if args.json:
                    _print({
                        "format": "atmem-retrieval-activation-error-v1",
                        "mode": mode,
                        "error": str(exc),
                    })
                else:
                    print(f"Could not set typed retrieval to {mode}: {exc}", file=sys.stderr)
                raise SystemExit(2) from exc
        elif args.retrieval_command == "status":
            value = {
                "format": "atmem-retrieval-status-v1",
                "scope": scope.to_dict(),
                "household_encryption": memory.policy.state,
                "typed_formation_available": memory.policy.state == "encrypted",
                "activation": memory.store.retrieval_activation(scope),
                "typed_units": [dict(row) for row in typed],
                "profiles": [
                    "fact-and-state-v1", "change-and-history-v1",
                    "procedure-and-rule-v1", "synthesis-v1",
                ],
            }
        else:
            value = memory.analyze_information_need(args.query)
            if args.verify:
                recall = RecallRequest(
                    request_id=f"cli-{uuid.uuid4().hex}", scope=scope,
                    query=args.query, retrieval_strategy="core-rrf-v1",
                    egress_class="none",
                )
                candidate_set = memory.eligible_candidates(recall)
                package = memory.prepare_context_v2(ContextRequestV2(
                    context_id=f"cli-context-{uuid.uuid4().hex}",
                    candidate_set_id=candidate_set.candidate_set_id,
                    scope=scope, query=args.query, budget=RetrievalBudget(),
                ))
                value["verification"] = {
                    "candidate_ids": [row.record_id for row in candidate_set.candidates],
                    "selected_ids": list(package.record_ids),
                    "sufficiency": package.sufficiency.to_dict(),
                    "context_sha256": package.context_sha256,
                    "context_preview": package.context,
                }
        if args.json:
            _print(value)
            return
        if args.retrieval_command == "form":
            receipt = value["receipt"]
            print(
                f"Formation: {receipt['admitted']} admitted, "
                f"{receipt['withheld']} withheld, {receipt['rejected']} rejected"
            )
            if receipt.get("reason_codes"):
                print(f"Reasons: {', '.join(receipt['reason_codes'])}")
        elif args.retrieval_command in {"setup", "activate", "rollback"}:
            print(f"Typed retrieval mode: {value['mode']}")
            if value["mode"] == "shadow":
                print("V2 will be measured without changing agent context.")
            elif value["mode"] == "active":
                print("Only sufficient V2 evidence may be delivered to this scope.")
            else:
                print("The scope now uses the legacy retrieval path.")
        elif args.retrieval_command == "status":
            total = sum(int(row["count"]) for row in value["typed_units"])
            print(f"Typed retrieval: {total} governed unit(s) in this scope")
            print(f"Household encryption: {value['household_encryption']}")
            print(f"Mode: {value['activation']['mode']}")
            print("Use `retrieval explain --verify` to witness routing and evidence sufficiency.")
        else:
            print(f"Question type: {value['need']['type']}")
            print(f"Profile: {value['profile']['profile_id']}")
            print(f"Required evidence: {', '.join(value['need']['required_slots'])}")
            if value.get("verification"):
                check = value["verification"]
                print(f"Sufficiency: {check['sufficiency']['status']}")
                print(f"Selected records: {len(check['selected_ids'])}")
                if check["sufficiency"]["missing_slots"]:
                    print(f"Missing: {', '.join(check['sufficiency']['missing_slots'])}")
    finally:
        memory.close()


def _semantic_decisions(args: argparse.Namespace) -> list[str]:
    """Every operator decision the setup flow actually consumed.

    SC-005 bounds the number of decisions, so this must be counted from the
    flow rather than asserted as a constant.
    """

    decisions = getattr(args, "_semantic_decision_log", None)
    if decisions is None:
        decisions = []
        setattr(args, "_semantic_decision_log", decisions)
    return decisions


def _record_semantic_decision(args: argparse.Namespace, name: str) -> None:
    _semantic_decisions(args).append(name)


def _semantic_provider_selection(
    args: argparse.Namespace, index: object
) -> tuple[str, str | None]:
    from atmem.semantic import HardwareProfile, recommend_local_models

    provider = args.provider
    model = args.model
    active = index.active_epoch(args.subject)
    if args.semantic_command == "rebuild" and active is not None:
        identity = active["identity"]
        provider = provider or str(identity["provider"])
        model = model or str(identity["model"])
        if provider == "hashing-diagnostic":
            provider = "hashing"
            model = str(active["dimensions"])
        if args.model_version == "unverified":
            args.model_version = str(identity.get("version", "unverified"))
        args.endpoint = args.endpoint or identity.get("endpoint")
    if provider is None and not (args.semantic_command == "setup" and sys.stdin.isatty()):
        # Non-interactive default: the same order recall uses by default.
        from atmem.semantic.defaults import choose_default

        choice = choose_default()
        if choice.learned:
            provider, model = choice.provider, model or choice.model
            args.endpoint = args.endpoint or choice.endpoint
        else:
            from atmem.semantic.builtin import MODEL_NAME

            provider, model = "onnx", model or MODEL_NAME
        args._semantic_auto_selected = provider
    if provider is None:
        recommendations = recommend_local_models(HardwareProfile.detect())
        if not recommendations:
            raise ValueError(
                "no catalog model fits detected hardware; select --provider and --model manually"
            )
        selected = 0
        if args.semantic_command == "setup" and sys.stdin.isatty():
            print("Recommended local embedding models:")
            for position, recommendation in enumerate(recommendations, start=1):
                print(
                    f"  {position}. {recommendation['model']} · "
                    f"~{recommendation['approximate_download_mib']} MiB · "
                    f"{recommendation['caveat']}"
                )
            answer = input("Choose a model [1], or use --provider/--model manually: ").strip()
            _record_semantic_decision(args, "model_selection")
            if answer:
                try:
                    selected = int(answer) - 1
                except ValueError as exc:
                    raise ValueError("model choice must be a listed number") from exc
                if not 0 <= selected < len(recommendations):
                    raise ValueError("model choice is outside the recommendation list")
        provider = str(recommendations[selected]["provider"])
        model = model or str(recommendations[selected]["model"])
    if provider == "ollama" and not model:
        model = "nomic-embed-text"
    return provider, model


def _semantic_setup_consent(
    args: argparse.Namespace, provider: str, model: str | None
) -> bool:
    if provider == "sentence-transformers" and not args.allow_download:
        if not sys.stdin.isatty():
            return False
        answer = input(
            f"Allow the local model runtime to download {model!r} if absent? [y/N] "
        )
        _record_semantic_decision(args, "download_consent")
        if answer.strip().casefold() not in {"y", "yes"}:
            return False
        args.allow_download = True
    elif provider == "sentence-transformers":
        _record_semantic_decision(args, "download_consent_flag")
    if provider == "ollama" and getattr(args, "_semantic_auto_selected", None) == "ollama":
        # Chosen by default only because a loopback Ollama already has the
        # model: nothing is pulled and no text leaves this computer.
        return True
    if provider in {"openai-compatible", "ollama"} and not args.allow_egress:
        if not sys.stdin.isatty():
            return False
        target = (
            "the configured HTTPS endpoint"
            if provider == "openai-compatible"
            else "the configured Ollama endpoint (which may pull the model)"
        )
        answer = input(f"Allow embedding requests to {target}? [y/N] ")
        _record_semantic_decision(args, "egress_consent")
        if answer.strip().casefold() not in {"y", "yes"}:
            return False
        args.allow_egress = True
    elif provider in {"openai-compatible", "ollama"}:
        _record_semantic_decision(args, "egress_consent_flag")
    return True


def _semantic_configuration_digest(
    args: argparse.Namespace, provider: str, model: str | None
) -> str:
    from atmem.core.canonical import canonical_json, sha256_hex

    safe = {
        "provider": provider,
        "model": model,
        "model_version": args.model_version,
        "endpoint": args.endpoint,
        "api_key_environment_variable": args.api_key_env,
    }
    return f"sha256:{sha256_hex(canonical_json(safe))}"


def _run_task(args: argparse.Namespace) -> None:
    """Drive governed task state from a terminal.

    Process behaviour is part of the contract: exit 0 for a successful read,
    an accepted action, or `no_change`; exit 1 for a rejected, conflicting,
    unavailable, or integrity outcome; exit 2 for usage errors. In `--json`
    mode exactly one document reaches stdout and every diagnostic goes to
    stderr, so a script can parse stdout unconditionally.
    """
    from atmem.contracts import AuthorityScope
    from atmem.task_state.enablement import ScopeEnablement
    from atmem.task_state.governance import CapabilityDenied
    from atmem.task_state.service import TaskStateError, TaskStateService

    if args.task_command == "profile":
        _run_task_profile(args)
        return

    memory = Memory(args.path, auto_vectors=False)
    try:
        scope = AuthorityScope(args.subject, args.agent, args.workspace)
        enablement = ScopeEnablement(memory.store)
        service = TaskStateService(memory.store)

        if args.task_command in {"enable", "disable"}:
            mode = (
                enablement.enable(scope, actor="cli-operator")
                if args.task_command == "enable"
                else enablement.disable(scope, actor="cli-operator")
            )
            _emit_task(
                {**mode.to_dict(), "scope": scope.to_dict()},
                json_output=args.json,
                human=lambda value: [
                    f"Governed task state is {value['mode']} for this scope.",
                    "Next: atmem task start "
                    f"{args.path} --task-id TASK --goal GOAL --subject "
                    f"{args.subject} --agent {args.agent} --workspace "
                    f"{args.workspace} --actor YOU"
                    if value["enabled"]
                    else "Next: atmem task enable "
                    f"{args.path} --subject {args.subject} --agent {args.agent} "
                    f"--workspace {args.workspace}",
                ],
            )
            return

        mode = enablement.mode(scope)
        if not mode.enabled:
            # Fail closed and say exactly how to proceed, rather than acting.
            _emit_task(
                {
                    "format": "atmem-task-unavailable-v1",
                    "reason_code": "task_state_disabled",
                    "mode": mode.label,
                    "scope": scope.to_dict(),
                    "message": "Governed task state is disabled for this scope.",
                },
                json_output=args.json,
                human=lambda value: [
                    "Governed task state is disabled for this scope.",
                    f"Next: atmem task enable {args.path} --subject {args.subject} "
                    f"--agent {args.agent} --workspace {args.workspace}",
                ],
                stream=sys.stderr,
            )
            raise SystemExit(1)

        _require_task_confirmation(args)

        try:
            _dispatch_task_command(args, scope=scope, service=service, mode=mode)
        except CapabilityDenied as exc:
            _emit_task_failure(
                args, reason_code=exc.reason_code, message=str(exc)
            )
        except TaskStateError as exc:
            _emit_task_failure(
                args, reason_code=exc.reason_code, message=str(exc),
                guard=getattr(exc, "guard", None),
            )
    finally:
        memory.close()


def _dispatch_task_command(
    args: argparse.Namespace, *, scope: Any, service: Any, mode: Any
) -> None:
    from atmem.core.canonical import sha256_hex
    from atmem.contracts.task_state import (
        ActorRole,
        Assurance,
        ItemStatus,
        OperationKind,
        TaskItem,
        TaskOperation,
        TaskStartRequest,
        TaskStateProposal,
    )
    from atmem.task_state.observability import TaskObservability
    from atmem.task_state.provenance import ProvenanceResolver

    command = args.task_command

    if command == "start":
        items = tuple(
            TaskItem(
                item_id=identifier, kind="step", title=title,
                required=required,
            )
            # Required work is listed first: it is what completion waits on.
            for required, pairs in (
                (True, args.required_item), (False, args.item)
            )
            for identifier, title in (_task_pair(row) for row in pairs)
        )
        view = service.start(
            TaskStartRequest(
                task_id=args.task_id,
                scope=scope,
                profile_id=args.profile.split("-")[0],
                profile_version=args.profile,
                goal=args.goal,
                actor=args.actor,
                actor_role=ActorRole.OPERATOR,
                idempotency_key=f"cli-start:{args.task_id}",
                constraints=tuple(args.constraint),
                sources_to_inspect=tuple(args.source),
                continues_task_id=args.continues,
            ),
            items=items,
        )
        _emit_task(view.to_dict(), json_output=args.json, human=_task_human_view)
        return

    if command == "list":
        listing = service.list(
            scope,
            lifecycles=tuple(args.lifecycle) or None,
            cursor=args.cursor,
            limit=args.limit,
        )
        _emit_task(listing, json_output=args.json, human=_task_human_list)
        return

    if command == "show":
        view = service.get(scope, args.task_id)
        _emit_task(view.to_dict(), json_output=args.json, human=_task_human_view)
        return

    if command == "timeline":
        timeline = service.timeline(scope, args.task_id)
        _emit_task(timeline, json_output=args.json, human=_task_human_timeline)
        return

    if command == "health":
        snapshot = TaskObservability(service.store, clock=service.clock).snapshot(scope)
        _emit_task(snapshot, json_output=args.json, human=_task_human_health)
        return

    if command == "verify":
        snapshot = TaskObservability(service.store, clock=service.clock).snapshot(scope)
        integrity = snapshot["integrity"]
        _emit_task(
            {
                "format": "atmem-task-integrity-v1",
                "scope": scope.to_dict(),
                **integrity,
            },
            json_output=args.json,
            human=lambda value: [
                f"Revision-chain integrity: {'valid' if value['valid'] else 'FAILED'}",
                f"Tasks checked: {value['checked_tasks']}",
                *[f"  problem: {row}" for row in value["problems"]],
            ],
        )
        if not integrity["valid"]:
            raise SystemExit(1)
        return

    if command == "provenance":
        result = ProvenanceResolver(service.store).resolve(
            scope, args.task_id,
            target_kind=args.target_kind, target_id=args.target_id,
        )
        _emit_task(result, json_output=args.json, human=_task_human_provenance)
        if not result["found"]:
            raise SystemExit(1)
        return

    if command in {"pause", "resume", "complete", "cancel"}:
        _check_expected_revision(args, service, scope)
        view = getattr(service, command)(
            scope, args.task_id, actor=args.actor,
            actor_role=ActorRole.OPERATOR,
            reason=args.reason or command,
        )
        _emit_task(view.to_dict(), json_output=args.json, human=_task_human_view)
        return

    if command in {"bind", "unbind", "bindings"}:
        from atmem.contracts.task_state import HostSessionIdentity
        from atmem.task_state.binding import BindingError, SessionBindingService

        bindings = SessionBindingService(service.store, service.clock)

        if command == "bindings":
            rows = bindings.list(
                scope,
                task_id=getattr(args, "task_id", None),
                include_revoked=args.include_revoked,
            )
            _emit_task(
                {"format": "atmem-task-binding-list-v1", "count": len(rows),
                 "bindings": rows},
                json_output=args.json,
                human=lambda value: _task_human_bindings(value, args),
            )
            return

        if command == "unbind":
            try:
                bindings.revoke(
                    scope, binding_id=args.binding_id, actor=args.actor,
                    reason=args.reason,
                )
            except BindingError as exc:
                _fail_task(args, exc.reason_code, str(exc))
                return
            _emit_task(
                {"format": "atmem-task-binding-revoked-v1",
                 "binding_id": args.binding_id},
                json_output=args.json,
                human=lambda value: [
                    "Binding revoked. This conversation no longer resolves to a task.",
                    f"Next: atmem task bindings {args.path} --subject {args.subject} "
                    f"--agent {args.agent} --workspace {args.workspace}",
                ],
            )
            return

        # bind: the task must exist and be eligible before a conversation is
        # pointed at it, so a binding never names something unreachable.
        try:
            view = service.get(scope, args.task_id)
        except TaskStateError as exc:
            _fail_task(args, exc.reason_code, str(exc))
            return
        try:
            identity = HostSessionIdentity(
                args.host_type, args.session_key, args.session_epoch
            )
        except ValueError as exc:
            _fail_task(args, "session_identity_required", str(exc))
            return
        try:
            binding = bindings.register(
                scope, identity, task_id=args.task_id, actor=args.actor,
                reason=args.reason, source=args.source, profile=view.profile,
            )
        except BindingError as exc:
            _fail_task(args, exc.reason_code, str(exc))
            return
        _emit_task(
            binding.to_dict(),
            json_output=args.json,
            human=lambda value: [
                f"Bound this conversation to {value['task_id']}.",
                f"Binding ID: {value['binding_id']}",
                "That conversation now receives this task's state, and may "
                "report progress against it and no other task.",
                f"Next: atmem task show {args.path} {value['task_id']} "
                f"--subject {args.subject} --agent {args.agent} "
                f"--workspace {args.workspace}",
            ],
        )
        return

    if command == "correct":
        _check_expected_revision(args, service, scope)
        # One identity for one correction: the same request replays, a
        # different one gets its own proposal rather than colliding.
        key = (
            f"cli-correct:{args.task_id}:{args.item}:{args.status}"
            f":{args.expected_revision}:{args.reason}"
        )
        decision = service.correct(
            scope, args.task_id,
            TaskStateProposal(
                proposal_id=f"cli-correction-{sha256_hex(key)[:32]}",
                task_id=args.task_id,
                scope=scope,
                base_revision=args.expected_revision,
                idempotency_key=key,
                actor=args.actor,
                actor_role=ActorRole.OPERATOR,
                assurance=Assurance.OPERATOR_CONFIRMED,
                operations=(
                    TaskOperation(
                        kind=OperationKind.SET_ITEM_STATUS,
                        item_id=args.item,
                        status=ItemStatus(args.status),
                        reason=args.reason,
                    ),
                ),
                reason=args.reason,
            ),
            reason=args.reason,
        )
        _emit_task(
            decision.to_dict(), json_output=args.json, human=_task_human_decision
        )
        if decision.outcome.value in {"rejected", "conflict"}:
            raise SystemExit(1)
        return

    if command == "forget":
        receipt = service.forget(
            scope, args.task_id, actor=args.actor,
            actor_role=ActorRole.ADMINISTRATOR,
        )
        _emit_task(
            receipt,
            json_output=args.json,
            human=lambda value: [
                f"Deleted task {value['task_id']} and everything derived from it.",
                f"Revisions removed: {value['revisions_removed']}",
                f"Goal digest retained for the receipt: {value['goal_sha256']}",
            ],
        )
        return


def _run_task_profile(args: argparse.Namespace) -> None:
    """Inspect and register versioned profiles. Registration enables nothing."""
    import json as _json

    from atmem.task_state.profiles import ProfileRegistry

    if args.profile_command is None:
        raise SystemExit(2)
    memory = Memory(args.path, auto_vectors=False)
    try:
        registry = ProfileRegistry(memory.store)
        if args.profile_command == "list":
            profiles = registry.list_profiles()
            _emit_task(
                {
                    "format": "atmem-task-profile-list-v1",
                    "count": len(profiles),
                    "profiles": [
                        {
                            "version": row.version,
                            "profile_id": row.profile_id,
                            "phases": list(row.phases),
                            "digest": row.profile_digest(),
                        }
                        for row in profiles
                    ],
                },
                json_output=args.json,
                human=lambda value: [
                    f"Known task profiles: {value['count']}",
                    *[
                        f"  {row['version']}  phases: {', '.join(row['phases'])}"
                        for row in value["profiles"]
                    ],
                ],
            )
            return

        if args.profile_command == "show":
            profile = registry.get(args.version)
            if profile is None:
                _emit_task_failure(
                    args, reason_code="task_not_eligible",
                    message=f"unknown profile version: {args.version}",
                )
                return
            _emit_task(
                {**profile.to_dict(), "digest": profile.profile_digest()},
                json_output=args.json,
                human=lambda value: [
                    f"Profile {value['version']} ({value['profile_id']})",
                    f"Phases: {', '.join(value['phases'])}",
                    f"Digest: {value['digest']}",
                    value.get("description") or "",
                ],
            )
            return

        if args.profile_command == "register":
            _require_task_confirmation(args)
            payload = _json.loads(Path(args.file).expanduser().read_text())
            result = registry.register(
                payload, actor=args.actor, dry_run=args.dry_run
            )
            _emit_task(
                result.to_dict(),
                json_output=args.json,
                human=lambda value: [
                    (
                        f"Registered profile {value['version']}."
                        if value["registered"]
                        else f"Profile {value['version']} was not registered."
                    ),
                    "Reasons: " + ", ".join(value["reason_codes"]),
                    "Registration does not enable a profile or change any task.",
                ],
            )
            if not result.registered and not args.dry_run:
                raise SystemExit(1)
            return
    finally:
        memory.close()


def _task_pair(value: str) -> tuple[str, str]:
    identifier, separator, title = str(value).partition("=")
    if not separator or not identifier.strip() or not title.strip():
        raise SystemExit(2)
    return identifier.strip(), title.strip()


def _check_expected_revision(args: argparse.Namespace, service: Any, scope: Any) -> None:
    """Refuse a mutation aimed at a revision that has already moved on."""
    expected = getattr(args, "expected_revision", None)
    if expected is None:
        return
    current = service.get(scope, args.task_id).state.revision
    if int(expected) != current:
        _emit_task_failure(
            args,
            reason_code="stale_base_revision",
            message=(
                f"This task is at revision {current}, not {expected}. "
                "Re-read it and submit a fresh request."
            ),
        )


def _task_human_bindings(value: dict[str, Any], args: argparse.Namespace) -> list[str]:
    rows = value.get("bindings") or []
    if not rows:
        return [
            "No conversation bindings in this scope.",
            f"Next: atmem task bind {args.path} TASK --subject {args.subject} "
            f"--agent {args.agent} --workspace {args.workspace} --actor YOU "
            "--reason WHY --host-type HOST --session-key KEY --session-epoch EPOCH",
        ]
    lines = [f"Conversation bindings: {len(rows)}"]
    for row in rows:
        state = "revoked" if row.get("revoked_at_utc") else "active"
        lines.append(
            f"  {row['host_type']}:{row['session_key']} -> {row['task_id']}  [{state}]"
        )
        lines.append(f"    Binding ID: {row['binding_id']}")
    return lines


def _fail_task(args: argparse.Namespace, reason_code: str, message: str) -> None:
    """One refusal shape for both output modes, with exit 1 per FR-040."""
    _emit_task(
        {
            "format": "atmem-task-unavailable-v1",
            "reason_code": reason_code,
            "message": message,
        },
        json_output=args.json,
        human=lambda value: [f"{value['message']} ({value['reason_code']})"],
        stream=sys.stderr,
    )
    raise SystemExit(1)


def _require_task_confirmation(args: argparse.Namespace) -> None:
    """Privileged mutations need `--yes` when nobody is at the terminal."""
    # Binding decides which conversation may write to a task, so registering or
    # revoking one carries the same weight as correcting state.
    privileged = {"cancel", "correct", "forget", "bind", "unbind"}
    command = getattr(args, "task_command", "")
    if command == "profile" and getattr(args, "profile_command", "") == "register":
        privileged = {"profile"}
        command = "profile"
    if command not in privileged:
        return
    if getattr(args, "yes", False):
        return
    if not sys.stdin.isatty():
        # Fail closed rather than prompting into a pipe.
        print(
            f"Refusing to {command} without confirmation. Re-run with --yes.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    answer = input(f"Confirm {command}? This cannot be undone. [y/N] ")
    if answer.strip().lower() not in {"y", "yes"}:
        raise SystemExit(2)


def _emit_task(
    value: dict[str, Any],
    *,
    json_output: bool,
    human: Any,
    stream: Any = None,
) -> None:
    # In JSON mode the single document always goes to stdout, including for a
    # failure, so a script can parse stdout unconditionally. Only human-mode
    # diagnostics are routed to stderr.
    if json_output:
        print(json.dumps(value, indent=2, sort_keys=True))
        return
    target = stream or sys.stdout
    for line in human(value):
        if line:
            print(line, file=target)


def _emit_task_failure(
    args: argparse.Namespace,
    *,
    reason_code: str,
    message: str,
    guard: Any = None,
) -> None:
    """One failure shape for both modes, then exit 1."""
    payload = {
        "format": "atmem-task-failure-v1",
        "outcome": "rejected",
        "reason_code": reason_code,
        "message": message,
    }
    if guard is not None:
        payload["guard"] = guard.to_dict()
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"{message} ({reason_code})", file=sys.stderr)
        if guard is not None and guard.blocking_item_ids:
            print(
                "Blocked by: " + ", ".join(guard.blocking_item_ids), file=sys.stderr
            )
    raise SystemExit(1)


def _task_human_view(value: dict[str, Any]) -> list[str]:
    summary = value["summary"]
    lines = [
        f"{summary['goal']}",
        f"State: {value['lifecycle']} · phase {summary['phase']} · "
        f"revision {value['revision']}",
        f"Progress: {summary['completed_items']} completed, "
        f"{len(summary['remaining_items'])} remaining, "
        f"{len(summary['blocked_items'])} blocked",
    ]
    if summary["blocked_items"]:
        lines.append("Blocked: " + ", ".join(summary["blocked_items"]))
    if summary["unsatisfied_constraints"]:
        lines.append(
            "Unsatisfied constraints: "
            + ", ".join(summary["unsatisfied_constraints"])
        )
    lines.append(
        "Completion allowed: "
        + ("yes" if summary["completion_allowed"] else "no")
    )
    if summary["completion_blockers"]:
        lines.append("Blocked by: " + ", ".join(summary["completion_blockers"]))
    terminal = value["lifecycle"] in {"completed", "cancelled", "expired"}
    if terminal:
        # Terminal work has no next step. Continuing it means a new task.
        lines.append(
            f"This task is {value['lifecycle']}"
            + (
                f" ({value['terminal_reason']})"
                if value.get("terminal_reason")
                else ""
            )
            + " and cannot be changed."
        )
        lines.append("Next: atmem task start ... --continues " + value["task_id"])
    elif summary["ready_items"]:
        lines.append("Next eligible work: " + ", ".join(summary["ready_items"]))
        lines.append(f"Next: work item {summary['ready_items'][0]}")
    elif summary["completion_allowed"] and value["lifecycle"] == "open":
        lines.append("Next: atmem task complete ... --actor YOU")
    lines.append(f"Task ID: {value['task_id']}")
    return lines


def _task_human_list(value: dict[str, Any]) -> list[str]:
    lines = [f"Governed tasks: {value['count']}"]
    for row in value["tasks"]:
        lines.append(
            f"  {row['goal']}  [{row['lifecycle']}, revision {row['revision']}]"
        )
        lines.append(f"    {row['task_id']}")
    if value.get("next_cursor"):
        lines.append(f"Next: re-run with --cursor {value['next_cursor']}")
    elif not value["tasks"]:
        lines.append("Next: atmem task start ... to begin one")
    return lines


def _task_human_timeline(value: dict[str, Any]) -> list[str]:
    lines = [f"Timeline for {value['task_id']}"]
    for row in value["steps"]:
        lines.append(
            f"  {row['recorded_at_utc']}  {row['step_kind']}  {row['outcome']}"
            + (
                f"  ({', '.join(row['reason_codes'])})"
                if row["reason_codes"]
                else ""
            )
        )
    for row in value["deliveries"]:
        lines.append(
            f"  {row['prepared_at_utc']}  context {row['disposition']}"
            + (
                f"  ({', '.join(row['reason_codes'])})"
                if row["reason_codes"]
                else ""
            )
        )
    return lines


def _task_human_health(value: dict[str, Any]) -> list[str]:
    tasks = value["tasks"]
    transitions = value["transitions"]
    lines = [
        f"Tasks: {tasks['total']} total, {tasks['open_or_paused']} open or paused",
        "By lifecycle: "
        + ", ".join(f"{name} {count}" for name, count in tasks["by_lifecycle"].items()),
        "Decisions: "
        + ", ".join(
            f"{name} {count}" for name, count in transitions["by_outcome"].items()
        ),
        f"Stale-revision conflicts: {transitions['stale_revision_conflicts']}",
        f"Context prepared/exposed/withheld: {value['context']['prepared']}/"
        f"{value['context']['exposed']}/{value['context']['withheld']}",
        f"Integrity: {'valid' if value['integrity']['valid'] else 'FAILED'}",
    ]
    if value["overdue_tasks"]:
        lines.append(
            "Overdue: "
            + ", ".join(row["task_id"] for row in value["overdue_tasks"])
        )
        lines.append("Next: atmem task show PATH TASK_ID ... to inspect one")
    return lines


def _task_human_provenance(value: dict[str, Any]) -> list[str]:
    if not value["found"]:
        return ["No provenance is available for this selection."]
    lines = [f"{value['target_kind']} {value['target_id']} on {value['task_id']}:"]
    for row in value["history"]:
        lines.append(f"  revision {row['revision']}: {row['summary']}")
        for evidence in row["evidence"]:
            lines.append(
                f"    evidence: {evidence['kind']} {evidence['reference_id']}"
            )
    for row in value["deliveries"]:
        lines.append(
            f"  delivered at revision {row['revision']}: {row['disposition']}"
            f" (exposed: {'yes' if row['exposed'] else 'no'})"
        )
    return lines


def _task_human_decision(value: dict[str, Any]) -> list[str]:
    lines = [
        f"Outcome: {value['outcome']}",
        "Reasons: " + ", ".join(value["reason_codes"]),
    ]
    if value.get("resulting_revision"):
        lines.append(f"Revision: {value['resulting_revision']}")
    for guard in value.get("guards") or ():
        lines.append(f"Guard: {guard['message']}")
    if value["outcome"] == "conflict":
        lines.append("Next: re-read the task and submit a fresh request")
    return lines


def _run_proposals(args: argparse.Namespace) -> None:
    """Drive the same review service the dashboard uses, from a terminal."""
    from atmem.extract.review import ReviewService

    memory = Memory(args.path, auto_vectors=False)
    try:
        service = ReviewService(memory)
        if args.proposals_command == "queue":
            queue = service.queue(args.subject, limit=args.limit)
            _emit_proposal_queue(queue, json_output=args.json)
            return
        if args.proposals_command == "show":
            _emit_proposal(service.inspect(args.proposal_id), json_output=args.json)
            return
        if args.proposals_command == "lineage":
            lineage = memory.memory_lineage(args.subject_id, args.record_id)
            if args.json:
                _print({"format": "atmem-memory-lineage-v1", "lineage": lineage})
                return
            if not lineage:
                print("No lineage is recorded for this selection.")
                return
            for row in lineage:
                print(
                    f"{row['predecessor_record_id']} --{row['relation']}--> "
                    f"{row['successor_record_id']}  ({row['created_at']})"
                )
            return
        if args.proposals_command == "decide":
            proposal = service.inspect(args.proposal_id)
            if proposal.get("memory_class") == "procedure":
                print(
                    "Procedure decisions require authenticated scoped authority. "
                    "Use the Administrator dashboard, or configure review_authorities "
                    "and issue a ReviewAuthorization through the embedded API.",
                    file=sys.stderr,
                )
                raise SystemExit(2)
            result = service.decide(
                args.proposal_id,
                args.decision,
                actor=args.actor,
                reason=args.reason,
                edited_fact=args.fact,
                session_id=args.session,
            )
            _emit_proposal(result, json_output=args.json)
            if result["review_state"] == "stale":
                # Nothing was committed: the memory this proposal targeted
                # changed while it waited, so the operator must look again.
                raise SystemExit(1)
            return
    finally:
        memory.close()


def _emit_proposal_queue(value: dict[str, Any], *, json_output: bool) -> None:
    if json_output:
        _print(value)
        return
    rows = value.get("proposals") or []
    print(f"Proposals awaiting review: {len(rows)}")
    for row in rows:
        print(
            f"  {row['proposal_id']}  {row['action']}  {row['memory_class']}  "
            f"confidence {row['confidence']:.2f}"
        )
        print(f"    proposed fact: {row.get('fact') or '(no fact)'}")
        print("    reasons: " + ", ".join(row.get("reason_codes") or ["none"]))
    if rows:
        print("Decide with: atmem proposals decide PATH PROPOSAL_ID DECISION --actor YOU")


def _emit_proposal(value: dict[str, Any], *, json_output: bool) -> None:
    if json_output:
        _print(value)
        return
    print(f"Proposal: {value['proposal_id']}")
    print(f"State: {value['review_state']}")
    print(f"Action: {value['action']} ({value['memory_class']})")
    print(f"Confidence: {value['confidence']:.2f}")
    # The proposed text, not necessarily what was committed: an
    # edit-and-approve stores the reviewer's wording instead.
    print(f"Proposed fact: {value.get('fact') or '(no fact)'}")
    print("Reasons: " + ", ".join(value.get("reason_codes") or ["none"]))
    for item in value.get("evidence") or []:
        print(
            f"Evidence: {item['source_id']} "
            f"[{item['start_offset']}:{item['end_offset']}] {item['excerpt_sha256']}"
        )
    if value.get("affected_record_ids"):
        print("Affects: " + ", ".join(value["affected_record_ids"]))
    if value.get("record_ids"):
        print("Committed records: " + ", ".join(value["record_ids"]))
    if value.get("superseded_record_ids"):
        print("Superseded records: " + ", ".join(value["superseded_record_ids"]))
    if value.get("allowed_decisions"):
        print("Allowed decisions: " + ", ".join(value["allowed_decisions"]))
    for review in value.get("reviews") or []:
        print(
            f"Decision: {review['decision']} by {review['actor']} "
            f"at {review['decided_at']} — {review['reason'] or 'no reason given'}"
        )


def _emit_semantic_health(value: dict[str, Any], *, json_output: bool) -> None:
    if json_output:
        _print(value)
        return
    manifest = value.get("manifest") or {}
    print(f"Semantic index: {value['status']}")
    print(f"Subject: {value['subject_id']}")
    print("Reasons: " + ", ".join(value.get("reasons") or ["none recorded"]))
    if manifest:
        print(
            "Model: "
            f"{manifest.get('provider')}/{manifest.get('model')} "
            f"({manifest.get('dimensions')} dimensions)"
        )
        print(f"Epoch: {manifest.get('epoch_id')}")
        print(f"Source digest: {manifest.get('source_sha256')}")
        print(f"Record coverage: {manifest.get('record_count')} records")
    print("Next actions: " + ", ".join(value.get("actions") or ["none"]))


def _emit_semantic_setup(value: dict[str, Any], *, json_output: bool) -> None:
    if json_output:
        _print(value)
        return
    print(f"Semantic operation: {value.get('status', 'complete')}")
    if value.get("message"):
        print(value["message"])
    health = value.get("health") or {}
    if health:
        print(f"Health: {health.get('status')}")
    recommendations = value.get("recommendations") or []
    if recommendations:
        print("Compatible local models:")
        for row in recommendations:
            print(
                f"  {row['model']} · ~{row['approximate_download_mib']} MiB · "
                f"{row['caveat']}"
            )
    smoke = value.get("smoke_test") or {}
    if smoke:
        print("Paraphrase smoke test: " + ("passed" if smoke.get("passed") else "failed"))


def _emit_report(value: object, text: str, args: argparse.Namespace) -> None:
    output_path = Path(args.output).expanduser() if args.output else None
    report_format = args.report_format
    if report_format is None:
        report_format = "json" if output_path and output_path.suffix.lower() == ".json" else "text"
    rendered = (
        json.dumps(value, indent=2, sort_keys=True) + "\n"
        if report_format == "json"
        else text
    )
    if output_path is None:
        sys.stdout.write(rendered)
        return
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rendered, encoding="utf-8")


def _print_cli_welcome(parser: argparse.ArgumentParser) -> None:
    del parser
    print("AtMem — governed memory and agent oversight\n")
    print("What do you want to do?\n")
    print("  Start here: atmem setup")
    print("     Connect your coding agent from one AtMem setup key.\n")
    print("  1. Set up memory intelligence")
    print("     atmem atbot setup\n")
    print("  2. Connect OpenClaw")
    print("     atmem openclaw install\n")
    print("  3. Connect another agent framework")
    print("     atmem control shadow --host generic --memory-db ~/.atmem/memories.db\n")
    print("  4. Open the dashboard")
    print("     atmem dashboard\n")
    print("  5. Check AtBot and its configured model")
    print("     atmem atbot doctor\n")
    print("  6. Check installed packages and local dashboard links")
    print("     atmem status\n")
    print("AtMem starts safely: no memory injection is enabled until you explicitly activate it.")
    print("Run `atmem --help` for every command or `atmem atbot` for provider examples.")


def _run_atbot(args: argparse.Namespace) -> None:
    from atmem.control.atbot_service import AtBotServiceManager, provider_profiles

    manager = AtBotServiceManager()
    command = args.atbot_command
    try:
        if command == "install":
            result = manager.install(force=bool(args.force))
        elif command == "setup":
            result = _interactive_atbot_setup(manager)
        elif command == "providers":
            result = {"format": "atmem-atbot-provider-profiles-v1", "providers": provider_profiles()}
        elif command == "configure":
            result = manager.configure(
                profile=args.provider,
                model=args.model,
                endpoint=args.endpoint,
                provider_kind=args.provider_kind,
                command=json.loads(args.command_json) if args.command_json is not None else None,
                command_egress=args.command_egress,
                api_key_env=args.api_key_env,
                remote_egress_allowed=(True if args.remote_egress_allowed else None),
                force=bool(args.force),
            )
        elif command == "start":
            result = manager.start()
        elif command == "stop":
            result = manager.stop()
        elif command == "restart":
            manager.stop()
            result = manager.start()
        elif command == "status":
            result = manager.status()
        elif command == "doctor":
            result = manager.doctor()
        else:  # pragma: no cover - argparse owns the command set
            raise ValueError(f"unknown AtBot command: {command}")
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
        return
    if command in {"configure", "setup"} and result.get("configured"):
        print(f"AtBot configured: {result['config_path']}")
        provider = result["config"]["providers"][0]
        print(f"Provider: {result['profile']} · model {provider['model']}")
        for action in result.get("setup_actions") or []:
            print(action)
    elif command == "providers":
        for name, value in result["providers"].items():
            key = value.get("api_key_env") or "no API key"
            print(f"{name}: {value['label']} · {value.get('model') or 'model required'} · {key}")
    elif command == "install":
        print(f"AtBot {result['version']} installed: {result['executable']}")
    else:
        state = "ready" if result.get("available") else "safe AtMem fallback"
        print(f"AtBot intelligence: {state}")
        if result.get("installed_version"):
            print(f"Runtime: {result['installed_version']} (pinned {result['pinned_version']})")
        for action in result.get("setup_actions") or []:
            print(action)


def _run_delegated(args: argparse.Namespace) -> None:
    from atmem.delegated import (
        DelegatedConfigStore,
        DelegatedContextService,
        DelegatedRegistration,
    )

    config = DelegatedConfigStore()
    service = DelegatedContextService(config)
    command = args.delegated_command
    try:
        if command == "register":
            key_path = Path(args.public_key_file).expanduser()
            if key_path.is_symlink() or not key_path.is_file():
                raise ValueError("public key file must be a regular, non-symlink file")
            public_key = key_path.read_text(encoding="utf-8").strip()
            result = config.register(
                DelegatedRegistration(
                    provider_id=args.provider_id,
                    provider_version=args.provider_version,
                    provider_instance_id=args.instance_id,
                    key_id=args.key_id,
                    public_key_base64=public_key,
                    endpoint=args.endpoint,
                    request_key_id=args.request_key_id,
                    request_secret_file=str(Path(args.request_secret_file).expanduser().absolute()) if args.request_secret_file else None,
                    workspace_ids=tuple(args.workspace),
                    agent_ids=tuple(args.agent),
                    user_ids=tuple(args.user),
                    timeout_ms=args.timeout_ms,
                    max_context_bytes=args.max_context_bytes,
                    enabled=False,
                    native_fallback_on_failure=bool(args.native_fallback),
                ),
                replace=bool(args.replace),
            )
        elif command == "set-request-auth":
            result = config.set_request_auth(args.registration_id, args.request_key_id, args.request_secret_file)
        elif command in {"enable", "disable"}:
            result = config.set_enabled(args.registration_id, command == "enable")
        elif command == "remove":
            current = next(
                (row for row in config.registrations() if row.registration_id == args.registration_id),
                None,
            )
            if current is None:
                raise ValueError("delegated provider registration was not found")
            if current.enabled:
                raise ValueError("disable the delegated provider before removing it")
            if not args.yes:
                raise ValueError("removal requires --yes")
            result = {"removed": config.remove(args.registration_id), "registration_id": args.registration_id}
        elif command == "status":
            result = service.status()
        elif command == "doctor":
            result = service.doctor()
        elif command == "self-test":
            result = service.self_test()
        else:  # pragma: no cover
            raise ValueError(f"unknown delegated command: {command}")
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
        return
    if command == "register":
        print(f"Registered {result['registration_id']} (disabled).")
        print(f"Enable explicitly: atmem delegated enable {result['registration_id']}")
    elif command in {"enable", "disable"}:
        authority = "delegated" if result["enabled"] else "native AtMem"
        print(f"Context authority for this scope: {authority}")
    elif command == "remove":
        print(f"Removed {result['registration_id']}")
    else:
        print(json.dumps(result, indent=2, sort_keys=True, default=str))


def _run_provider(args: argparse.Namespace) -> None:
    from atmem.provider_adapters import lifecycle

    command = args.provider_command
    try:
        if command == "init":
            result = lifecycle.initialize(
                instance=args.instance, kind=args.kind, port=args.port,
                factory=args.factory, mode=args.mode, provider_id=args.provider_id,
                provider_version=args.provider_version, egress=args.egress,
            )
        elif command in {"auth-init", "auth-rotate"}:
            result = lifecycle.auth_configure(args.instance, rotate=command == "auth-rotate",
                overlap_seconds=getattr(args, "overlap_seconds", 30))
        elif command == "auth-revoke":
            result = lifecycle.auth_revoke(args.instance, args.request_key_id)
        elif command == "serve":
            from atmem.provider_adapters.server import serve

            _, config = lifecycle.load_config(args.instance)
            serve(lifecycle.build_runtime(args.instance), config["host"], config["port"])
            return
        elif command == "start":
            result = lifecycle.start(args.instance)
        elif command == "stop":
            result = lifecycle.stop(args.instance)
        elif command == "doctor":
            result = lifecycle.doctor(args.instance)
        elif command == "status":
            if args.instance:
                result = lifecycle.status(args.instance)
            else:
                root = lifecycle.provider_root()
                result = {
                    "format": "atmem-provider-status-list-v1",
                    "providers": [
                        lifecycle.status(path.name)
                        for path in sorted(root.iterdir())
                        if path.is_dir() and not path.is_symlink()
                    ] if root.is_dir() else [],
                }
        elif command == "remove":
            if not args.yes:
                raise ValueError("provider removal requires --yes")
            result = lifecycle.remove(args.instance)
        else:  # pragma: no cover
            raise ValueError(f"unknown provider command: {command}")
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    if getattr(args, "json", False):
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
        return
    if command == "init":
        print(f"Created provider {result['instance']} (authority remains native AtMem).")
        print("Start it:")
        print(f"  atmem provider start {result['instance']}")
        print("Register exact trust scopes (still disabled):")
        print(f"  {result['registration_command']}")
        print(f"Then review and enable: atmem delegated enable {result['provider_id']}:{result['instance']}")
    else:
        print(json.dumps(result, indent=2, sort_keys=True, default=str))


def _interactive_atbot_setup(manager: Any) -> dict[str, Any]:
    from atmem.control.atbot_service import PROVIDER_PROFILES

    print("\nAtBot intelligence setup")
    print("Memory stays under AtMem authority. API keys are never stored by AtMem.")
    print("1. Local Ollama (recommended, private)")
    print("2. Custom local AI server (LM Studio, vLLM, llama.cpp, LocalAI)")
    print("3. Hosted API")
    print("4. Skip for now (safe deterministic fallback)")
    try:
        choice = input("Choose [1]: ").strip() or "1"
    except EOFError:
        choice = "4"
    if choice == "4":
        return manager.skip_setup()
    if choice == "1":
        default = PROVIDER_PROFILES["local-ollama"]["model"]
        model = input(f"Local model [{default}]: ").strip() or str(default)
        return manager.configure(profile="local-ollama", model=model, force=True)
    if choice == "2":
        default = PROVIDER_PROFILES["local-openai"]
        endpoint = input(f"OpenAI-compatible base URL [{default['endpoint']}]: ").strip() or str(default["endpoint"])
        model = input(f"Model name [{default['model']}]: ").strip() or str(default["model"])
        return manager.configure(
            profile="local-openai", endpoint=endpoint, model=model, force=True
        )
    if choice != "3":
        raise ValueError("choose 1, 2, 3, or 4")
    remote_names = [
        "openrouter",
        "openai",
        "deepseek",
        "xai",
        "anthropic",
        "huggingface",
        "custom-api",
    ]
    for index, name in enumerate(remote_names, 1):
        print(f"{index}. {PROVIDER_PROFILES[name]['label']}")
    selected = input("Hosted provider [1]: ").strip() or "1"
    try:
        profile = remote_names[int(selected) - 1]
    except (ValueError, IndexError) as exc:
        raise ValueError("choose a listed hosted provider") from exc
    defaults = PROVIDER_PROFILES[profile]
    endpoint = str(defaults["endpoint"])
    if not endpoint:
        endpoint = input("HTTPS OpenAI-compatible base URL: ").strip()
    default_model = str(defaults["model"])
    model_prompt = f"Model name [{default_model}]: " if default_model else "Model name: "
    model = input(model_prompt).strip() or default_model
    default_env = str(defaults["api_key_env"])
    key_env = input(f"API-key environment variable [{default_env}]: ").strip() or default_env
    return manager.configure(
        profile=profile,
        endpoint=endpoint,
        model=model,
        api_key_env=key_env,
        force=True,
    )


def _identity_manager(state_path: str | None):
    from atmem.control import ControlPlaneManager
    from atmem.control.manager import DEFAULT_CONTROL_ROOT, DEFAULT_STATE_PATH

    selected_home = HomeService()
    if not selected_home.layout.root.exists() or not any(selected_home.layout.root.iterdir()):
        selected_home.initialize()
    selected = Path(state_path or DEFAULT_STATE_PATH).expanduser().resolve(strict=False)
    manager = ControlPlaneManager(selected)
    if not selected.exists():
        manager = ControlPlaneManager.start(
            host="generic",
            state_path=selected,
            control_root=DEFAULT_CONTROL_ROOT,
            memory_db=DEFAULT_MCP_DB,
        )
    else:
        manager.state()
    return manager


def _print_bootstrap(value: dict[str, Any]) -> None:
    if not value.get("created"):
        print("AtMem is already initialized. Existing credentials were not changed or disclosed.")
        return
    print("AtMem local setup\n")
    print(f"  AtMem              {_installed_version()}")
    print(f"  AtBot              {_companion_version('atmem-atbot')}")
    print(f"  AtFlows            {_companion_version('atflows')}")
    print(f"  Username           {value['username']}")
    print("\n  Temporary password (copy now):")
    print(f"    {value['password']}")
    print("\nSign in and change this password; it will not be shown again.")


def _available_loopback_port(preferred: int) -> int:
    """Require the selected local port; never silently drift to another port."""
    if not 1 <= preferred <= 65535:
        raise ValueError("dashboard port must be between 1 and 65535")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", preferred))
            return preferred
        except OSError as exc:
            raise ValueError(
                f"AtMem dashboard port {preferred} is occupied. Review the owning "
                "process and confirm before stopping it; AtMem will not choose a "
                "random replacement port."
            ) from exc


def _run_household(args: argparse.Namespace) -> None:
    from atmem.service.household import HouseholdApplication

    others: list[dict[str, Any]] = []
    if args.household_command == "status":
        from atmem.show import memory_files

        result, *others = [HouseholdApplication.status(path) for path in ([args.path] if args.path else memory_files())]
        if others:
            result = {**result, "other_memory_files": others}
    elif args.household_command == "init":
        result = HouseholdApplication.initialize(
            args.path, encrypted=bool(args.encrypted), backend=args.backend
        )
    elif args.household_command == "migrate":
        result = HouseholdApplication.migrate(args.path, backend=args.backend)
    else:
        raise ValueError(f"unknown household command: {args.household_command}")
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return
    for value in [result, *others]:
        _print_household(value)


def _print_household(result: dict[str, Any]) -> None:
    status = result.get("status") or result
    print("AtMem household")
    print(f"  Database    {status['database_path']}")
    print(f"  State       {status['state']}")
    print(f"  SQLCipher   {'available' if status['sqlcipher']['available'] else 'missing'}")
    print(f"  Key         {'available' if status['key']['available'] else 'missing'}")
    print(f"  Encrypted   {'yes' if status['encrypted_header'] else 'not verified'}")
    key = status["key"]
    if key.get("source") == "environment":
        print("  Key source  ATMEM_DB_KEY environment variable")
    elif key.get("source") == "keyring":
        print(f"  Key source  system keyring (service atmem, {key.get('key_id')})")
    elif key.get("key_path"):
        print(f"  Key file    {key['key_path']} (back it up: without it the memory cannot be read)")


def _init_history(args: argparse.Namespace) -> dict[str, Any]:
    """Session history consent: asked per detected host, or taken from --history yes|no."""
    from atmem.history.connect import setup_history

    interactive = not args.json and sys.stdin.isatty() and getattr(args, "history", None) is None
    if interactive:
        print("\nSession history")
    try:
        return setup_history(getattr(args, "history", None), interactive=interactive,
                             connect=not getattr(args, "no_history_connect", False))
    except (OSError, ValueError, RuntimeError) as error:
        return {"error": str(error)}


def _print_init_history(history: dict[str, Any]) -> None:
    from atmem.history.adapters import DISPLAY_NAMES

    if history.get("error"):
        print(f"\nSession history: {history['error']}")
        return
    if history.get("note"):
        print(f"\nSession history: {history['note']}")
        return
    print("\nSession history")
    for host in history.get("enabled", []):
        connected = history.get("connected", {}).get(host, {})
        tail = (" connected; it can search its past sessions now" if connected.get("applied")
                else " (connect later with `atmem history connect " + host + " --apply`)" if host in {"claude", "codex"} else "")
        print(f"  {DISPLAY_NAMES.get(host, host):18} on{tail}")
    for host in history.get("declined", []):
        print(f"  {DISPLAY_NAMES.get(host, host):18} off")


def _init_semantic(args: argparse.Namespace) -> dict[str, Any]:
    """Make semantic search ready: fetch the built-in model, embed what exists.

    Skipped with --no-semantic-model (the model is then fetched on first use).
    A failure (offline, disk) never fails init; status names the fix.
    """
    from atmem.semantic import builtin, defaults

    result: dict[str, Any] = {"downloaded": False, "embedded": []}
    try:
        choice = defaults.choose_default()
        if (
            not choice.learned
            and choice.reason == "model-missing"
            and not getattr(args, "no_semantic_model", False)
        ):
            show = not args.json and sys.stderr.isatty()
            if not args.json:
                print(
                    f"\nSemantic search: fetching the built-in {builtin.DISPLAY_NAME} model "
                    f"({builtin.DOWNLOAD_BYTES / 2**20:.0f} MiB, once)",
                    flush=True,
                )
            try:
                builtin.download_model(
                    progress=builtin.terminal_progress() if show else None
                )
                result["downloaded"] = True
            except (builtin.ModelUnavailableError, OSError) as exc:
                result["download_error"] = str(exc)
            choice = defaults.choose_default()
        if choice.learned:
            result["embedded"] = _embed_waiting_subjects(choice, quiet=args.json)
    except Exception as exc:  # never fail onboarding on a derived plane
        result["error"] = str(exc)
    result["summary"] = defaults.semantic_summary(probe_ollama=True)
    return result


def _embed_waiting_subjects(choice: Any, *, quiet: bool) -> list[dict[str, Any]]:
    """Give subjects that only have automatic hashing vectors (or none) learned ones."""
    from atmem.show import memory_files

    return [row for database in memory_files() if database.exists()
            for row in _embed_waiting_in(database, choice, quiet=quiet)]


def _embed_waiting_in(database: Path, choice: Any, *, quiet: bool) -> list[dict[str, Any]]:
    from atmem.semantic import SemanticIndex, default_index_path, defaults

    memory = Memory(database, auto_vectors=False)
    index = SemanticIndex(default_index_path(database), policy=memory.policy)
    done: list[dict[str, Any]] = []
    embedder = None
    try:
        for subject in memory.store.subject_ids():
            if not memory.store.list_records(subject, statuses=("active",)):
                continue
            if not defaults.needs_default_rebuild(index.active_epoch(subject)):
                continue
            embedder = embedder or defaults.create_default_embedder(choice)
            from atmem.semantic.index import INDEXABLE_STATUSES

            total = len(memory.store.list_records(subject, statuses=INDEXABLE_STATUSES))
            if not quiet:
                print(f"  Embedding memories for {subject} ...", file=sys.stderr, flush=True)

            def progress(stage: str, value: dict[str, Any], subject: str = subject, total: int = total) -> None:
                if not quiet and stage == "batch_checkpointed" and sys.stderr.isatty():
                    print(
                        f"\r  Embedding memories for {subject}  {value.get('completed_records', 0)}/{total}",
                        end="", file=sys.stderr, flush=True,
                    )

            report = index.build(memory, subject, embedder, fault_hook=progress)
            if not quiet and sys.stderr.isatty():
                print(file=sys.stderr)
            done.append({"subject_id": subject, "entry_count": report["entry_count"]})
    finally:
        index.close()
        memory.close()
    return done


def _print_init_semantic(semantic: dict[str, Any]) -> None:
    summary = semantic.get("summary") or {}
    print()
    _print_semantic_summary(summary, heading="Semantic search")
    if semantic.get("download_error"):
        print(f"  ACTION             Download failed: {semantic['download_error']}")
    embedded = semantic.get("embedded") or []
    if embedded:
        count = sum(int(row["entry_count"]) for row in embedded)
        print(f"  {'Embedded':<18}{count} existing memories in {len(embedded)} subject(s)")


def _ask(question: str) -> str | None:
    """One answer from the terminal; None when input ends (Ctrl-D) or is interrupted."""
    try:
        return input(question).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return None


def _encryption_line(summary: dict[str, Any]) -> str:
    """One status line: where the key is, or the one command that encrypts."""
    if summary.get("encrypted"):
        if summary.get("key_source") == "environment":
            where = "key from ATMEM_DB_KEY"
        elif summary.get("backend") == "keyring":
            where = "key in the system keyring"
        else:
            where = f"key in {summary.get('key_path')}"
        missing = "" if summary.get("key_available") else "; KEY MISSING, the memory cannot be read"
        return f"on (SQLCipher, {where}{missing})"
    if not summary.get("exists"):
        if summary.get("sqlcipher_available"):
            return "on for the new store (created encrypted on first use)"
        return "off (the sqlcipher3 package is not installed)"
    return f"off — run `atmem household migrate {summary['database_path']}`"


def _init_encryption(args: argparse.Namespace) -> dict[str, Any]:
    """Encrypt the default memory store at rest, or say how to.

    A new store is created encrypted unless ``--encrypt no``. An existing
    plaintext store is converted only with consent: the interactive question,
    or ``--encrypt yes``. Non-interactive runs leave it and print the command.
    """
    from atmem.core.keys import ensure_new_household_encrypted, sqlcipher_runtime_status
    from atmem.core.storage import HouseholdPolicy, SQLITE_HEADER
    from atmem.service.household import HouseholdApplication, encryption_summary

    database = default_database_path().expanduser().resolve(strict=False)
    choice = getattr(args, "encrypt", None)
    interactive = not args.json and sys.stdin.isatty()
    result: dict[str, Any] = {"database_path": str(database), "action": "none"}

    def say(line: str) -> None:
        if not args.json:
            print(line)

    def backend() -> str:
        selected = getattr(args, "key_backend", None)
        if selected:
            return selected
        try:
            import keyring  # noqa: F401
        except ImportError:
            return "file"
        if not interactive:
            return "file"
        answer = _ask("Keep the encryption key in a file in AtMem Home (f) or in the system keyring (k)? [F/k] ")
        return "keyring" if answer in {"k", "keyring"} else "file"

    def key_notice(summary: dict[str, Any]) -> None:
        if summary.get("backend") == "keyring":
            where = "in the system keyring (service atmem)"
        else:
            where = f"at {summary.get('key_path')}"
        say(f"Your memory is encrypted. Back up the key {where}: without it the memory cannot "
            "be read. Check with `atmem household status`.")

    try:
        policy = HouseholdPolicy.load(database)
        header = b""
        if database.is_file() and database.stat().st_size:
            with database.open("rb") as handle:
                header = handle.read(len(SQLITE_HEADER))
        plaintext = header == SQLITE_HEADER
        resumable = policy.state in {"encrypting", "encrypted-finalizing"} or (
            policy.state == "migration-prepared" and plaintext
        )
        if policy.state == "encrypted" and not plaintext:
            result["action"] = "already_encrypted"
        elif not sqlcipher_runtime_status()["available"]:
            result["action"] = "unavailable"
            say("\nEncryption: off (the sqlcipher3 package is not installed; reinstall AtMem to get it).")
        elif not plaintext and not resumable:
            if choice == "no":
                if not header:
                    Memory(database, encrypted=False, auto_vectors=False).close()
                result["action"] = "declined"
                say(f"\nEncryption: off by your choice. To encrypt later: atmem household migrate {database}")
            else:
                created = policy.backend is None
                if not ensure_new_household_encrypted(database, backend=backend()):
                    raise RuntimeError("the memory store could not be created encrypted")
                result["action"] = "created" if created else "resumed"
                summary = encryption_summary(database)
                say("\nEncryption: on")
                if created:
                    key_notice(summary)
        else:
            consent = resumable or choice == "yes"
            if not consent and choice is None and interactive:
                answer = _ask("\nEncrypt your memory store now? It keeps working the same way. [Y/n] ")
                consent = answer in {"", "y", "yes"}
            if not consent:
                result["action"] = "declined" if choice == "no" or interactive else "left_plaintext"
                say(f"\nEncryption: off. To encrypt your memory store: atmem household migrate {database}")
            else:
                from atmem.dashboard_daemon import manage_dashboard_daemon

                # The dashboard keeps the store open; it is started again below.
                if manage_dashboard_daemon("status").get("running"):
                    manage_dashboard_daemon("stop")
                created = policy.backend is None
                migrated = HouseholdApplication.migrate(
                    database, backend=policy.backend or backend()
                )
                result["action"] = "migrated"
                result["history_index_encrypted"] = migrated.get("history_index_encrypted", False)
                say("\nEncryption: on (your existing memories were encrypted and verified)")
                if created:
                    key_notice(encryption_summary(database))
    except (OSError, ValueError, RuntimeError) as error:
        result["action"] = "failed"
        result["error"] = str(error)
        hint = ("Close the apps using AtMem (agents running `atmem mcp`), then run "
                f"`atmem household migrate {database}`." if "another process" in str(error) else
                f"Run `atmem household status {database}` for details.")
        say(f"\nEncryption: not changed ({error}). {hint}")
    result["summary"] = encryption_summary(database)
    return result


def _run_identity_init(args: argparse.Namespace) -> None:
    from atmem.control.atbot_service import AtBotServiceManager
    from atmem.dashboard_daemon import _open_default_browser, manage_dashboard_daemon

    manager = _identity_manager(args.state)
    bootstrap = manager.identity_service().bootstrap()
    if not args.json:
        _print_bootstrap(bootstrap)
    encryption = _init_encryption(args)
    service_errors: list[str] = []
    daemon = manage_dashboard_daemon("status")
    try:
        if daemon.get("running") and daemon.get("restart_required"):
            daemon = manage_dashboard_daemon("restart")
        elif not daemon.get("running"):
            selected_port = _available_loopback_port(
                int(args.port if args.port is not None else daemon.get("port") or 8768)
            )
            daemon = manage_dashboard_daemon("start", port=selected_port, control_state_path=args.state)
    except (OSError, ValueError) as exc:
        service_errors.append(f"AtMem dashboard: {exc}")
        daemon = {"running": False}
    flows: dict[str, Any] = {"running": False, "requested": bool(getattr(args, "with_atflows", False))}
    if flows["requested"] and daemon.get("running"):
        try:
            from atmem.atflows_service import ensure_started as start_flows
            flows = start_flows(str(daemon["url"]))
        except (OSError, RuntimeError, ValueError) as exc:
            service_errors.append(f"AtFlows: {exc}")
    elif flows["requested"]:
        service_errors.append("AtFlows was not started because AtMem sign-in is unavailable.")
    try:
        bot = AtBotServiceManager().ensure_running()
    except (OSError, RuntimeError, ValueError) as exc:
        bot = {"running": False, "fallback_selected": True}
        service_errors.append(f"AtBot: {exc}; memory continues with safe fallback.")
    report = {"format": "atmem-init-services-v1", "bootstrap": bootstrap,
              "dashboard": daemon, "atflows": flows,
              "atbot": {"running": bool(bot.get("running")), "available": bool(bot.get("available")), "fallback_selected": bool(bot.get("fallback_selected"))},
              "errors": service_errors, "encryption": encryption}
    if getattr(args, "flavour", "standard") == "code":
        report["code"] = {
            "enabled": False,
            "next_action": "atmem code setup --project . --host codex",
            "note": "Preview the target host, then configure and enable it explicitly; no hook was installed by init.",
        }
    report["history"] = _init_history(args)
    report["semantic"] = _init_semantic(args)
    if args.json:
        _print(report)
        return
    _print_init_history(report["history"])
    _print_init_semantic(report["semantic"])
    print("\nLocal dashboards")
    print(f"  AtMem              {daemon.get('url') if daemon.get('running') else 'not running'}")
    if flows.get("requested"):
        print(f"  AtFlows            {flows.get('dashboard_url') if flows.get('running') else 'not running'}")
        print(f"  AtFlows proxy      {flows.get('proxy_url') if flows.get('running') else 'not running'}")
    if bot.get("installed") or bot.get("running"):
        print(f"  AtBot              {'safe fallback (model assistance off)' if bot.get('fallback_selected') else 'ready' if bot.get('available') else 'safe fallback (model-assisted features not configured)'}")
    for error in service_errors:
        print(f"  ACTION             {error}")
    if flows.get("warning"):
        print(f"  ACTION             {flows['warning']}")
    if daemon.get("running") and not args.no_open:
        url = str(daemon["url"])
        if bootstrap.get("created"):
            url = _bootstrap_dashboard_url(url, bootstrap)
        if not _open_default_browser(url):
            print("  ACTION             Browser did not open; use the AtMem URL above.")
    print("Run `atmem status` any time to check installed and running versions, URLs and next steps.")
    if report.get("code"):
        print("Code memory is off. Run `atmem code setup --project . --host codex` to preview one host.")


def _bootstrap_dashboard_url(base: str, bootstrap: dict[str, Any]) -> str:
    """Carry a newly generated credential to local UI without an HTTP request."""
    fragment = urlencode(
        {
            "bootstrap": "1",
            "username": str(bootstrap["username"]),
            "password": str(bootstrap["password"]),
        }
    )
    return base.rstrip("/") + "/#" + fragment


def _admin_session(identity) -> str:
    username = input("Administrator username [administrator]: ").strip() or "administrator"
    password = getpass.getpass("Administrator password: ")
    session = identity.login(username, password, source="local-cli")
    if session["account"].get("password_change_required"):
        raise PermissionError("change the temporary password before administering users")
    if session["account"].get("role") != "administrator":
        raise PermissionError("Administrator access required")
    return str(session["session_token"])


def _run_users(args: argparse.Namespace) -> None:
    identity = _identity_manager(args.state).identity_service()
    command = args.users_command
    if command == "recover-administrator":
        confirmation = input(
            "Reset the local Administrator password and sign out existing sessions? [y/N] "
        ).strip().lower()
        if confirmation not in {"y", "yes"}:
            print("Administrator recovery cancelled.")
            return
        recovered = identity.recover_administrator("RECOVER LOCAL ADMINISTRATOR")
        _print(recovered)
        if not args.no_open:
            from atmem.dashboard_daemon import _open_default_browser, manage_dashboard_daemon

            daemon = manage_dashboard_daemon("status")
            if not daemon.get("running"):
                daemon = manage_dashboard_daemon(
                    "start", port=args.port, control_state_path=args.state
                )
            bootstrap = {
                "username": recovered["username"],
                "password": recovered["temporary_password"],
            }
            if _open_default_browser(_bootstrap_dashboard_url(str(daemon["url"]), bootstrap)):
                print("Opened the dashboard with the new temporary password pre-filled.")
            else:
                print("Open the dashboard and enter the new temporary password shown above.")
        return
    if command == "change-password":
        username = input("Username: ").strip()
        current = getpass.getpass("Current password: ")
        new = getpass.getpass("New password: ")
        repeated = getpass.getpass("Repeat new password: ")
        if new != repeated:
            raise ValueError("new passwords do not match")
        session = identity.login(username, current, source="local-cli")
        changed = identity.change_password(session["session_token"], current, new)
        _print({"changed": True, "account": changed["account"]})
        return
    token = _admin_session(identity)
    if command == "list":
        _print({"users": identity.list_users(token)})
    elif command == "create":
        _print(identity.create_user(token, args.username, args.role, display_name=args.display_name))
    elif command == "enable":
        _print(identity.update_user(token, args.username, enabled=True))
    elif command == "disable":
        _print(identity.update_user(token, args.username, enabled=False))
    elif command == "set-role":
        _print(identity.update_user(token, args.username, role=args.role))
    elif command == "reset-password":
        _print(identity.reset_password(token, args.username))
    else:
        raise ValueError(f"unknown users command: {command}")


def _run_dashboard(args: argparse.Namespace) -> None:
    if args.dashboard_command == "daemon":
        from atmem.dashboard_daemon import manage_dashboard_daemon

        result = manage_dashboard_daemon(
            args.dashboard_daemon_command,
            port=args.port,
            control_state_path=args.state,
        )
        if args.json:
            _print(result)
            return
        print("AtMem dashboard daemon")
        print(
            f"\n  Status       "
            f"{'running' if result.get('running') else 'stopped'}"
        )
        if result.get("pid"):
            print(f"  Process      {result['pid']}")
        if result.get("port"):
            print(f"  Port         {result['port']}")
        if result.get("url"):
            print(f"  Dashboard    {result['url']}")
        if result.get("log_path"):
            print(f"  Log          {result['log_path']}")
        if result.get("restart_required"):
            print(
                "  Action       This dashboard uses an older AtMem runtime or "
                "Python environment. Run `atmem dashboard daemon restart`."
            )
        if result.get("opened"):
            print("\nOpened the dashboard in the default browser.")
        if result.get("removed"):
            print("\nThe background service record was removed. Memory and migration data were preserved.")
        return
    if args.state is None and not _console_ready():
        from atmem.local_dashboard import serve

        serve(args.port, open_browser=not args.no_open)
        return
    _serve_dashboard(
        state_path=args.state,
        port=args.port,
        open_browser=not args.no_open,
    )


def _console_ready() -> bool:
    """The full console needs `atmem init`; without it the dashboard shows the agents' memory straight away."""
    from atmem.control.manager import DEFAULT_STATE_PATH

    return Path(DEFAULT_STATE_PATH).exists()


def _serve_dashboard(
    *,
    state_path: str | None,
    port: int,
    open_browser: bool,
) -> None:
    import webbrowser

    from atmem.control import ControlPlaneManager
    from atmem.control.manager import DEFAULT_STATE_PATH
    from atmem.control.web import ControlDashboardServer, dashboard_html

    manager = ControlPlaneManager(state_path or DEFAULT_STATE_PATH)
    # Fail before opening a port if no valid migration exists.
    manager.state()
    identity = manager.identity_service()
    bootstrap: dict[str, Any] | None = None
    if not identity.initialized:
        if not sys.stdin.isatty():
            raise ValueError("local identity is not initialized; run `atmem init` before starting the dashboard daemon")
        bootstrap = identity.bootstrap()
        _print_bootstrap(bootstrap, port=port)
    from atmem.control.atbot_service import AtBotServiceManager

    atbot_manager = AtBotServiceManager()
    companion_status = atbot_manager.status()
    if (
        companion_status.get("setup_pending")
        and sys.stdin.isatty()
        and os.environ.get("ATMEM_NONINTERACTIVE") != "1"
    ):
        _interactive_atbot_setup(atbot_manager)
    companion = atbot_manager.ensure_running()
    server = ControlDashboardServer(
        ("127.0.0.1", port),
        manager,
        html=dashboard_html(),
    )
    base = f"http://127.0.0.1:{server.server_port}/"
    print(f"AtMem dashboard: {base}", flush=True)
    print(
        "AtBot intelligence: "
        + ("ready" if companion.get("available") else "safe AtMem fallback"),
        flush=True,
    )
    print("Sign in with an AtMem local account. The dashboard is loopback-only. Press Ctrl-C to stop.", flush=True)
    if open_browser:
        webbrowser.open(
            _bootstrap_dashboard_url(base, bootstrap) if bootstrap else base
        )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def _run_control(args: argparse.Namespace) -> None:
    from atmem.control import ControlPlaneManager, ControlMode
    from atmem.control.manager import DEFAULT_STATE_PATH, DEFAULT_CONTROL_ROOT
    from atmem.control.server import ControlMCPServer

    state_path = args.state or str(DEFAULT_STATE_PATH)
    if args.control_command == "shadow":
        host = args.host
        manager = ControlPlaneManager.start(
            host=host,
            state_path=state_path,
            control_root=args.control_root or str(DEFAULT_CONTROL_ROOT),
            memory_db=(args.memory_db or DEFAULT_MCP_DB) if host == "generic" else None,
        )
        integration: dict[str, object]
        if host == "generic":
            integration = {
                "configured": False,
                "adapter_ready": True,
                "message": (
                    "Generic shadow mode is ready. Connect the runtime to `atmem control mcp` "
                    "and emit capture and flight events. No model context changes in shadow mode."
                ),
            }
        elif args.no_configure:
            integration = {
                "configured": False,
                "warning": "host hook was not configured; no live turns will be observed",
            }
        else:
            from atmem.control.hosts import configure_host
            from atmem.control.openclaw_native import sync_mirror

            try:
                sync_mirror(manager.state())
                integration = configure_host(manager.state(), state_path)
            except Exception:
                manager.transition(ControlMode.OFF, actor="setup-failure")
                raise
        status = manager.status()
        status["integration"] = integration
        status["next"] = (
            "Connect the runtime to `atmem control mcp`; capture and flight "
            "events will remain non-influential until activation."
            if host == "generic"
            else "Keep using your agent normally. Native memory is mirrored and "
            "searchable, but model context is unchanged."
            if integration.get("configured")
            else "Configure the host hook before expecting live migration evidence."
        )
        _print_control("shadow", status, json_output=args.json)
        return

    manager = ControlPlaneManager(state_path)
    if args.control_command == "status":
        _print_control("status", manager.status(), json_output=args.json)
    elif args.control_command == "agents":
        _print_operator_result("agents", manager.agent_topology(), json_output=args.json)
    elif args.control_command == "configure-agents":
        raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
        agents = json.loads(raw)
        if not isinstance(agents, list):
            raise ValueError("agent topology JSON must be an array")
        _print_operator_result(
            "agents", manager.configure_agent_topology(agents), json_output=args.json
        )
    elif args.control_command == "memory-status":
        _print_operator_result(
            "memory-status", manager.memory_status(), json_output=args.json
        )
    elif args.control_command == "memory-sync":
        _print_operator_result(
            "memory-status", manager.sync_memory(), json_output=args.json
        )
    elif args.control_command == "memory-reviews":
        _print_operator_result(
            "memory-reviews", manager.memory_reviews(), json_output=args.json
        )
    elif args.control_command == "memory-search":
        _print_operator_result(
            "memory-search",
            manager.memory_search(
                args.query,
                limit=args.limit,
                agent_id=args.agent,
                subject_id=args.subject,
            ),
            json_output=args.json,
        )
    elif args.control_command == "memory-record":
        _print_operator_result(
            "memory-record", manager.memory_record(args.record_id), json_output=args.json
        )
    elif args.control_command == "memory-audit":
        filters = {
            "query": args.query,
            "event_type": args.event_type,
            "actor": args.actor,
            "session_id": args.session,
            "record_id": args.record,
            "since": args.since,
            "until": args.until,
            "direction": "desc",
        }
        if args.output:
            content, content_type = manager.export_memory_audit(
                output_format=args.format, filters=filters
            )
            output = Path(args.output).expanduser().resolve(strict=False)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(content, encoding="utf-8")
            result = {
                "exported": True,
                "format": args.format,
                "content_type": content_type,
                "output": str(output),
            }
            if args.json:
                _print(result)
            else:
                print(f"AtMem memory audit exported to {output}")
        else:
            _print_operator_result(
                "memory-audit",
                manager.memory_audit(**filters, limit=args.limit),
                json_output=args.json,
            )
    elif args.control_command == "memory-review":
        _print_operator_result(
            "memory-review",
            manager.review_memory(args.record_id, args.decision),
            json_output=args.json,
        )
    elif args.control_command == "verify":
        from atmem.control.verify import verification_exit_code

        report = manager.verify(probe=args.probe)
        _print_control("verify", report, json_output=args.json)
        code = verification_exit_code(report)
        if code:
            raise SystemExit(code)
    elif args.control_command == "activate":
        _confirm_control_host(manager, non_interactive=args.yes)
        def activation_progress(step: int, total: int, label: str) -> None:
            if not args.json:
                print(f"[{step}/{total}] {label}", file=sys.stderr, flush=True)

        result = manager.activate(progress=activation_progress)
        _print_control(
            "activate",
            result,
            json_output=args.json,
        )
    elif args.control_command == "restore":
        state = manager.state()
        if state.host != "openclaw":
            if args.drill:
                raise ValueError("restore drill applies only to adapters with native host state")
            _confirm_control_host(manager, non_interactive=args.yes)
            _print_control(
                "restore", manager.deactivate(actor="cli-operator"), json_output=args.json
            )
            return
        from atmem.control.openclaw_native import restore_takeover
        if args.drill:
            from atmem.control.openclaw_native import restore_drill

            result = restore_drill(state)
            _print_control("restore-drill", result, json_output=args.json)
            if not result.get("valid"):
                raise SystemExit(1)
            return
        _confirm_control_host(manager, non_interactive=args.yes)
        def restore_progress(step: int, total: int, label: str) -> None:
            if args.json:
                return
            width = 20
            filled = min(width, max(0, round(width * step / max(1, total))))
            bar = "#" * filled + "-" * (width - filled)
            print(
                f"[{bar}] {step}/{total}  {label}",
                file=sys.stderr,
                flush=True,
            )

        takeover_restore = restore_takeover(
            state,
            progress=restore_progress,
        )
        if state.mode is not ControlMode.OFF:
            state = manager.transition(ControlMode.OFF, actor="restore")
        plugin_row = next(
            (
                row
                for row in takeover_restore.get("config", [])
                if isinstance(row, dict)
                and row.get("key") == "plugins.entries.memory-atmem"
            ),
            {},
        )
        plugin_value = plugin_row.get("observed_value")
        plugin_value = plugin_value if isinstance(plugin_value, dict) else {}
        restored = {
            "host": state.host,
            "restored": bool(takeover_restore.get("valid")),
            "verified": bool(takeover_restore.get("valid")),
            "plugin_present": bool(plugin_row.get("observed_present")),
            "plugin_enabled": bool(plugin_value.get("enabled")),
            "control_plane_enabled": bool(
                ((plugin_value.get("config") or {}).get("controlPlane") or {}).get(
                    "enabled"
                )
            ),
        }
        restored["takeover"] = takeover_restore
        restored["gateway"] = takeover_restore.get("gateway")
        result = state.public_status()
        result["host_restore"] = restored
        result["restore_boundary"] = (
            "The saved host plugin configuration was restored and future "
            "AtMem injection is off. Control evidence is preserved. Past "
            "agent outputs and provider logs are not undone."
        )
        _print_control("restore", result, json_output=args.json)
    elif args.control_command == "mcp":
        ControlMCPServer(manager).serve()
    elif args.control_command == "operator-mcp":
        ControlMCPServer(manager, operator=True).serve()
    elif args.control_command == "dashboard":
        _serve_dashboard(
            state_path=state_path,
            port=args.port,
            open_browser=not args.no_open,
        )
    else:  # pragma: no cover - argparse prevents this
        raise ValueError(f"unknown control command: {args.control_command}")


def _run_blackbox(args: argparse.Namespace) -> None:
    from atmem.control.blackbox import format_flight_report
    from atmem.control.manager import ControlPlaneManager, DEFAULT_STATE_PATH

    manager = ControlPlaneManager(args.state or str(DEFAULT_STATE_PATH))
    command = args.blackbox_command
    if command in {"status", "runs"}:
        result = manager.blackbox_runs(limit=args.limit)
        if args.json:
            _print(result)
            return
        chain = result.get("chain") or {}
        print("AtMem Agent Black Box")
        print(f"\n  Host             {result.get('host')}")
        print(f"  Recorded runs    {result.get('total_runs', 0)}")
        print(f"  Recorded events  {result.get('total_events', 0)}")
        print(f"  Evidence chain   {'VALID' if chain.get('valid') else 'INVALID'}")
        print("  Stored content   digests and bounded metadata only")
        rows = result.get("runs") or []
        if rows:
            print("\nRecent flights")
            for row in rows:
                state = (
                    "cancelled"
                    if row.get("cancelled")
                    else "failed"
                    if row.get("success") is False
                    else "complete"
                    if row.get("terminal")
                    else "incomplete"
                )
                print(
                    f"  {row.get('run_id')}  {row.get('events')} events  "
                    f"{row.get('tool_completions')}/{row.get('tool_requests')} tools  "
                    f"{state}  context={row.get('context_disposition') or 'missing'}"
                )
        else:
            print("\nNo flights recorded yet. Connect a runtime adapter and emit host observations.")
        return

    if command == "record":
        raw = (
            sys.stdin.read()
            if args.envelope == "-"
            else Path(args.envelope).read_text(encoding="utf-8")
        )
        envelope = json.loads(raw)
        if not isinstance(envelope, dict):
            raise ValueError("event envelope must be a JSON object")
        value = manager.record_blackbox_event(
            event_type=args.event_type,
            run_id=args.run_id,
            session_id=envelope.get("session_id"),
            tool_call_id=envelope.get("tool_call_id"),
            turn_id=envelope.get("turn_id"),
            retrieval_id=envelope.get("retrieval_id"),
            context_event_id=envelope.get("context_event_id"),
            context_receipt_id=envelope.get("context_receipt_id"),
            outcome_id=envelope.get("outcome_id"),
            agent_id=envelope.get("agent_id"),
            workspace_id=envelope.get("workspace_id"),
            subject_id=envelope.get("subject_id"),
            event_id=envelope.get("event_id"),
            producer_instance_id=envelope.get("producer_instance_id"),
            producer_epoch=envelope.get("producer_epoch"),
            producer_sequence=envelope.get("producer_sequence"),
            event_time=envelope.get("event_time"),
            execution_id=envelope.get("execution_id"),
            parent_execution_id=envelope.get("parent_execution_id"),
            attempt_id=envelope.get("attempt_id"),
            retry_of_attempt_id=envelope.get("retry_of_attempt_id"),
            payload=envelope.get("payload") or {},
        )
        _print(value)
        return
    if command == "ack":
        _print(
            manager.acknowledge_blackbox_attention(
                args.run_id, args.attention_code, actor=args.actor
            )
        )
        return
    if command == "story":
        _print(manager.blackbox_flight_story(args.run_id))
        return

    report = manager.verify_blackbox_flight(args.run_id)
    if command == "export":
        output = Path(args.output).expanduser().resolve(strict=False)
        output.parent.mkdir(parents=True, exist_ok=True)
        content = (
            json.dumps(report, indent=2, sort_keys=True) + "\n"
            if args.format == "json"
            else format_flight_report(report)
        )
        output.write_text(content, encoding="utf-8")
        if args.json:
            _print(
                {
                    "exported": True,
                    "run_id": args.run_id,
                    "format": args.format,
                    "output": str(output),
                    "report_sha256": report.get("report_sha256"),
                }
            )
        else:
            print(f"Agent flight exported to {output}")
            print(f"Report SHA-256: {report.get('report_sha256')}")
        return
    if args.json:
        _print(report)
    else:
        print(format_flight_report(report), end="")


def _format_atflows_review(report: dict[str, Any]) -> str:
    coverage = report["coverage"]
    lines = [
        "AtMem + AtFlows review",
        f"  Run             {report['run_id']}",
        f"  Session         {report['session_id']}",
        f"  Correlation     {report['correlation']}",
    ]
    if report.get("reason"):
        lines.append(f"  Reason          {report['reason']}")
    if coverage["reported"]:
        lines.append(
            f"  Coverage        {coverage['atflows_rows']} rows, "
            f"{coverage['unique_traces']} traces"
            + (" (truncated)" if coverage["truncated"] else "")
        )
    else:
        lines.append("  Coverage        not reported without an authorized exact-session link")
    lines.append(f"  Review leads    {len(report['leads'])}")
    for lead in report["leads"]:
        lines.append(f"    {lead['reason_code']}: {lead['trace_id']}")
    lines.append(f"  Limit           {report['limitation']}")
    return "\n".join(lines) + "\n"


def _read_evidence_token(args: argparse.Namespace) -> str:
    token = args.token or os.environ.get(args.token_env)
    if not token and sys.stdin.isatty():
        token = getpass.getpass("AtMem evidence token: ")
    if not token:
        raise ValueError("AtMem evidence token is required; set the selected token environment variable or use --token")
    return token


def _run_atflows(args: argparse.Namespace) -> None:
    from atmem.control.manager import ControlPlaneManager, DEFAULT_STATE_PATH
    from atmem.evidence.models import EvidenceOperation, EvidenceScope
    from atmem.integrations.atflows import auth_mode, fetch_traces, review_leads

    manager = ControlPlaneManager(args.state or str(DEFAULT_STATE_PATH))
    service = manager.evidence_service()
    principal = service.authenticate(_read_evidence_token(args))
    if principal is None:
        raise ValueError("invalid evidence account token")
    principal.authorize(
        EvidenceOperation.VIEW,
        EvidenceScope(
            principal.scope.tenant_id,
            principal.scope.subject_id,
            principal.scope.workspace_id,
            args.run_id,
        ),
    )
    if auth_mode(args.base_url) == "atmem":
        username = os.environ.get("ATMEM_USERNAME") or input("AtMem username: ")
        password = os.environ.get("ATMEM_PASSWORD") or getpass.getpass("AtMem password: ")
        identity = manager.identity_service()
        session = identity.login(username, password)
        token = session["session_token"]
        try:
            traces = fetch_traces(
                base_url=args.base_url,
                atmem_session=token,
                session_id=args.session_id,
                since_ms=args.since_ms,
                until_ms=args.until_ms,
            )
        finally:
            identity.logout(token)
    else:
        password = os.environ.get(args.password_env) or getpass.getpass("AtFlows Administrator password: ")
        traces = fetch_traces(
            base_url=args.base_url,
            password=password,
            session_id=args.session_id,
            since_ms=args.since_ms,
            until_ms=args.until_ms,
        )
    report = review_leads(
        service,
        principal,
        run_id=args.run_id,
        session_id=args.session_id,
        traces=traces,
        since_ms=args.since_ms,
        until_ms=args.until_ms,
    )
    if args.human:
        print(_format_atflows_review(report), end="")
    else:
        _print(report)


def _run_evidence(args: argparse.Namespace) -> None:
    from atmem.control.manager import ControlPlaneManager, DEFAULT_STATE_PATH
    from atmem.evidence import CaptureMode, EvidenceRole, EvidenceScope

    manager = ControlPlaneManager(args.state or str(DEFAULT_STATE_PATH))
    service = manager.evidence_service()
    command = args.evidence_command
    if command == "status":
        _print(service.protection_status())
        return
    if command == "create-test-accounts":
        credentials = service.create_demo_accounts(subject_id=manager.state().subject_id)
        _print(
            {
                "format": "atmem-evidence-test-credentials-v1",
                "development_only": True,
                "accounts": credentials,
                "warning": "Tokens are shown once. Store them outside the evidence vault.",
            }
        )
        return
    principal = service.authenticate(_read_evidence_token(args))
    if principal is None:
        raise ValueError("invalid evidence account token")
    if command == "show":
        _print({"run_id": args.run_id, "events": service.events(principal, args.run_id)})
        return
    if command == "search":
        _print({"query": args.query, "events": service.search(principal, args.query)})
        return
    if command == "reconstruct":
        _print(service.reconstruct(principal, args.run_id))
        return
    if command == "replay-manifest":
        _print(service.replay_manifest(principal, args.run_id))
        return
    if command == "grant":
        _print(
            service.grant(
                principal,
                principal_id=args.principal_id,
                role=EvidenceRole(args.role),
                scope=EvidenceScope(
                    principal.scope.tenant_id,
                    principal.scope.subject_id,
                    principal.scope.workspace_id,
                    args.run_id,
                ),
            )
        )
        return
    if command == "revoke":
        _print({"principal_id": args.principal_id, "revoked": service.revoke(principal, principal_id=args.principal_id)})
        return
    if command == "delete-run":
        _print(service.delete_run(principal, args.run_id, confirmation=args.confirm))
        return
    if command == "rotate-key":
        _print(service.rotate_key(principal, confirmation=args.confirm))
        return
    if command == "lock":
        _print(service.lock(principal, confirmation=args.confirm))
        return
    if command == "unlock":
        _print(service.unlock(principal, confirmation=args.confirm))
        return
    if command == "set-mode":
        _print(service.set_capture_mode(principal, CaptureMode(args.mode)))
        return
    if command == "export-plaintext":
        output = Path(args.output).expanduser().resolve(strict=False)
        output.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                from atmem.private_paths import protect_private_path
                protect_private_path(output)
                for chunk in service.iter_plaintext_export(
                    principal, args.run_id, confirmation=args.confirm
                ):
                    handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            output.unlink(missing_ok=True)
            raise
        _print(
            {
                "exported": True,
                "run_id": args.run_id,
                "output": str(output),
                "warning": "AtMem encryption no longer protects this plaintext file.",
            }
        )
        return
    raise ValueError(f"unknown evidence command: {command}")


def _run_benchmark_cli(args: argparse.Namespace) -> None:
    from atmem.benchmark.contracts import read_json, write_json
    from atmem.benchmark.external import compare_results, import_longmemeval
    from atmem.benchmark.profiles import list_profiles
    from atmem.benchmark.runner import run_benchmark

    command = args.benchmark_command
    if command == "profiles":
        profiles = list_profiles()
        if args.json:
            _print({"profiles": profiles})
        else:
            for profile in profiles:
                state = "ready" if profile["available"] else "not ready"
                print(
                    f"{profile['mode']}: {state}; egress={profile['egress_class']}; "
                    f"provider={profile['provider']}"
                )
                if profile.get("skip_reason"):
                    print(f"  {profile['skip_reason']}")
        return
    if command == "import-longmemeval":
        result = import_longmemeval(args.input)
        write_json(args.output, result)
        if args.json:
            _print(result)
        else:
            counts = result["counts"]
            print(
                f"Imported {counts['supported']} supported cases; "
                f"{counts['skipped']} skipped; {counts['unsupported']} unsupported."
            )
            print(f"Wrote {Path(args.output).resolve(strict=False)}")
        return
    if command == "compare":
        result = compare_results(read_json(args.left), read_json(args.right))
        if args.output:
            write_json(args.output, result)
        if args.json:
            _print(result)
        else:
            print("Fair comparison: yes")
            print("Systems: " + " vs ".join(result["systems"]))
            print("Outcome: " + result["overall"]["outcome"])
            print(result["overall"]["statement"])
            for name, metric_result in result["metrics"].items():
                print(f"  {name}: {metric_result['winner']}")
            if args.output:
                print(f"Wrote {Path(args.output).resolve(strict=False)}")
        return

    report = run_benchmark(
        profile_name=args.profile,
        dataset_path=args.dataset,
        thresholds_path=args.thresholds,
    )
    if args.output:
        write_json(args.output, report)
    if args.json:
        _print(report)
    else:
        print(f"Memory benchmark: {report['status'].upper()}")
        print(f"Profile: {report['profile']['mode']}")
        print(f"Cases: {len(report['case_results'])}")
        print(f"Quality digest: {report['quality_sha256']}")
        for failure in report["failures"]:
            print(f"  FAIL: {failure}")
        if args.output:
            print(f"Wrote {Path(args.output).resolve(strict=False)}")
    if not report["passed"]:
        raise SystemExit(2 if report["status"] == "skipped" else 1)


def _confirm_control_host(
    manager: object, *, non_interactive: bool
) -> None:
    state = manager.state()  # type: ignore[attr-defined]
    if non_interactive:
        return
    if not sys.stdin.isatty():
        raise ValueError(
            f"confirmation required; rerun with --yes after reviewing host {state.host}"
        )
    entered = input(f"Type the host name `{state.host}` to confirm: ").strip()
    if entered != state.host:
        raise ValueError("host confirmation did not match")


if __name__ == "__main__":
    main()
