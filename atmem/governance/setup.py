"""Key-to-agent setup using real governance APIs and separate management authority."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import atmem.private_paths as _private_paths

from atmem.home.layout import resolve_home
from atmem.installs import module_arguments, without_flags
from atmem.locking import ProcessFileLock
from atmem.private_paths import private_path, protect_private_path
from .client import GovernanceClient, load_connection, save_connection
from .connect import connect
from .host_files import FOLDER, host_targets, project_folder, merge_servers, merge_toml, remember_host, remember_folder, folder_entries
from .workspace import workspace_operation

@contextmanager
def _home(path: Path):
    before=os.environ.get('ATMEM_HOME')
    os.environ['ATMEM_HOME']=str(path)
    try:yield
    finally:
        if before is None:os.environ.pop('ATMEM_HOME',None)
        else:os.environ['ATMEM_HOME']=before

def _publish_config(target: Path, entries: dict, lock_root: Path, *, container: tuple = ('mcpServers',),
                    label: str | None = None, add: bool = False) -> dict:
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise ValueError('MCP configuration must be a regular file, not a link')
    target.parent.mkdir(parents=True,exist_ok=True)
    lock_root.mkdir(parents=True,exist_ok=True)
    lock=lock_root/(hashlib.sha256(str(target).encode()).hexdigest()+'.lock')
    with ProcessFileLock(lock):
        original=target.read_bytes() if target.exists() else None
        if original is not None and len(original)>1024*1024:
            raise ValueError('existing MCP configuration exceeds 1 MiB')
        def fallback(name,value):
            """Keep an unrelated server that already uses this name."""
            existing=servers.get(name)
            existing_env=existing.get('env') if isinstance(existing,dict) else None
            expected_env=value.get('env')
            existing_args=without_flags(existing.get('args')) if isinstance(existing,dict) else None
            expected_args=without_flags(value.get('args'))
            managed_same_home=(
                isinstance(existing_env,dict) and isinstance(expected_env,dict)
                and bool(expected_env.get('ATMEM_HOME'))
                and existing_env.get('ATMEM_HOME')==expected_env['ATMEM_HOME']
                and isinstance(existing_args,list) and isinstance(expected_args,list)
                and expected_args[:2]==['-m','atmem.cli']
                and existing_args[:3]==expected_args[:3]
                and (expected_args[2:3]==['mcp'] or
                     existing_args[2:4]==expected_args[2:4]==['workspace','mcp'])
            )
            managed_same_gateway=(
                isinstance(existing_args,list) and isinstance(expected_args,list)
                and existing_args[:4]==expected_args[:4]==['-m','atmem.cli','gateway','mcp']
                and len(existing_args)>=8 and len(expected_args)>=8
                and existing_args[-2:]==expected_args[-2:]
                and expected_args[-2]=='--credential-file'
            )
            if name not in servers or existing==value or managed_same_home or managed_same_gateway:return name
            selected=name+'-'+hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()[:8]
            if selected in servers and servers[selected]!=value:
                raise ValueError('MCP server name conflict; choose a separate host configuration')
            return selected
        if target.suffix=='.toml':
            encoded,names,replaced=merge_toml(original,entries,label=label,add=add)
        else:
            try:document=json.loads(original) if original is not None and original.strip() else {}
            except ValueError:raise ValueError(str(target)+' has comments or is not plain JSON, so AtMem did not change it. Remove the comments and run this again') from None
            if isinstance(document,dict) and ('api_key' in document or str(document.get('format','')).startswith('atmem-')):
                raise ValueError('MCP host configuration cannot be an AtMem credential file')
            servers=document
            for key in container:
                if not isinstance(servers,dict) or not isinstance(servers.get(key,{}),dict):
                    raise ValueError('MCP configuration must contain an object mcpServers')
                servers=servers.setdefault(key,{})
            names,replaced=merge_servers(servers,entries,label=label,add=add,fallback=fallback)
            encoded=(json.dumps(document,indent=2,ensure_ascii=False)+'\n').encode()
        if original==encoded:return {'path':str(target),'server_names':names,'changed':False,'replaced_workspaces':replaced}
        fd,temp=_private_paths.mkstemp(prefix='.atmem-mcp-',dir=target.parent)
        try:
            protect_private_path(Path(temp))
            with os.fdopen(fd,'wb') as stream:
                stream.write(encoded);stream.flush();os.fsync(stream.fileno())
            # Also detect writers that do not use AtMem's process lock.
            current=target.read_bytes() if target.exists() else None
            if current!=original:raise RuntimeError('host configuration changed concurrently; retry setup')
            os.replace(temp,target)
        finally:Path(temp).unlink(missing_ok=True)
        return {'path':str(target),'server_names':names,'changed':True,'replaced_workspaces':replaced}

def _publish_all(targets: list, entries: dict, lock_root: Path, *, label: str | None, add: bool) -> dict:
    """Write every settings file the app reads. The first is the one reported."""
    from atmem.governance.host_files import host_entry
    results=[_publish_config(path,{name:host_entry(entry,path,container) for name,entry in entries.items()},lock_root,
                             container=container,label=label,add=add) for path,container in targets]
    return {**results[0],'also':[item['path'] for item in results[1:]],'changed':any(item['changed'] for item in results)}

def _publish_inside(published: dict, agent: str, project: str | None, host_config: str | None, entry: dict, lock_root: Path, server: str='atmem') -> dict:
    """Make a one-folder setup work in the folders inside it too. A problem here never undoes the setup."""
    from atmem.governance.host_files import ONLY_INSIDE,inside_target,project_folder,reaches_inside
    if project is None or host_config is not None:return published
    folder=project_folder(project);second=inside_target(agent,folder,server)
    if second is None:return {**published,'inside':reaches_inside(agent,folder)}
    name,path,container=second
    try:
        done=_publish_all([(path,container)],{name:{**entry,'env':{**entry['env'],ONLY_INSIDE:str(folder)}}},lock_root,label=None,add=True)
    except (OSError,ValueError,RuntimeError) as error:return {**published,'inside':False,'inside_problem':str(error)}
    return {**published,'inside':True,'inside_server':name,'also':[*published['also'],done['path']] if done['path']!=published['path'] else published['also'],
            'changed':published['changed'] or done['changed']}

def _verify_mcp(entry: dict, tool: str) -> dict:
    requests=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'atmem-setup-verifier','version':'1'}}},
              {'jsonrpc':'2.0','method':'notifications/initialized'},
              {'jsonrpc':'2.0','id':2,'method':'tools/list'}]
    if tool=='memory_capabilities':requests.append({'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':tool,'arguments':{}}})
    child=subprocess.run([entry['command'],*entry['args']],input=('\n'.join(json.dumps(r) for r in requests)+'\n').encode(),capture_output=True,timeout=45,env={**os.environ,**entry.get('env',{}),FOLDER:str(Path.cwd().resolve())}) # Checked here even if this folder has another workspace.
    if child.returncode:raise RuntimeError('MCP verification failed; credentials and request bodies were not logged')
    try:replies=[json.loads(line) for line in child.stdout.decode('utf-8').splitlines()]
    except (ValueError,UnicodeError):raise RuntimeError('MCP server produced invalid protocol output') from None
    byid={r.get('id'):r for r in replies if isinstance(r,dict)}
    initialization=byid.get(1,{}).get('result',{})
    expected_server={'memory_capabilities':'atmem','context_sources':'atmem-context'}.get(tool,'atmem-administration')
    if initialization.get('serverInfo',{}).get('name')!=expected_server:raise RuntimeError('MCP initialization did not confirm the expected server')
    tools=byid.get(2,{}).get('result',{}).get('tools',[])
    if tool not in {t.get('name') for t in tools}:raise RuntimeError('required MCP tool is not available')
    if tool=='memory_capabilities' and (3 not in byid or 'error' in byid.get(3,{}) or byid.get(3,{}).get('result',{}).get('isError') is not False or not byid.get(3,{}).get('result',{}).get('content')):raise RuntimeError('native memory capability verification failed')
    return {'initialized':True,'server':expected_server,'required_tool':tool,'tool_count':len(tools)}

def _encrypt(db: str) -> dict:
    """Encrypt this workspace's memory file. A readable file from an older AtMem is converted in place."""
    from atmem.core.keys import ensure_new_household_encrypted,key_status,migrate_plaintext_household,sqlcipher_runtime_status
    from atmem.core.storage import HouseholdPolicy
    if not sqlcipher_runtime_status()['available']:return {'encrypted':False,'reason':'the sqlcipher3 package is not available on this system'}
    if not ensure_new_household_encrypted(db):
        try:migrate_plaintext_household(db)
        except (RuntimeError,ValueError,OSError) as error:
            if HouseholdPolicy.load(db).state!='plaintext':raise
            busy='another process' in str(error)
            return {'encrypted':False,'reason':'an open agent is using it. Close every agent, then run this command again' if busy else str(error)}
    return {'encrypted':True,'key_path':key_status(db)['key_path']}

