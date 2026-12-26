"""Enroll an agent and produce a secret-free MCP configuration in one step."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from atmem.home.layout import resolve_home
from atmem.installs import module_arguments
from atmem.private_paths import protect_private_path
from .client import GovernanceClient, connection_path, load_connection, save_connection


def connect(*, scope: str, token: str | None = None, api_base: str = 'https://atmem.ai/api/governance',
            credential_file: str | None = None, database: str | None = None, out: str | None = None) -> dict:
    if not scope or len(scope)>128 or any(ord(c)<32 for c in scope):
        raise ValueError('choose one explicit memory scope of 1–128 characters')
    if credential_file:
        if token is not None:
            raise ValueError('choose a credential file or a key, not both')
        client,_=load_connection(Path(credential_file).expanduser())
    else:
        if not token:
            raise ValueError('provide an agent key through the private prompt or stdin')
        client=GovernanceClient(api_base,token)
    identity=client.identity()
    if 'workspaces:manage' in identity.get('permissions',[]):
        raise ValueError('account setup keys are management-only; use atmem setup to enroll scoped memory credentials')
    policy=client.policy(identity)
    if identity['agentId'] not in policy.get('allowedAgentIds',[]) or scope not in policy.get('sharedScopes',[]) or scope in policy.get('blockedScopes',[]) or 'atmem' not in policy.get('providerKinds',[]):
        raise PermissionError('this key cannot use the selected native memory scope; ask the workspace owner to grant it')
    # Validate output before changing enrollment, and never replace an unrelated
    # host configuration, active credential file or existing MCP configuration.
    target=Path(out).expanduser().absolute() if out else None
    if target and (target.exists() or target.is_symlink() or target.resolve()==connection_path().resolve()):
        raise ValueError('MCP output must be a new file; existing configuration is not overwritten')
    home=resolve_home()
    db=Path(database).expanduser().absolute() if database else home/'memory'/'memories.db'
    configuration={'mcpServers':{'atmem':{'command':sys.executable,
        'args':module_arguments('atmem.cli','mcp','--db',str(db),'--subject',scope),
        'env':{'ATMEM_HOME':str(home)}}}}
    if target and target.resolve() == db.resolve():
        raise ValueError("MCP output must be separate from the memory database")
    result={'connected':True,'agent_id':identity['agentId'],'workspace_id':identity['workspaceId'],
        'scope':scope,'enforcement':'active','mcp_config':configuration}
    if target:
        target.parent.mkdir(parents=True,exist_ok=True)
        # Publish exclusively so a concurrent writer cannot lose its config.
        fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as stream:
                protect_private_path(target)
                json.dump(configuration,stream,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        result['mcp_config_file']=str(target)
    try:
        save_connection(client,identity,enforce=True)
    except BaseException:
        if target:
            target.unlink(missing_ok=True)
        raise
    return result
