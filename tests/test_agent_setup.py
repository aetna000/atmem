from __future__ import annotations
import io
import json
from pathlib import Path
import subprocess
import pytest
from atmem.governance.setup import _publish_config,_verify_mcp
from atmem.governance.admin_mcp import AdministrationMCPServer


def test_host_merge_preserves_unrelated_config_and_is_repeatable(tmp_path: Path):
    target=tmp_path/'host.json';target.write_text(json.dumps({'mcpServers':{'atmem':{'command':'prior-project'},'other':{'command':'user-tool'}},'setting':{'preserve':True}}))
    entries={'atmem':{'command':'pinned-python','args':['-m','atmem.cli','mcp']}}
    first=_publish_config(target,entries,tmp_path/'locks');assert first['server_names'][0]!='atmem'
    result=json.loads(target.read_text());assert result['mcpServers']['atmem']=={'command':'prior-project'}
    assert result['mcpServers']['other']=={'command':'user-tool'} and result['setting']=={'preserve':True}
    before=target.read_bytes();again=_publish_config(target,entries,tmp_path/'locks')
    assert again['changed'] is False and target.read_bytes()==before
    assert len(result['mcpServers'])==3


def test_host_merge_refuses_credential_files_without_modification(tmp_path: Path):
    target=tmp_path/'connection.json';target.write_text(json.dumps({'format':'atmem-governance-connection-v1','api_key':'sentinel-never-upload'}));before=target.read_bytes()
    with pytest.raises(ValueError,match='credential file'):
        _publish_config(target,{'atmem':{'command':'python'}},tmp_path/'locks')
    assert target.read_bytes()==before
    assert not list(tmp_path.glob('.atmem-mcp-*'))


def test_administration_profile_exposes_only_management_and_never_opens_memory(tmp_path: Path,monkeypatch):
    import atmem.governance.admin_mcp as admin
    called=[]
    monkeypatch.setattr(admin,'workspace_operation',lambda **args:called.append(args) or {'ok':True})
    server=AdministrationMCPServer(str(tmp_path/'bound-private-credential.json'))
    listed=server.handle({'jsonrpc':'2.0','id':1,'method':'tools/list'})
    assert [tool['name'] for tool in listed['result']['tools']]==['governance_workspace','governance_sources','governance_gateway']
    assert 'file' not in listed['result']['tools'][0]['inputSchema']['properties']
    denied=server.handle({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'memory_remember','arguments':{'message':'must not be stored'}}})
    assert denied['error']['code']==-32602 and not list(tmp_path.iterdir())
    escaped=server.handle({'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'governance_workspace','arguments':{'operation':'keys','credential_file':'another-agent-secret'}}})
    assert escaped['result']['isError'] is True and called==[]
    valid=server.handle({'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'governance_workspace','arguments':{'operation':'workspaces'}}})
    assert valid['result']['isError'] is False
    assert called==[{'operation':'workspaces','credential_file':str(tmp_path/'bound-private-credential.json')}]
    assert server.handle([])['error']['code']==-32600


def test_mcp_verification_never_returns_child_error_contents(monkeypatch):
    monkeypatch.setattr(subprocess,'run',lambda *args,**kwargs:subprocess.CompletedProcess(args[0],1,b'',b'sentinel-secret-from-failed-child'))
    with pytest.raises(RuntimeError) as exc:_verify_mcp({'command':'python','args':[]},'memory_capabilities')
    assert 'sentinel-secret' not in str(exc.value)


def test_mcp_verification_requires_the_capability_reply(monkeypatch):
    replies=[{'jsonrpc':'2.0','id':1,'result':{'serverInfo':{'name':'atmem'}}},
             {'jsonrpc':'2.0','id':2,'result':{'tools':[{'name':'memory_capabilities'}]}}]
    output=('\n'.join(json.dumps(value) for value in replies)+'\n').encode()
    monkeypatch.setattr(subprocess,'run',lambda *args,**kwargs:subprocess.CompletedProcess(args[0],0,output,b''))
    with pytest.raises(RuntimeError,match='capability verification'):_verify_mcp({'command':'python','args':[]},'memory_capabilities')


def test_memory_mcp_administration_cannot_read_arbitrary_policy_files(tmp_path: Path,monkeypatch):
    from atmem import Memory
    from atmem.mcp import MCPServer
    import atmem.governance.workspace as workspace
    invoked=[]
    monkeypatch.setattr(workspace,'workspace_operation',lambda **kwargs:invoked.append(kwargs))
    memory=Memory(':memory:')
    try:
        server=MCPServer(memory)
        reply=server.handle({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'governance_workspace','arguments':{'operation':'policy','file':str(tmp_path/'provider-credentials.json')}}})
        assert reply['result']['isError'] is True and invoked==[]
    finally:memory.close()


@pytest.mark.parametrize('existing',[{'env':None,'args':[]},{'env':[],'args':None}])
def test_host_merge_preserves_unrelated_entries_with_nonobject_environment(tmp_path: Path,existing):
    target=tmp_path/'host.json'
    target.write_text(json.dumps({'mcpServers':{'atmem':existing}}))
    expected={'command':'python','args':['-m','atmem.cli','mcp'],'env':{'ATMEM_HOME':str(tmp_path/'home')}}
    published=_publish_config(target,{'atmem':expected},tmp_path/'locks')
    saved=json.loads(target.read_text())['mcpServers']
    assert saved['atmem']==existing
    assert saved[published['server_names'][0]]==expected