def _run_setup(*,token: str | None=None,credential_file: str | None=None,api_base: str='https://atmem.ai/api/governance',
          agent: str='coding-agent',scope: str='project:shared',workspace_id: str | None=None,
          new_workspace: str | None=None,database: str | None=None,host_config: str | None=None,project: str | None=None,add_workspace: bool=False,lookup: bool=True,name: str | None=None,_progress: dict | None=None,progress_callback=None) -> dict:
    _progress={} if _progress is None else _progress
    def stage(phase,**fields):
        _progress.update(phase=phase,**fields)
        if progress_callback:progress_callback(phase)
    stage('authenticate',agent=agent,scope=scope)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',agent):raise ValueError('choose a valid agent identity')
    if name is not None and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',name):raise ValueError('choose a valid --name: letters, digits, dots, hyphens and underscores, without spaces')
    targets=host_targets(agent,host_config,project)
    host_target_path,container=targets[0] if targets else (None,('mcpServers',))
    if not scope or len(scope)>128 or any(ord(c)<32 for c in scope):raise ValueError('choose a valid project scope')
    if credential_file:
        if token is not None:raise ValueError('choose a credential file or key, not both')
        client,_=load_connection(Path(credential_file).expanduser())
    else:
        if not token:raise ValueError('provide a setup key using the private prompt, secret environment, stdin or credential file')
        client=GovernanceClient(api_base,token)
    identity=client.identity();entitlements=client.request('/v1/entitlements');manager='workspaces:manage' in identity.get('permissions',[])
    if new_workspace and workspace_id:raise ValueError('choose an existing workspace or create one, not both')
    if new_workspace and not manager:raise PermissionError('workspace creation requires an account setup key')
    base=resolve_home();_progress['home']=str(base);base.mkdir(parents=True,exist_ok=True);protect_private_path(base)
    selected=workspace_id or identity['workspaceId']
    management=None
    if manager:
        key_id=identity.get('keyId','')
        if not re.fullmatch(r'[a-f0-9]{32}',key_id):raise ValueError('invalid management key binding')
        management=base/'management'/key_id/'connection.json'
        if management.exists():
            old,binding=load_connection(management)
            if old.token!=client.token or binding['workspaceId']!=identity['workspaceId']:raise PermissionError('management credential binding changed')
        save_connection(client,identity,management)
        stage('select_workspace',management_credential_file=str(management),workspace_id=selected)
        if new_workspace:
            request_id=hashlib.sha256(('setup-workspace:'+new_workspace+':'+agent+':'+str(base)).encode()).hexdigest()
            created=workspace_operation('create-workspace',name=new_workspace,request_id=request_id,credential_file=str(management));selected=created['id']
    if not re.fullmatch(r'[a-f0-9]{32}',selected):raise ValueError('invalid workspace ID')
    stage('configure_policy',workspace_id=selected)
    if name and not manager and name!=identity['agentId']:raise ValueError(f"this key belongs to {identity['agentId']}; use a setup key to choose another --name")
    selected_agent=(name or agent) if manager else identity['agentId']
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',selected_agent):raise ValueError('invalid authenticated agent identity')
    agent_component='agent-'+hashlib.sha256(selected_agent.encode()).hexdigest()[:24]
    project_home=base/'agents'/selected/agent_component
    project_home.mkdir(parents=True,exist_ok=True);protect_private_path(project_home)
    label=None
    if manager:
        details=client.request('/v1/workspaces/'+selected)
        label=details.get('name') if isinstance(details,dict) and isinstance(details.get('name'),str) else None
        for attempt in range(4):
            policy=workspace_operation('policy',workspace_id=selected,credential_file=str(management))
            if scope in policy.get('blockedScopes',[]):raise PermissionError('selected scope is blocked; choose an allowed project scope or explicitly update its policy through CLI/API')
            if scope in policy.get('sharedScopes',[]) and 'atmem' in policy.get('providerKinds',[]):break
            updated={k:policy[k] for k in ['allowedAgentIds','sharedScopes','blockedScopes','providerKinds','remoteContextAllowed','maxContextBytes']}
            updated['expectedRevision']=policy['revision'];updated['sharedScopes']=sorted(set([*updated['sharedScopes'],scope]));updated['providerKinds']=sorted(set([*updated['providerKinds'],'atmem']))
            try:workspace_operation('policy',workspace_id=selected,credential_file=str(management),policy=updated);break
            except RuntimeError as error:
                # Another computer connected to this workspace at the same moment: read its change and go on from there.
                if getattr(error,'status',None)!=409 or attempt==3:raise
        registration=project_home/'config'/'governance'/('registration-'+key_id+'.json')
        stage('enroll_project_agent')
        workspace_operation('create-key',workspace_id=selected,credential_file=str(management),agent=selected_agent,scopes=[scope],permissions=['policy:write','keys:manage'],activate_memory=True,out=str(registration))
        native_credential=str(registration)
    else:
        if selected!=identity['workspaceId']:raise PermissionError('this key is bound to another workspace')
        native_credential=credential_file
    db=str(Path(database).expanduser().absolute()) if database else str(base/'memory'/selected/'memories.db')
    _progress['database']=db
    target=host_target_path or base/'mcp'/selected/(agent_component+'.json')
    reserved=[Path(db),project_home/'config'/'governance'/'connection.json',Path(native_credential) if native_credential else project_home/'config'/'governance'/'project-registration.json']
    if management:reserved.append(management)
    if any(target.resolve()==path.resolve() for path in reserved):raise ValueError('MCP configuration must be separate from credentials and memory storage')
    Path(db).parent.mkdir(parents=True,exist_ok=True)
    stage('encrypt_memory')
    encryption=_encrypt(db)
    stage('connect_memory')
    with _home(project_home):
        result=connect(scope=scope,token=None if native_credential else client.token,api_base=client.api_base,credential_file=native_credential,database=db)
    stage('verify_mcp',agent_home=str(project_home),mcp_config=str(target),workspace_credential_file=str(project_home/'config'/'governance'/'connection.json'))
    remember_host(project_home,agent)
    entries=result['mcp_config']['mcpServers']
    if label:entries['atmem']['env']['ATMEM_WORKSPACE_NAME']=''.join(c for c in label if c.isprintable())[:100]
    if management:
        entries['atmem-admin']={'command':sys.executable,'args':module_arguments('atmem.cli','workspace','mcp','--credential-file',str(management)),'env':{'ATMEM_HOME':str(project_home)}}
    stage('verify_memory_mcp')
    checks={'memory':_verify_mcp(entries['atmem'],'memory_capabilities')}
    if management:
        stage('verify_administration_mcp')
        checks['administration']=_verify_mcp(entries['atmem-admin'],'governance_workspace')
    stage('publish_host_configuration')
    entries=folder_entries(agent,project,host_config,entries);memory_entry=next(iter(entries.values()))
    published=_publish_all(targets or [(target,container)],entries,base/'locks'/'mcp-configuration',label=label,add=add_workspace)
    if project:remember_folder(base,agent,project,project_home,published['path'],alone=not add_workspace)
    published=_publish_inside(published,agent,project,host_config,memory_entry,base/'locks'/'mcp-configuration')
    kept=None
    if scope=='project:shared':
        # When the workspace's memory is also on atmem.ai, a new computer starts with all of it.
        from atmem.hosted import sync_file
        try:
            workspace_client,binding=load_connection(project_home/'config'/'governance'/'connection.json')
            if workspace_client.policy(binding).get('hostedMemory'):
                stage('copy_memory');kept=sync_file(Path(db),project_home/'config'/'governance'/'connection.json')
        except (OSError,ValueError,RuntimeError) as error:kept={'enabled':True,'error':str(error)}
    from atmem.prompt_hook import install
    looked=install(host_target_path,base,enabled=lookup)
    stage('complete')
    return {'ready':True,'workspace_id':selected,'workspace_name':label,'project':str(project_folder(project)) if project else None,'agent_id':selected_agent,'scope':scope,
            'runtime_version':version('atmem'),'runtime_python':sys.executable,'mcp_entries':dict(zip(published['server_names'],entries.values())),
            'memory_location':'user','database':db,'encryption':encryption,'hosted':kept,'lookup':looked,'agent_home':str(project_home),'mcp_config':str(target),
            'host_configuration':published,'add_by_hand':None if targets else entries,'verification':checks,'management_credential_file':str(management) if management else None,
            'next_steps':['Use the generated MCP entries in your host; reload MCP if your host requires it.','Use CLI/API immediately and MCP after the host loads its configuration.','Discover context providers with atmem provider capabilities --json.'],
            'billing_access':False,'entitlements':entitlements}


