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
    def __init__(self,client):self.client=client
    def _tool_definitions(self):return tools()
    def _call_tool(self,request_id,name,arguments):
        try:
            if not isinstance(arguments,dict):raise ValueError('invalid tool arguments')
            if name=='context_sources' and not arguments:result=self.client.list()
            elif name=='context_read' and set(arguments)=={'source_id','query'}:result=self.client.query(arguments['source_id'],'read',arguments['query'])
            elif name=='context_write' and set(arguments)=={'source_id','text'}:result=self.client.query(arguments['source_id'],'write',arguments['text'])
            else:raise ValueError('unknown context tool or arguments')
            return _result(request_id,{'content':[{'type':'text','text':json.dumps(result,ensure_ascii=False,default=str)}],'isError':False})
        except Exception as error:
            # Upstream details/credentials never appear in protocol diagnostics.
            code=getattr(error,'code',None) or ('access_denied' if isinstance(error,PermissionError) else 'context_budget_exceeded' if isinstance(error,ValueError) and 'budget' in str(error) else 'context_request_failed')
            return _result(request_id,{'content':[{'type':'text','text':code}],'isError':True})
    def handle(self,message):
        if not isinstance(message,dict):return _error(None,-32600,'invalid request')
        return super().handle(message)
