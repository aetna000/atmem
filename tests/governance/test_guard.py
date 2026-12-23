import os
import json
import hashlib
from pathlib import Path
from unittest.mock import Mock

import pytest

from atmem.governance.client import GovernanceClient, load_connection, save_connection
from atmem.governance.guard import GovernanceGuard
from atmem.private_paths import private_path
from atmem.mcp import MCPServer


def test_connection_is_private_and_never_returns_the_token(tmp_path):
    path = tmp_path / 'connection.json'
    client = GovernanceClient('https://atmem.ai/api/governance', 'atm_'+'a'*32+'.'+'b'*43)
    result = save_connection(client, {'agentId':'main','workspaceId':'c'*32}, path, enforce=True)
    assert 'api_key' not in result
    # POSIX mode bits, or the owner-only protected DACL on Windows.
    assert path.stat().st_mode & 0o777 == 0o600 if os.name != 'nt' else private_path(path)
    _, binding = load_connection(path)
    assert binding['enforce'] is True
    if os.name != 'nt':
        path.chmod(0o644)
    else:
        import subprocess
        # Windows form of a world-readable credential: an allow ACE for Everyone.
        subprocess.run(['icacls', str(path), '/grant', '*S-1-1-0:(R)'], check=True, capture_output=True)
    with pytest.raises(ValueError, match='owner-only'):
        load_connection(path)


def test_activated_policy_blocks_other_scopes_before_memory_is_called(tmp_path, monkeypatch):
    client = Mock()
    binding = {'agentId':'main','workspaceId':'c'*32,'enforce':True}
    client.identity.return_value = binding
    client.policy.return_value = {'allowedAgentIds':['main'], 'sharedScopes':['project:shared'],
        'blockedScopes':['private'], 'providerKinds':['atmem'], 'maxContextBytes':8192}
    monkeypatch.setattr('atmem.governance.guard.load_connection', lambda path: (client,binding))
    guard = GovernanceGuard(tmp_path/'connection.json')
    assert guard.check('project:shared') == 8192
    with pytest.raises(PermissionError): guard.check('private')
    monkeypatch.setattr(GovernanceGuard,'configured',lambda:guard)
    memory = Mock()
    server = MCPServer(memory,default_subject='private')
    result=server.handle({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'memory_list','arguments':{}}})
    assert result['result']['isError'] is True
    assert memory.mock_calls == []


def test_policy_refresh_failure_withholds_instead_of_using_expired_policy(tmp_path, monkeypatch):
    client = Mock();client.policy.side_effect=PermissionError('revoked')
    monkeypatch.setattr('atmem.governance.guard.load_connection',lambda path:(client,{'enforce':True,'agentId':'main','workspaceId':'c'*32}))
    with pytest.raises(PermissionError):GovernanceGuard(tmp_path/'connection.json').check('project:shared')


def test_endpoint_rejects_credential_leaks_and_plain_http():
    for endpoint in ['http://atmem.ai','https://user:secret@atmem.ai','https://atmem.ai/?token=secret','https://atmem.ai/#token']:
        with pytest.raises(ValueError):GovernanceClient(endpoint,'atm_'+'a'*32+'.'+'b'*43)


def test_governed_verify_never_escalates_to_all_subjects_and_writes_keep_bound_actor(monkeypatch, tmp_path):
    guard = Mock(binding={'agentId':'bound-agent','workspaceId':'c'*32}, policy={}, path=tmp_path / 'connection.json')
    guard.check.return_value = 256
    monkeypatch.setattr(GovernanceGuard, 'configured', lambda: guard)
    memory = Mock()
    memory.verify.return_value = {'ok': True}
    memory.remember.return_value = {'committed': True, 'details': 'x' * 1000}
    server = MCPServer(memory, default_subject='project:shared')
    def call(name, args):
        return server.handle({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}})['result']
    assert call('memory_verify', {})['isError'] is False
    assert memory.verify.call_args.args[0] == 'project:shared'
    assert call('memory_verify', {'checkpoints_path':'/outside/private.json'})['isError'] is True
    assert call('memory_remember', {'message':'Shared deployment decision', 'actor':'spoofed-agent'})['isError'] is False
    assert memory.remember.call_args.kwargs['actor'] == 'agent:bound-agent'
    memory.form_episode.return_value = {'created': True}
    part={'part_id':'part-0','ordinal':0,'kind':'text','source_type':'user_message','content':'Shared decision',
          'content_sha256':'sha256:'+hashlib.sha256(b'Shared decision').hexdigest()}
    assert call('memory_form_episode', {'episode_id':'shared-episode','idempotency_key':'once','agent_id':'spoofed','workspace_id':'other','parts':[part]})['isError'] is False
    assert memory.form_episode.call_args.args[0].scope.agent_id == 'bound-agent'
    assert memory.form_episode.call_args.args[0].scope.workspace_id == 'c'*32
    memory.list.return_value = {'records': ['sensitive' * 200]}
    withheld = call('memory_list', {})
    assert withheld['isError'] is True
    assert 'sensitive' not in withheld['content'][0]['text']
    # Wire-visible escaped/pretty JSON must fit, not just its compact UTF-8 value.
    memory.list.return_value = {'records': ['界' * 50]}
    assert call('memory_list', {})['isError'] is True


def test_after_the_saved_end_date_only_a_fresh_answer_counts(tmp_path, monkeypatch):
    client = Mock()
    binding = {'agentId':'main','workspaceId':'c'*32,'enforce':True,'expiresAt':1001000}
    policy = {'allowedAgentIds':['main'], 'sharedScopes':['shared'],
        'blockedScopes':[], 'providerKinds':['atmem'], 'maxContextBytes':8192}
    client.policy.return_value = policy
    monkeypatch.setattr('atmem.governance.guard.load_connection',lambda path:(client,binding))
    monkeypatch.setattr('atmem.governance.guard.time.time',lambda:1000)
    guard=GovernanceGuard(tmp_path/'connection.json')
    assert guard.check('shared')==8192
    monkeypatch.setattr('atmem.governance.guard.time.time',lambda:1002)
    client.policy.side_effect=PermissionError('invalid_credential')  # atmem.ai says the key expired
    with pytest.raises(PermissionError):
        guard.check('shared')
    client.policy.side_effect=None  # the key was renewed
    assert guard.check('shared')==8192
    assert guard.check('shared')==8192
    assert client.policy.call_count==3  # asked again once, then cached as usual
