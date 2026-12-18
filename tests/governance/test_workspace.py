import os
import json
from unittest.mock import Mock

import pytest

from atmem.governance.client import GovernanceClient, load_connection, save_connection
from atmem.governance.workspace import workspace_operation
from atmem.private_paths import private_path


def test_uncertain_key_registration_reuses_private_credential_without_exposing_it(tmp_path, monkeypatch):
    client=Mock(api_base='https://atmem.ai/api/governance')
    identity={'agentId':'admin','workspaceId':'c'*32,'expiresAt':4102444800000}
    client.identity.return_value=identity
    client.request.side_effect=[RuntimeError('uncertain'),{'keyId':'created','agentId':'worker'}]
    monkeypatch.setattr('atmem.governance.workspace.load_connection',lambda path=None:(client,identity) if path is None else load_connection(path))
    target=tmp_path/'worker.json'
    with pytest.raises(RuntimeError):
        workspace_operation('create-key',agent='worker',scopes=['project:shared'],out=str(target))
    original=json.loads(target.read_text())
    result=workspace_operation('create-key',agent='worker',scopes=['project:shared'],out=str(target))
    assert result['registered'] is True
    assert client.request.call_args_list[0].kwargs['body']==client.request.call_args_list[1].kwargs['body']
    assert original['api_key'] not in json.dumps(result)
    # POSIX mode bits, or the owner-only protected DACL on Windows.
    assert target.stat().st_mode & 0o777 == 0o600 if os.name != 'nt' else private_path(target)
    with pytest.raises(ValueError,match='different registration'):
        workspace_operation('create-key',agent='other-worker',scopes=['project:shared'],out=str(target))


def test_policy_update_preserves_cas_and_key_revocation_rejects_path_injection(tmp_path,monkeypatch):
    client=Mock();binding={'agentId':'admin','workspaceId':'c'*32}
    client.identity.return_value=binding
    monkeypatch.setattr('atmem.governance.workspace.load_connection',lambda:(client,binding))
    policy=tmp_path/'policy.json';policy.write_text(json.dumps({'expectedRevision':7,'sharedScopes':['project:shared']}))
    workspace_operation('policy',file=str(policy))
    assert client.request.call_args.kwargs['body']['expectedRevision']==7
    workspace_operation('policy',policy={'expectedRevision':8,'sharedScopes':['project:shared']})
    assert client.request.call_args.kwargs['body']['expectedRevision']==8
    with pytest.raises(ValueError,match='not both'):
        workspace_operation('policy',file=str(policy),policy={'expectedRevision':8})
    with pytest.raises(ValueError):workspace_operation('revoke-key',key_id='../other')
    workspace_operation('revoke-key',key_id='a'*32)
    assert client.request.call_args.kwargs['method']=='DELETE'


def test_mcp_administration_uses_server_permissions_independently_of_memory_grants(monkeypatch):
    from atmem.mcp import MCPServer
    from atmem.governance.guard import GovernanceGuard
    guard=Mock();guard.check.side_effect=PermissionError('memory not granted')
    monkeypatch.setattr(GovernanceGuard,'configured',lambda:guard)
    operation=Mock(return_value={'revision':1})
    monkeypatch.setattr('atmem.governance.workspace.workspace_operation',operation)
    server=MCPServer(Mock())
    result=server.handle({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'governance_workspace','arguments':{'operation':'policy','policy':{'expectedRevision':0}}}})
    assert result['result']['isError'] is False
    guard.check.assert_not_called()
    assert operation.call_args.kwargs['policy']=={'expectedRevision':0}



def test_delegated_memory_activation_is_explicit_and_survives_registration_retry(tmp_path, monkeypatch):
    client=Mock(api_base='https://atmem.ai/api/governance')
    identity={'agentId':'admin','workspaceId':'c'*32,'expiresAt':4102444800000}
    client.identity.return_value=identity
    client.request.side_effect=[RuntimeError('uncertain'),{'keyId':'created','agentId':'worker'}]
    monkeypatch.setattr('atmem.governance.workspace.load_connection',lambda path=None:(client,identity) if path is None else load_connection(path))
    target=tmp_path/'worker.json'
    with pytest.raises(RuntimeError):
        workspace_operation('create-key',agent='worker',scopes=['project:shared'],out=str(target),activate_memory=True)
    result=workspace_operation('create-key',agent='worker',scopes=['project:shared'],out=str(target),activate_memory=True)
    assert result['registered'] is True
    assert client.request.call_args.kwargs['body']['activateMemory'] is True
    assert client.request.call_args_list[0].kwargs['body']==client.request.call_args_list[1].kwargs['body']
    with pytest.raises(ValueError):
        workspace_operation('create-key',agent='worker',scopes=['project:shared'],out=str(target),activate_memory=False)
    with pytest.raises(ValueError,match='boolean'):
        workspace_operation('create-key',agent='worker',activate_memory='yes')
