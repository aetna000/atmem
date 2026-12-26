"""Bounded provider connections. Callers cannot supply URLs, SQL or namespaces."""
from __future__ import annotations
import json
import re
from pathlib import Path
import sqlite3
import time
from urllib.error import HTTPError
from urllib.parse import urlencode,urlsplit
from urllib.request import Request, build_opener
from atmem.governance.client import NoRedirect

class SourceRequestError(RuntimeError):
    """A failed provider request. The message is fixed; `reason` is a plain cause taken from the status alone."""
    def __init__(self,reason):
        super().__init__('source request failed; inspect provider health privately; writes are not automatically retried')
        self.reason=reason


def _reason(error):
    if isinstance(error,HTTPError):
        if error.code in {401,403}:return 'it refused the key'
        if error.code==404:return 'nothing answers at that address'
        if error.code in {400,422}:return 'it did not accept the request'
        if error.code==429:return 'it is limiting requests; wait a little and try again'
        return f'it answered with error {error.code}'
    if isinstance(error,TimeoutError) or isinstance(getattr(error,'reason',None),TimeoutError):return 'it did not answer in time'
    if isinstance(error,json.JSONDecodeError):return 'its answer was not JSON'
    if isinstance(error,OSError):return 'it could not be reached; check the address and that it is running'
    return 'its answer could not be used'


CONNECTORS={'http','mem0','supermemory','sqlite','postgres','atmem','atmem-remote'}


def validate_connection(value):
    if not isinstance(value,dict) or value.get('connector') not in CONNECTORS:
        raise ValueError('unsupported source connector')
    allowed={'connector','namespace','endpoint','credential_file','database','query','parameters','tables'}
    if set(value)-allowed:raise ValueError('unexpected source connection fields')
    namespace=value.get('namespace')
    if not isinstance(namespace,str) or not namespace or len(namespace)>128 or any(ord(c)<32 for c in namespace) or namespace=='*':
        raise ValueError('a fixed source namespace is required')
    if value['connector']=='supermemory' and not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',namespace):
        raise ValueError('invalid Supermemory container tag')
    if value['connector'] in {'http','atmem-remote'} or (value['connector']=='mem0' and 'endpoint' in value):
        parsed=urlsplit(value.get('endpoint',''))
        if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname or not (parsed.scheme=='https' or (parsed.scheme=='http' and parsed.hostname in {'127.0.0.1','::1'})):
            raise ValueError('source endpoint must be HTTPS or explicit loopback HTTP')
    elif 'endpoint' in value:raise ValueError('only HTTP, Mem0 and remote AtMem connectors accept a custom endpoint')
    if value['connector'] in {'sqlite','atmem'}:
        if not isinstance(value.get('database'),str) or not Path(value['database']).is_absolute():raise ValueError('absolute database path required')
    if 'tables' in value:
        from atmem.gateway.tables import validate_tables
        if value['connector'] not in {'sqlite','postgres'} or 'query' in value:raise ValueError('tables apply to a database without its own query')
        validate_tables(value['tables'])
    elif value['connector']=='postgres':raise ValueError('choose the PostgreSQL tables an agent may read')
    elif value['connector']=='sqlite':
        if not isinstance(value.get('query'),str) or not value['query'].lstrip().upper().startswith('SELECT '):raise ValueError('operator-owned SELECT query required')
        if value.get('parameters',[]) not in ([],['query']):raise ValueError('only the bound query parameter is supported')
    return value


def _credential(config):
    from atmem.gateway.registry import read_private
    value=read_private(config['credential_file']).get('api_key') if config.get('credential_file') else None
    if value is not None and (not isinstance(value,str) or not value or len(value)>4096 or not re.fullmatch(r'[!-~]+',value)):raise ValueError('invalid provider credential')
    return value


