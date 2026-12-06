"""One source interface for local and managed AtMem gateway clients."""
import json
from atmem.mcp.server import MCPServer, _result, _error


def tools():
    return [
        {'name':'context_sources','description':'List connected knowledge sources this agent may use.','inputSchema':{'type':'object','properties':{},'additionalProperties':False}},
        {'name':'context_read','description':'Retrieve context from an explicitly permitted source. No arbitrary SQL or URLs.','inputSchema':{'type':'object','properties':{'source_id':{'type':'string'},'query':{'type':'string'}},'required':['source_id','query'],'additionalProperties':False}},
        {'name':'context_write','description':'Save memory to a source with a separate write grant. No automatic retry after an uncertain write.','inputSchema':{'type':'object','properties':{'source_id':{'type':'string'},'text':{'type':'string'}},'required':['source_id','text'],'additionalProperties':False}},
    ]


class GatewayMCPServer(MCPServer):
    SERVER_NAME='atmem-context'
    def __init__(self, client):
        from atmem.receipts.gateway import Recorder
        self.client = client
        from pathlib import Path
        credential_file = getattr(client, "credential_file", None)
        self.recorder = Recorder(Path(credential_file) if isinstance(credential_file,(str,Path)) else None)

    def _receipt(self, request, tool, args, result, *, denied=False):
        from atmem.receipts.gateway import failed
        from atmem.home.layout import resolve_home
        try:
            binding = self.client.receipt_binding
            if not isinstance(binding, dict) or not binding.get("workspaceId"):
                return
            store = binding.get("store") or resolve_home() / "receipts" / binding["workspaceId"] / "sources"
            if binding.get("native_store") and isinstance(result, dict):
                # The source alias and native MCP route disclose the same canonical item.
                result = {**result, "source_id": binding["subject"]}
            self.recorder.record(store=store, subject=binding.get("subject") or args.get("source_id","gateway"),
                                 actor=lambda _: binding["agentId"], request=request, tool=tool, args=args,
                                 result=result, denied=denied, workspace=binding["workspaceId"],
                                 policy=binding.get("policy"))
        except Exception as error:
            failed(error)

    def _tool_definitions(self):return tools()
    def _call_tool(self,request_id,name,arguments):
        try:
            if not isinstance(arguments,dict):raise ValueError('invalid tool arguments')
            if name=='context_sources' and not arguments:result=self.client.list()
            elif name=='context_read' and set(arguments)=={'source_id','query'}:result=self.client.query(arguments['source_id'],'read',arguments['query'])
            elif name=='context_write' and set(arguments)=={'source_id','text'}:result=self.client.query(arguments['source_id'],'write',arguments['text'])
            else:raise ValueError('unknown context tool or arguments')
            self._receipt(request_id, name, arguments, result)
            return _result(request_id,{'content':[{'type':'text','text':json.dumps(result,ensure_ascii=False,default=str)}],'isError':False})
        except Exception as error:
            self._receipt(request_id, name, arguments, None, denied=True)
            # Upstream details/credentials never appear in protocol diagnostics.
            code=getattr(error,'code',None) or ('access_denied' if isinstance(error,PermissionError) else 'context_budget_exceeded' if isinstance(error,ValueError) and 'budget' in str(error) else 'context_request_failed')
            return _result(request_id,{'content':[{'type':'text','text':code}],'isError':True})
    def handle(self,message):
        if not isinstance(message,dict):return _error(None,-32600,'invalid request')
        return super().handle(message)