def setup(**kwargs) -> dict:
    progress={}
    try:
        return _run_setup(**kwargs,_progress=progress)
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as error:
        error.setup_progress=progress
        raise


_HOST_NAMES={'cowork':'Claude Cowork','claude-desktop':'Claude Cowork','grok':'Grok','claude':'Claude Code','claude-code':'Claude Code','cursor':'Cursor','codex':'Codex','gemini':'Gemini CLI',
             'copilot':'GitHub Copilot','vscode':'GitHub Copilot','antigravity':'Antigravity','agy':'Antigravity','windsurf':'Windsurf'}


def host_name(agent: str | None, host_config: str | None) -> str:
    """A readable name for the agent host, from --agent or the config file path."""
    for hint in (agent or '', Path(host_config).name if host_config else '', str(host_config or '')):
        lowered=hint.lower()
        for key,name in _HOST_NAMES.items():
            if key in lowered:return name
    return 'your agent'


def by_hand_lines(entries: dict, without: str) -> list[str]:
    """The servers to add, for an agent whose settings AtMem does not know. Entries never hold a key."""
    return [f'Add these to your agent’s MCP settings. {without} They contain no key:','',
            json.dumps({'mcpServers':entries},indent=2,ensure_ascii=False)]


def describe_kept(kept: dict) -> str:
    from atmem.hosted import describe
    return describe(kept)


