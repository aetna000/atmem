import io
import json
import sys
import threading
from unittest.mock import Mock
from urllib.error import HTTPError
import pytest
from atmem.governance.client import GovernanceClient
from atmem.governance.progress import SetupProgress


def test_live_progress_precedes_completion_and_heartbeat_never_touches_stdout(capsys):
    class Stream(io.StringIO):
        def write(self,value):
            result=super().write(value)
            if 'still working' in self.getvalue():reported.set()
            return result
    reported=threading.Event();stream=Stream()
    with SetupProgress(stream=stream,interval=.01) as progress:
        progress('verify_memory_mcp')
        assert reported.wait(3),'progress must be emitted while the operation is still running'
    assert 'verifying memory MCP' in stream.getvalue()
    assert capsys.readouterr().out==''
    silent=io.StringIO()
    with SetupProgress(stream=silent,quiet=True):pass
    assert silent.getvalue()==''


def test_workspace_limit_recovery_names_owned_projects_without_exposing_raw_error(monkeypatch):
    token='atm_'+'a'*32+'.'+'B'*43
    failure=HTTPError('https://atmem.ai/api/governance/v1/workspaces',429,'limit',{},io.BytesIO(b'{"error":"workspace_limit"}'))
    response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
    response.read.return_value=json.dumps({'format':'atmem-governance-v1','result':[{'id':'c'*32,'name':'Acceptance AWS','keyDigest':'must-not-expose'}]}).encode()
    opener=Mock();opener.open.side_effect=[failure,response]
    monkeypatch.setattr('atmem.governance.client.build_opener',lambda *_:opener)
    with pytest.raises(RuntimeError) as result:GovernanceClient('https://atmem.ai/api/governance',token).request('/v1/workspaces',method='POST',body={'name':'duplicate'})
    error=result.value
    assert 'Acceptance AWS' in str(error) and '--workspace '+'c'*32 in str(error)
    assert error.code=='workspace_limit' and error.status==429
    assert 'must-not-expose' not in str(error) and token not in str(error)
    assert error.available_workspaces==[{'id':'c'*32,'name':'Acceptance AWS'}]


def test_setup_is_first_cli_command_and_json_output_remains_clean(monkeypatch,capsys):
    from atmem import cli
    monkeypatch.setattr(sys,'argv',['atmem','--help'])
    with pytest.raises(SystemExit):cli.main()
    output=capsys.readouterr().out
    assert output.index('setup')<output.index('status')
    def setup(**kwargs):kwargs['progress_callback']('verify_memory_mcp');return {'ready':True}
    monkeypatch.setattr('atmem.governance.setup.setup',setup)
    monkeypatch.setenv('ATMEM_API_KEY','atm_synthetic')
    monkeypatch.setattr(sys,'argv',['atmem','setup','--json'])
    cli.main();output=capsys.readouterr()
    assert json.loads(output.out)=={'ready':True} and 'verifying memory MCP' in output.err


