"""A management-only MCP profile; it never opens a memory store."""
from __future__ import annotations
from atmem.mcp.server import MCPServer, _error
from .workspace import workspace_operation

class AdministrationMCPServer(MCPServer):
    SERVER_NAME = "atmem-administration"

    def __init__(self, credential_file: str):
        self.credential_file = credential_file
        self.memory = None
        self.governance_guard = None
        self.default_subject = ""
        self.checkpoints_path = None

    def _tool_definitions(self):
        tools=[tool for tool in super()._tool_definitions() if tool['name']=='governance_workspace']
        tools[0]['description']='Manage owned workspaces, discover limits, inspect activity, and configure policies and scoped agent keys. Cannot manage billing or delete the owner account. Credentials stay in the bound private file.'
        tools[0]['inputSchema']['properties'].pop('file',None)
        tools[0]['inputSchema']['properties']['policy']['description']='Full policy JSON including expectedRevision; omit to inspect.'
        return tools

    def handle(self, message):
        if not isinstance(message,dict):
            return _error(None,-32600,'invalid request')
        if message.get('method')=='tools/call':
            params=message.get('params')
            if not isinstance(params,dict) or params.get('name')!='governance_workspace':
                return _error(message.get('id'),-32602,'unknown administration tool')
        return super().handle(message)

    def _tool_governance_workspace(self, arguments):
        allowed={'operation','agent','scopes','permissions','expires_days','out','key_id','policy','activate_memory','workspace_id','name','request_id','after'}
        if not isinstance(arguments,dict) or set(arguments)-allowed:
            raise ValueError('unexpected administration arguments')
        return workspace_operation(**arguments,credential_file=self.credential_file)
