"""Agent-first source administration using the existing private governance key."""
from pathlib import Path
from .registry import identifier
from atmem.governance.client import load_connection


def source_operation(operation,*,credential_file=None,workspace_id=None,source_id=None,spec=None):
    client,binding=load_connection(Path(credential_file).expanduser() if credential_file else None)
    identity=client.identity()
    if identity['agentId']!=binding['agentId'] or identity['workspaceId']!=binding['workspaceId']:
        raise PermissionError('credential identity changed')
    workspace=identifier(workspace_id or identity['workspaceId'])
    path='/v1/workspaces/'+workspace+'/sources'
    if operation=='list':return client.request(path)
    if operation=='register':return client.request(path,method='PUT',body=spec)
    if operation=='remove':return client.request(path+'/'+identifier(source_id),method='DELETE')
    raise ValueError('unsupported source administration operation')