def http_json(url,body,headers):
    # No body means a plain GET.
    request=Request(url,headers=headers) if body is None else Request(url,data=json.dumps(body,ensure_ascii=False).encode('utf-8'),headers={'Content-Type':'application/json',**headers},method='POST')
    try:
        deadline=time.monotonic()+10
        with build_opener(NoRedirect).open(request,timeout=10) as response:
            chunks=[];size=0
            while True:
                remaining=deadline-time.monotonic()
                if remaining<=0:raise TimeoutError('provider deadline')
                sock=getattr(getattr(getattr(response,'fp',None),'raw',None),'_sock',None)
                if sock is not None:sock.settimeout(remaining)
                chunk=response.read1(min(8192,262145-size))
                if not chunk:break
                size+=len(chunk)
                if size>262144:raise ValueError('provider response exceeds 256 KiB')
                chunks.append(chunk)
            raw=b''.join(chunks)
        return json.loads(raw)
    except Exception as error:
        # Provider errors can contain credentials, query content or internal URLs.
        raise SourceRequestError(_reason(error)) from None


def _fit(result,budget):
    """Keep the best matches that fit. A long answer must not turn into no answer."""
    size=lambda:len(json.dumps(result,ensure_ascii=False,default=str).encode('utf-8'))
    if not isinstance(result,dict) or not isinstance(result.get('results'),list) or size()<=budget:return result
    rows=result['results'];result={**result,'results':list(rows),'more_results_left_out':True}
    while result['results'] and size()>budget:result['results'].pop()
    return result if result['results'] else {**result,'results':rows}


def _saved(outcome):
    """What happened to a memory, in words an agent can pass on."""
    if outcome['results']:
        status='updated' if any(row.get('event')=='UPDATE' for row in outcome['results']) else 'saved'
        if all(row.get('status')=='quarantined' for row in outcome['results']):status='held'
        return {'status':status,'memories':[{'id':row['id'],'memory':row['memory']} for row in outcome['results']]}
    skipped=outcome['skipped'][0] if outcome['skipped'] else {}
    if skipped.get('existing_ids'):return {'status':'already_saved','memories':[{'id':value} for value in skipped['existing_ids']]}
    return {'status':'not_saved','reason':skipped.get('reason','no_memorable_content')}


def check(config,*,transport=http_json):
    """Ask a new connection one harmless question before it is kept. Returns whether it holds anything for this ID."""
    try:
        result=execute(config,'read','What do you know?',budget=65536,transport=transport)
        rows=result.get('results') if isinstance(result,dict) else None
        if not isinstance(rows,list) or rows:return True
        # A search leaves out weak matches, so an empty one does not mean there is nothing. Ask for the list.
        namespace,secret=config['namespace'],_credential(config)
        if config['connector']=='mem0' and 'endpoint' in config:
            listed=transport(config['endpoint'].rstrip('/')+'/memories?'+urlencode({'user_id':namespace,'top_k':1}),None,{'X-API-Key':secret} if secret else {})
            return bool(listed.get('results'))
        if config['connector']=='supermemory':
            listed=transport('https://api.supermemory.ai/v3/documents/list',{'containerTags':[namespace],'limit':1},{'Authorization':'Bearer '+secret})
            return bool(listed.get('memories'))
        return False
    except SourceRequestError as error:raise ValueError(f"the source did not work: {error.reason}. Nothing was changed") from None


