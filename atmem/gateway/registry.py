"""Private, operator-owned source connections, separate from agent credentials."""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import tempfile
import atmem.private_paths as _private_paths
from atmem.private_paths import private_path, protect_private_path


def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',value):
        raise ValueError('invalid source identifier')
    return value


def read_private(path):
    path=Path(path).expanduser()
    if path.is_symlink() or not path.is_file() or not private_path(path):
        raise ValueError('connection must be a regular owner-only file')
    value=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value,dict):raise ValueError('connection must be an object')
    return value


class SourceRegistry:
    def __init__(self,path):self.path=Path(path).expanduser().absolute()
    def load(self):
        value=read_private(self.path)
        if set(value)!={'format','workspace_id','sources'} or value['format']!='atmem-source-connections-v1' or not re.fullmatch('[a-f0-9]{32}',value['workspace_id']) or not isinstance(value['sources'],dict):
            raise ValueError('invalid source connection registry')
        return value
    def create(self,workspace_id):
        if not re.fullmatch('[a-f0-9]{32}',workspace_id):raise ValueError('invalid workspace')
        self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        if self.path.parent.is_symlink():raise ValueError('registry directory cannot be a symlink')
        # Exclusive creation: never replace existing connections.
        with self.path.open('x',encoding='utf-8') as stream:
            protect_private_path(self.path)
            json.dump({'format':'atmem-source-connections-v1','workspace_id':workspace_id,'sources':{}},stream)
        return {'created':True,'workspace_id':workspace_id}
    def put(self,source,connection_file):
        from atmem.gateway.connectors import validate_connection
        identifier(source);connection=read_private(connection_file);validate_connection(connection)
        # Reuse AtMem's cross-process, cross-platform writer lock.
        from atmem.locking import ProcessFileLock
        with ProcessFileLock(self.path.with_suffix('.lock'),blocking=True):
            value=self.load();value['sources'][source]=connection
            fd,name=_private_paths.mkstemp(dir=self.path.parent,prefix='.source-')
            try:
                protect_private_path(Path(name))
                with os.fdopen(fd,'w',encoding='utf-8') as stream:
                    json.dump(value,stream);stream.flush();os.fsync(stream.fileno())
                os.replace(name,self.path)
            finally:Path(name).unlink(missing_ok=True)
        return {'configured':True,'source_id':source,'connector':connection['connector']}
