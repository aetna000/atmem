import json
from unittest.mock import Mock
import pytest
from atmem.governance.connect import connect


def fixture(monkeypatch,tmp_path):
    monkeypatch.setenv('ATMEM_HOME',str(tmp_path/'agent'))
    client=Mock();client.identity.return_value={'kind':'agent','agentId':'agent-a','workspaceId':'a'*32,'expiresAt':9999999999999}
    client.policy.return_value={'allowedAgentIds':['agent-a'],'sharedScopes':['project:shared'],'blockedScopes':['private'],'providerKinds':['atmem']}
    monkeypatch.setattr('atmem.governance.connect.GovernanceClient',lambda *args:client)
    saved=Mock();monkeypatch.setattr('atmem.governance.connect.save_connection',saved)
    return client,saved


def test_one_step_connection_activates_scoped_access_and_outputs_no_secret(monkeypatch,tmp_path):
    client,saved=fixture(monkeypatch,tmp_path);token='atm_'+'a'*32+'.'+'b'*43
    out=tmp_path/'mcp.json';result=connect(scope='project:shared',token=token,out=str(out),database=str(tmp_path/'shared.db'))
    assert result['connected'] is True and result['enforcement']=='active'
    assert saved.call_args.kwargs['enforce'] is True
    config=json.loads(out.read_text());entry=config['mcpServers']['atmem']
    assert entry['args'][-1]=='project:shared' and entry['env']['ATMEM_HOME']==str(tmp_path/'agent')
    assert token not in json.dumps(result)+out.read_text()
    assert str(tmp_path/'shared.db') in entry['args']


def test_denied_scope_does_not_save_credentials_or_config(monkeypatch,tmp_path):
    client,saved=fixture(monkeypatch,tmp_path)
    with pytest.raises(PermissionError):connect(scope='private',token='hidden')
    saved.assert_not_called()


def test_mcp_config_never_overwrites_existing_host_configuration(monkeypatch,tmp_path):
    client,saved=fixture(monkeypatch,tmp_path);out=tmp_path/'mcp.json';out.write_text('existing host config')
    with pytest.raises(ValueError,match='not overwritten'):connect(scope='project:shared',token='hidden',out=str(out))
    assert out.read_text()=='existing host config';saved.assert_not_called()


def test_distinct_agent_homes_use_same_store_without_sharing_credentials(monkeypatch,tmp_path):
    client,saved=fixture(monkeypatch,tmp_path)
    shared=tmp_path/'project'/'memory.db'
    a=connect(scope='project:shared',token='agent-a-key',database=str(shared))
    monkeypatch.setenv('ATMEM_HOME',str(tmp_path/'agent-b'))
    client.identity.return_value['agentId']='agent-b'
    client.policy.return_value['allowedAgentIds'].append('agent-b')
    b=connect(scope='project:shared',token='agent-b-key',database=str(shared))
    first=a['mcp_config']['mcpServers']['atmem'];second=b['mcp_config']['mcpServers']['atmem']
    assert first['args']==second['args']
    assert first['env']!=second['env']
    assert a['agent_id']!=b['agent_id']



def test_mcp_output_cannot_replace_memory_database(monkeypatch,tmp_path):
    client,saved=fixture(monkeypatch,tmp_path)
    db=tmp_path/'memory.db'
    with pytest.raises(ValueError,match='separate'):
        connect(scope='project:shared',token='hidden',database=str(db),out=str(db))
    assert not db.exists();saved.assert_not_called()


def test_failed_private_credential_save_removes_generated_config(monkeypatch,tmp_path):
    client,saved=fixture(monkeypatch,tmp_path);saved.side_effect=OSError('credential storage unavailable')
    out=tmp_path/'mcp.json'
    with pytest.raises(OSError):connect(scope='project:shared',token='hidden',out=str(out))
    assert not out.exists()
