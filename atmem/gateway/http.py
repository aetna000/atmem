"""Bounded HTTP/JSON and stateless MCP transport for the source gateway."""
import json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit
from urllib.request import Request,build_opener
from urllib.error import HTTPError
from atmem.governance.client import NoRedirect,load_connection
from atmem.gateway.mcp import GatewayMCPServer


class GatewayDenied(PermissionError):
    """The gateway said no. The message is fixed, so it is safe to show."""
    code='gateway_access_denied'


class RemoteGatewayClient:
    def __init__(self,endpoint,credential_file=None):
        parsed=urlsplit(endpoint)
        if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname or not (parsed.scheme=='https' or (parsed.scheme=='http' and parsed.hostname in {'127.0.0.1','::1'})):
            raise ValueError('gateway must use HTTPS or loopback HTTP')
        self.endpoint=endpoint.rstrip('/');self.credential_file=credential_file
    def request(self,body):
        client,self.receipt_binding=load_connection(self.credential_file)
        request=Request(self.endpoint+'/query',data=json.dumps(body,ensure_ascii=False).encode('utf-8'),headers={'Authorization':'Bearer '+client.token,'Content-Type':'application/json'},method='POST')
        try:
            with build_opener(NoRedirect).open(request,timeout=20) as response:raw=response.read(262145)
            if len(raw)>262144:raise ValueError('gateway response too large')
            return json.loads(raw)['result']
        except HTTPError as error:
            if error.code in {401,403}:raise GatewayDenied('gateway access denied: check this agent and its access to the source on atmem.ai') from None
            raise RuntimeError('gateway request failed; verify access, subscription and source health') from None
        except Exception:raise RuntimeError('gateway request failed; verify access, subscription and source health') from None
    def list(self):return self.request({'operation':'list'})
    def query(self,source_id,operation,text):return self.request({'source_id':source_id,'operation':operation,'text':text})


class LocalGatewayClient:
    """The gateway inside the agent's own MCP process, for a source this computer can reach."""
    def __init__(self,config,credential_file):self.config=config;self.credential_file=credential_file;self.receipt_binding={}
    def _bound(self):
        from atmem.gateway.registry import SourceRegistry
        from atmem.gateway.service import SourceGateway
        client,self.receipt_binding=load_connection(self.credential_file)
        return BoundGatewayClient(SourceGateway(SourceRegistry(self.config),api_base=client.api_base),client.token)
    def list(self):return self._bound().list()
    def query(self,source_id,operation,text):
        bound=self._bound()
        try:return bound.query(source_id,operation,text)
        finally:self.receipt_binding=bound.receipt_binding or self.receipt_binding


class BoundGatewayClient:
    def __init__(self,gateway,token):self.gateway=gateway;self.token=token;self.receipt_binding={}
    def list(self):return self.gateway.list(self.token)
    def query(self,source_id,operation,text):
        self.receipt_binding = {}
        return self.gateway.query(self.token,source_id,operation,text,receipt_context=self.receipt_binding)


def server(gateway,host='127.0.0.1',port=8766):
    class Handler(BaseHTTPRequestHandler):
        protocol_version='HTTP/1.1'
        def log_message(self,*args):pass # no query, bearer or content logs
        def send_json(self,status,value):
            raw=json.dumps(value,ensure_ascii=False,default=str).encode('utf-8')
            self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(raw)));self.send_header('Connection','close');
            if status==405:self.send_header('Allow','POST')
            self.end_headers();self.wfile.write(raw);self.close_connection=True
        def do_GET(self):self.send_json(405 if self.path in {'/mcp','/query'} else 404,{'error':'method_not_allowed'})
        do_DELETE=do_GET
        def do_POST(self):
            try:
                if self.headers.get('Origin'):return self.send_json(403,{'error':'browser_origin_not_allowed'})
                if self.path not in {'/query','/mcp'}:return self.send_json(404,{'error':'not_found'})
                auth=self.headers.get('Authorization','')
                if not auth.startswith('Bearer atm_') or len(auth)>264:return self.send_json(401,{'error':'agent_key_required'})
                if self.headers.get('Transfer-Encoding') or not self.headers.get('Content-Type','').startswith('application/json'):return self.send_json(400,{'error':'json_required'})
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=16384:return self.send_json(413,{'error':'request_too_large'})
                self.connection.settimeout(15)
                value=json.loads(self.rfile.read(size));token=auth[7:]
                if not isinstance(value,dict):raise ValueError('object required')
                bound=BoundGatewayClient(gateway,token)
                if self.path=='/mcp':
                    # Authenticate even initialize/discovery. Only a scoped agent
                    # key for this gateway's workspace can discover tools.
                    gateway._client(token)
                    result=GatewayMCPServer(bound).handle(value)
                    if result is None:
                        self.send_response(202);self.send_header('Content-Length','0');self.send_header('Connection','close');self.end_headers();self.close_connection=True;return
                elif value=={'operation':'list'}:result={'result':bound.list()}
                elif set(value)=={'source_id','operation','text'}:result={'result':bound.query(value['source_id'],value['operation'],value['text'])}
                else:raise ValueError('invalid query fields')
                self.send_json(200,result)
            except PermissionError:self.send_json(403,{'error':'source_access_denied'})
            except (ValueError,TypeError):self.send_json(400,{'error':'invalid_request'})
            except Exception:self.send_json(503,{'error':'source_unavailable'})
    class BoundedServer(ThreadingHTTPServer):
        daemon_threads=True
        request_queue_size=16
        def __init__(self,*args,**kwargs):
            import threading
            self.slots=threading.BoundedSemaphore(16);super().__init__(*args,**kwargs)
        def get_request(self):
            connection,address=super().get_request();connection.settimeout(15);return connection,address
        def process_request(self,request,address):
            if not self.slots.acquire(False):request.close();return
            try:super().process_request(request,address)
            except BaseException:self.slots.release();raise
        def process_request_thread(self,request,address):
            try:super().process_request_thread(request,address)
            finally:self.slots.release()
    return BoundedServer((host,port),Handler)