def summary(result: dict, *, agent: str | None = None, host_config: str | None = None) -> str:
    """Plain-language result of `atmem setup`; never includes keys or credentials."""
    host=host_name(agent,host_config)
    local=result.get('local')
    lines=['AtMem is connected'+(', without an account. Nothing is sent to atmem.ai.' if local else '.'),
           f"  Agent ID:   {result.get('agent_id','?')}  (the name the {'local' if local else 'atmem.ai'} dashboard shows)",
           f"  Workspace:  {(result['workspace_name']+' · ') if result.get('workspace_name') else ''}{result.get('workspace_id','?')}",
           f"  Used in:    {('only '+result['project']) if result.get('project') else 'every project on this computer'}",
           f"  Memory:     {result.get('database','?')}  ({'also kept on atmem.ai' if result.get('hosted') else 'stays on this computer'})"]
    kept=result.get('hosted')
    if kept:lines.append('  Shared:     '+('not yet: '+kept['error']+'. It is tried again each time an agent uses memory.' if kept.get('error') else describe_kept(kept)))
    encryption=result.get('encryption') or {}
    if encryption.get('encrypted'):lines.append(f"  Encrypted:  yes. Key: {encryption.get('key_path')} (back it up: without it the memory cannot be read)")
    elif encryption:lines.append(f"  Encrypted:  NO, {encryption.get('reason')}.")
    if 'lookup' in result:
        from atmem.prompt_hook import describe
        lines.append('  Looks up memory on each message: '+describe(result['lookup']))
    published=result.get('host_configuration') or {}
    by_hand=result.get('add_by_hand')
    if published.get('path') and not by_hand:
        state='updated' if published.get('changed') else 'already up to date'
        label=(host+' settings') if host!='your agent' else 'MCP settings'
        lines.append(f"  {label}: {published['path']} ({state})")
        lines+=[f"  {label}: {path} (updated)" for path in published.get('also',[])]
    elif result.get('mcp_config'):
        lines.append(f"  MCP settings to add: {result['mcp_config']}")
    if published.get('replaced_workspaces'):
        lines.append('  Replaced:   workspace '+', '.join(published['replaced_workspaces'])+'. Its memories are still on this computer. To use both, add --add-workspace.')
    restart=('Restart '+host) if host!='your agent' else 'Restart your agent'
    if by_hand:
        restart='Restart your agent once it has them'
    elif not published.get('path') and result.get('mcp_config'):
        restart='Add the AtMem server from that file to your agent’s MCP settings, then restart it'
    if result.get('project') and published.get('path'):
        restart=f"Close {host} and open it in this folder{', or in a folder inside it' if published.get('inside') else ''}: {result['project']}"
    if by_hand:
        lines+=['',*by_hand_lines(by_hand,'It has no memory until you do.')]
    lines+=['',
            *([f"{host} has this memory only there"+('.' if published.get('inside') else ', not in another folder or a folder inside it.'),
               'To have it in every folder, run the same command again without --project or --folder.',''] if result.get('project') and published.get('path') else []),
            f"Next: {restart}, then tell it something to remember, for example",
            '  "Remember that blue is my favourite colour."',
            'In a new chat, ask "What is my favourite colour?" It should answer from memory.',
            '',
            *(['See what your agents save and receive, and control them: atmem dashboard'] if local else []),
            'Full details: run the same command with --json.']
    from atmem.installs import describe as describe_other,other_copy_first
    other=other_copy_first()
    if other:lines+=['',describe_other(other)]
    return '\n'.join(lines)
