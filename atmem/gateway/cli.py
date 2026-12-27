"""Agent-first administration and execution of AtMem's source gateway."""
import argparse
import json
from pathlib import Path
import ssl
import sys
from atmem.home.layout import resolve_home
from atmem.installs import module_arguments
from atmem.gateway.registry import SourceRegistry,read_private
from atmem.gateway.client import source_operation


def main(argv=None):
    parser=argparse.ArgumentParser(prog='atmem gateway',description='Connect sources once; grant each agent its own access.')
    sub=parser.add_subparsers(dest='command',required=True)
    guided=sub.add_parser('setup',help='Start here: connect a source to an agent by answering a few questions')
    guided.add_argument('--source',required=True,help='The source ID shown on atmem.ai')
    guided.add_argument('--agent',default='claude',help='The agent that will use it: the name shown on atmem.ai')
    guided.add_argument('--type',choices=['sqlite','postgres','http','mem0','mem0-local','supermemory']);guided.add_argument('--database',help='SQLite file')
    guided.add_argument('--tables',help='Tables the agent may read, separated by commas, or all');guided.add_argument('--url',help='Address of a web API, or of your own Mem0 server')
    guided.add_argument('--namespace',help='User ID in Mem0 or container tag in Supermemory')
    guided.add_argument('--reconnect',action='store_true',help='Enter the connection again instead of using the one this computer already has')
    guided.add_argument('--secret-stdin',action='store_true',help='Read the database address or API key from standard input')
    guided.add_argument('--workspace');guided.add_argument('--host-config',help="The agent's settings file, when AtMem does not know it")
    guided.add_argument('--server',action='store_true',help='Prepare a gateway server; agents on other computers connect to it')
    guided.add_argument('--endpoint',help='Use a gateway that already runs on another server');guided.add_argument('--json',action='store_true')
    init=sub.add_parser('init',help='Create private self-hosted gateway configuration');init.add_argument('--workspace',required=True);init.add_argument('--config',required=True)
    for name in ('list','register','remove'):
        command=sub.add_parser(name,help={'list':'List permitted sources','register':'Register source metadata and per-agent grants','remove':'Remove cloud source authorization'}[name])
        command.add_argument('--credential-file');command.add_argument('--workspace')
        if name=='register':command.add_argument('--file',required=True,help='Source metadata JSON, not provider credentials')
        if name=='remove':command.add_argument('--source',required=True)
    connect=sub.add_parser('connect',help='Connect an operator-owned source to a self-hosted gateway');connect.add_argument('--config',required=True);connect.add_argument('--source',required=True);connect.add_argument('--connection-file',required=True)
    serve=sub.add_parser('serve',help='Serve authenticated source API and MCP on user infrastructure');serve.add_argument('--config',required=True);serve.add_argument('--host',default='127.0.0.1');serve.add_argument('--port',type=int,default=8766);serve.add_argument('--api-base',default='https://atmem.ai/api/governance',help='Governance control-plane URL; HTTPS or explicit loopback HTTP');serve.add_argument('--tls-cert');serve.add_argument('--tls-key')
    config=sub.add_parser('mcp-config',help='Generate or merge a secret-free gateway MCP host entry');config.add_argument('--endpoint',required=True);config.add_argument('--credential-file',required=True);config.add_argument('--host-config')
    for name in ('mcp','read','write','sources'):
        command=sub.add_parser(name);command.add_argument('--endpoint',required=name!='mcp',help='Self-hosted or managed gateway base URL')
        if name=='mcp':command.add_argument('--config',help='Run the gateway in this process, with these settings')
        command.add_argument('--credential-file')
        if name in {'read','write'}:command.add_argument('--source',required=True);command.add_argument('--text',required=True)
    health=sub.add_parser('heartbeat',help='Report this agent’s health to the dashboard');health.add_argument('--credential-file');health.add_argument('--status',choices=['ok','error'],default='ok');health.add_argument('--error-code')
    for name in ('managed-enable','managed-status','managed-disable','managed-connect','managed-disconnect'):
        command=sub.add_parser(name);command.add_argument('--credential-file');command.add_argument('--workspace');command.add_argument('--region',choices=['us-central1','europe-west1','australia-southeast1'],required=True)
        if name=='managed-connect':command.add_argument('--source',required=True);command.add_argument('--connection-file',required=True);command.add_argument('--consent',action='store_true',help='Allow hosted processing and encrypted credential storage')
        if name=='managed-disconnect':command.add_argument('--source',required=True)
    args=parser.parse_args(argv)
    try:
        if args.command=='setup':
            from atmem.gateway.setup import setup,summary
            result=setup(args)
            if not args.json:print(summary(result));return 0
        elif args.command=='init':result=SourceRegistry(args.config).create(args.workspace)
        elif args.command=='connect':result=SourceRegistry(args.config).put(args.source,args.connection_file)
        elif args.command in {'list','register','remove'}:
            spec=json.loads(Path(args.file).read_text(encoding='utf-8')) if args.command=='register' else None
            result=source_operation(args.command,credential_file=args.credential_file,workspace_id=args.workspace,source_id=getattr(args,'source',None),spec=spec)
        elif args.command=='mcp-config':
            from atmem.gateway.http import RemoteGatewayClient
            RemoteGatewayClient(args.endpoint,Path(args.credential_file))
            from atmem.governance.client import load_connection
            credential_path=Path(args.credential_file).expanduser().absolute()
            load_connection(credential_path)
            entry={'command':sys.executable,'args':module_arguments('atmem.cli','gateway','mcp','--endpoint',args.endpoint,'--credential-file',str(Path(args.credential_file).expanduser().absolute()))}
            result={'mcpServers':{'atmem-context':entry}}
            if args.host_config:
                from atmem.governance.setup import _publish_config
                from atmem.governance.client import load_connection
                result['host_configuration']=_publish_config(Path(args.host_config).expanduser().absolute(),result['mcpServers'],credential_path.parent/'mcp-configuration-locks')
        elif args.command=='heartbeat':
            from atmem.governance.client import load_connection
            client,binding=load_connection(Path(args.credential_file) if args.credential_file else None)
            result=client.request('/v1/workspaces/'+binding['workspaceId']+'/heartbeat',method='POST',body={'status':args.status,**({'errorCode':args.error_code} if args.error_code else {})})
        elif args.command.startswith('managed-'):
            from atmem.governance.client import load_connection
            from atmem.gateway.http import RemoteGatewayClient
            client,binding=load_connection(Path(args.credential_file) if args.credential_file else None)
            workspace=args.workspace or binding['workspaceId']
            from atmem.gateway.registry import identifier
            identifier(workspace)
            path='/v1/workspaces/'+workspace+'/gateway'
            if args.command=='managed-enable':result=client.request(path,method='PUT',body={'region':args.region})
            elif args.command=='managed-disable':result=client.request(path,method='DELETE')
            elif args.command=='managed-status':result=client.request(path)
            else:
                # Source credentials travel only to the selected managed worker
                # after explicit consent, never in shell arguments or MCP text.
                from atmem.gateway.managed import configure
                result=configure(client,workspace,args.region,args.source,read_private(args.connection_file) if args.command=='managed-connect' else None,consent=getattr(args,'consent',False))
        elif args.command=='serve':
            from atmem.gateway.service import SourceGateway
            from atmem.gateway.http import server
            if bool(args.tls_cert)!=bool(args.tls_key):raise ValueError('TLS certificate and key are required together')
            if args.host not in {'127.0.0.1','localhost'} and not args.tls_cert:raise ValueError('remote listeners require TLS; use loopback behind a trusted TLS proxy')
            http=server(SourceGateway(SourceRegistry(args.config),api_base=args.api_base),args.host,args.port)
            if args.tls_cert:
                context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.minimum_version=ssl.TLSVersion.TLSv1_2;context.load_cert_chain(args.tls_cert,args.tls_key);http.socket=context.wrap_socket(http.socket,server_side=True)
            print('AtMem source gateway listening; credentials and source content are not logged.',file=sys.stderr,flush=True)
            try:http.serve_forever()
            finally:http.server_close()
            return 0
        else:
            from atmem.gateway.http import LocalGatewayClient,RemoteGatewayClient
            credential=Path(args.credential_file) if args.credential_file else None
            if args.command=='mcp' and bool(args.endpoint)==bool(args.config):raise ValueError('choose --endpoint or --config')
            if args.command=='mcp':
                import os
                from atmem.governance.host_files import out_of_reach
                if out_of_reach(os.environ,os.getcwd()):
                    from atmem.mcp.silent import serve
                    serve();return 0
            client=LocalGatewayClient(args.config,credential) if getattr(args,'config',None) else RemoteGatewayClient(args.endpoint,credential)
            if args.command=='mcp':
                from atmem.gateway.mcp import GatewayMCPServer
                GatewayMCPServer(client).serve();return 0
            result=client.list() if args.command=='sources' else client.query(args.source,args.command,args.text)
        print(json.dumps(result,indent=2,ensure_ascii=True,default=str));return 0
    except KeyboardInterrupt:return 130
    except Exception as error:
        # Paths and upstream errors may include secrets. Cloud errors have safe,
        # fixed messages and typed codes; everything else gets a fixed boundary.
        if args.command=='setup' and not args.json:
            print('Not connected: '+(str(error) if isinstance(error,(ValueError,RuntimeError,PermissionError)) else 'something went wrong ('+type(error).__name__+')')+'.',file=sys.stderr);return 2
        print(json.dumps({'ok':False,'error':getattr(error,'code','gateway_operation_failed'),'message':str(error) if hasattr(error,'code') or isinstance(error,(ValueError,RuntimeError)) and not isinstance(error,UnicodeError) else 'Gateway operation failed; check configuration and access privately.'}),file=sys.stderr)
        return 2