def execute(config,operation,text,*,budget,transport=http_json,agent=None):
    validate_connection(config)
    kind=config['connector'];namespace=config['namespace']
    if operation not in {'read','write'}:raise ValueError('invalid operation')
    if not isinstance(text,str) or not text.strip() or len(text.encode('utf-8'))>8192:raise ValueError('source input must be 1–8192 UTF-8 bytes')
    if 'tables' in config:
        if operation!='read':raise PermissionError('database writes are disabled')
        from atmem.gateway.tables import search
        secret=_credential(config)
        result=search(config,text,budget=budget,secret=secret)
    elif kind=='sqlite':
        if operation!='read':raise PermissionError('database writes are disabled')
        path=Path(config['database'])
        # Read-only connection + authorizer prohibits attached DBs, extension
        # loading, PRAGMA, writes and side-effecting SQL functions.
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3) as db:
            allowed={sqlite3.SQLITE_SELECT,sqlite3.SQLITE_READ,sqlite3.SQLITE_FUNCTION}
            def authorize(action,arg1,arg2,*_):
                if action not in allowed:return sqlite3.SQLITE_DENY
                if action==sqlite3.SQLITE_FUNCTION and str(arg2).lower() not in {'count','sum','avg','min','max','lower','upper','length','coalesce','like','substr','abs','round'}:return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            db.set_authorizer(authorize);until=time.monotonic()+3
            db.set_progress_handler(lambda:int(time.monotonic()>until),1000)
            cursor=db.execute(config['query'],{'query':text} if config.get('parameters') else {})
            result={'rows':[dict(zip([c[0] for c in cursor.description],row)) for row in cursor.fetchmany(101)]}
            if len(result['rows'])>100:raise ValueError('database query exceeds 100 rows; narrow the configured view')
    elif kind=='atmem':
        from atmem import Memory
        memory=Memory(config['database'],auto_vectors=False)
        try:
            if operation=='read':result={'results':memory.recall(namespace,text)}
            else:
                # The owner let this agent write here, so its save is the same as through its own AtMem
                # server: same rules, same poisoning checks, under its own name.
                result=_saved(memory.add(text,user_id=namespace,agent_id=agent,actor=agent or 'source-gateway',metadata={'source':'gateway'}))
        finally:memory.close()
    else:
        secret=_credential(config)
        if kind=='mem0':
            own=config.get('endpoint')
            if not secret and not own:raise ValueError('Mem0 credential required')
            headers={'X-API-Key':secret} if own and secret else {} if own else {'Authorization':'Token '+secret}
            if own:
                url=own.rstrip('/')+('/search' if operation=='read' else '/memories')
                body={'query':text,'filters':{'user_id':namespace},'top_k':10} if operation=='read' else {'messages':[{'role':'user','content':text}],'user_id':namespace,'infer':False}
            elif operation=='read':url='https://api.mem0.ai/v3/memories/search/';body={'query':text,'filters':{'user_id':namespace},'top_k':10}
            else:url='https://api.mem0.ai/v3/memories/add/';body={'messages':[{'role':'user','content':text}],'user_id':namespace,'infer':False}
        elif kind=='supermemory':
            if not secret:raise ValueError('Supermemory credential required')
            headers={'Authorization':'Bearer '+secret}
            if operation=='read':url='https://api.supermemory.ai/v4/search';body={'q':text,'containerTag':namespace,'limit':10}
            else:url='https://api.supermemory.ai/v4/memories';body={'containerTag':namespace,'memories':[{'content':text}]}
        elif kind=='atmem-remote':
            if not secret:raise ValueError('remote AtMem scoped credential required')
            url=config['endpoint'].rstrip('/')+'/query';headers={'Authorization':'Bearer '+secret};body={'source_id':namespace,'operation':operation,'text':text}
        else:
            url=config['endpoint'];headers={'Authorization':'Bearer '+secret} if secret else {}
            body={'format':'atmem-source-request-v1','operation':operation,'namespace':namespace,**({'query':text} if operation=='read' else {'text':text})}
        result=transport(url,body,headers)
    if operation=='read' and kind in {'mem0','supermemory','atmem'}:result=_fit(result,budget)
    encoded=json.dumps(result,ensure_ascii=False,default=str).encode('utf-8')
    if len(encoded)>budget:raise ValueError('source result exceeds the authorized context budget; narrow your query')
    if kind in {'mem0','supermemory','http','atmem-remote','postgres'} and secret and secret in encoded.decode('utf-8'):
        raise ValueError('provider returned a credential; response withheld')
    return result
