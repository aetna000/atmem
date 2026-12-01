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
        tools.append({'name':'governance_sources','description':'List, register or remove source metadata and per-agent read/write grants. Source credentials stay on the gateway.','inputSchema':{'type':'object','properties':{'operation':{'enum':['list','register','remove']},'workspace_id':{'type':'string'},'source_id':{'type':'string'},'spec':{'type':'object','additionalProperties':False,'required':['id','name','kind','scope','operations','grants','expectedRevision'],'properties':{'id':{'type':'string'},'name':{'type':'string','maxLength':100},'kind':{'enum':['rag','database','memory']},'scope':{'type':'string'},'operations':{'type':'array','items':{'enum':['read','write']}},'grants':{'type':'object','additionalProperties':{'type':'array','items':{'enum':['read','write']}}},'expectedRevision':{'type':'integer','minimum':0}}}},'required':['operation'],'additionalProperties':False}})
        tools.append({'name':'governance_gateway','description':'Inspect, enable or disable paid managed hosting. Free/trial cannot enable it. Does not upload source credentials.','inputSchema':{'type':'object','properties':{'operation':{'enum':['status','enable','disable']},'workspace_id':{'type':'string'},'region':{'enum':['us-central1','europe-west1','australia-southeast1']}},'required':['operation'],'additionalProperties':False}})
        return tools

    def handle(self, message):
        if not isinstance(message,dict):
            return _error(None,-32600,'invalid request')
        if message.get('method')=='tools/call':
            params=message.get('params')
            if not isinstance(params,dict) or params.get('name') not in {'governance_workspace','governance_sources','governance_gateway'}:
                return _error(message.get('id'),-32602,'unknown administration tool')
        return super().handle(message)

    def _call_tool(self,request_id,name,arguments):
        if name not in {'governance_sources','governance_gateway'}:
            return super()._call_tool(request_id,name,arguments)
        from atmem.mcp.server import _result
        import json
        try:
            if not isinstance(arguments,dict):raise ValueError('invalid arguments')
            if name=='governance_sources':
                from atmem.gateway.client import source_operation
                if set(arguments)-{'operation','workspace_id','source_id','spec'}:raise ValueError('unexpected arguments')
                result=source_operation(**arguments,credential_file=self.credential_file)
            else:
                from .client import load_connection
                from atmem.gateway.registry import identifier
                from pathlib import Path
                if set(arguments)-{'operation','workspace_id','region'}:raise ValueError('unexpected arguments')
                client,binding=load_connection(Path(self.credential_file))
                path='/v1/workspaces/'+identifier(arguments.get('workspace_id') or binding['workspaceId'])+'/gateway'
                operation=arguments.get('operation')
                if operation=='status':result=client.request(path)
                elif operation=='enable':result=client.request(path,method='PUT',body={'region':arguments.get('region')})
                elif operation=='disable':result=client.request(path,method='DELETE')
                else:raise ValueError('unknown gateway operation')
            return _result(request_id,{'content':[{'type':'text','text':json.dumps(result)}],'isError':False})
        except Exception as error:
            return _result(request_id,{'content':[{'type':'text','text':getattr(error,'code','source_administration_failed')}],'isError':True})

    def _tool_governance_workspace(self, arguments):
        allowed={'operation','agent','scopes','permissions','expires_days','out','key_id','policy','activate_memory','workspace_id','name','request_id','after'}
        if not isinstance(arguments,dict) or set(arguments)-allowed:
            raise ValueError('unexpected administration arguments')
        return workspace_operation(**arguments,credential_file=self.credential_file)
