"""Bounded provider connections. Callers cannot supply URLs, SQL or namespaces."""
from __future__ import annotations
import json
import re
from pathlib import Path
import sqlite3
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from atmem.governance.client import NoRedirect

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
    if value['connector'] in {'http','atmem-remote'}:
        parsed=urlsplit(value.get('endpoint',''))
        if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname or not (parsed.scheme=='https' or (parsed.scheme=='http' and parsed.hostname in {'127.0.0.1','::1'})):
            raise ValueError('source endpoint must be HTTPS or explicit loopback HTTP')
    elif 'endpoint' in value:raise ValueError('only HTTP and remote AtMem connectors accept a custom endpoint')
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
    request=Request(url,data=json.dumps(body,ensure_ascii=False).encode('utf-8'),headers={'Content-Type':'application/json',**headers},method='POST')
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
    except Exception:
        # Provider errors can contain credentials, query content or internal URLs.
        raise RuntimeError('source request failed; inspect provider health privately; writes are not automatically retried') from None


def execute(config,operation,text,*,budget,transport=http_json):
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
                receipt=memory.remember(namespace,text,source_type='tool_output',actor='source-gateway')
                # A source write grant does not turn agent-generated material
                # into a trusted human statement or bypass native admission.
                result={'result':receipt,'status':'recorded_for_review' if not receipt.get('refused') else 'refused','requires_admission':True}
        finally:memory.close()
    else:
        secret=_credential(config)
        if kind=='mem0':
            if not secret:raise ValueError('Mem0 credential required')
            headers={'Authorization':'Token '+secret}
            if operation=='read':url='https://api.mem0.ai/v3/memories/search/';body={'query':text,'filters':{'user_id':namespace},'top_k':10}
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
    encoded=json.dumps(result,ensure_ascii=False,default=str).encode('utf-8')
    if len(encoded)>budget:raise ValueError('source result exceeds the authorized context budget; narrow your query')
    if kind in {'mem0','supermemory','http','atmem-remote','postgres'} and secret and secret in encoded.decode('utf-8'):
        raise ValueError('provider returned a credential; response withheld')
    return result
