"""Shared source access; every data operation is authorized before provider I/O."""
import re
from atmem.governance.client import GovernanceClient
from .registry import identifier
from .connectors import execute


class SourceGateway:
    def __init__(self,registry,*,api_base='https://atmem.ai/api/governance',client_factory=GovernanceClient,executor=execute):
        self.registry=registry;self.api_base=api_base;self.client_factory=client_factory;self.executor=executor
    def _client(self,token):
        client=self.client_factory(self.api_base,token);identity=client.identity()
        workspace=self.registry.load()['workspace_id']
        if identity['workspaceId']!=workspace or 'workspaces:manage' in identity.get('permissions',[]):
            raise PermissionError('a scoped agent key for this gateway is required')
        return client,workspace
    def list(self,token):
        client,workspace=self._client(token)
        result=client.request('/v1/workspaces/'+workspace+'/sources')
        configured=self.registry.load()['sources']
        return [s for s in result if s['id'] in configured]
    def query(self,token,source_id,operation,text):
        identifier(source_id)
        client,workspace=self._client(token)
        grant=client.request('/v1/workspaces/'+workspace+'/sources/'+source_id+'/authorize',method='POST',body={'operation':operation})
        if not isinstance(grant,dict) or not re.fullmatch(r'[a-f0-9-]{36}',str(grant.get('authorizationId',''))):raise ValueError('source authorization receipt is missing')
        config=self.registry.load()['sources'].get(source_id)
        if config is None:raise ValueError('source connection is not configured on this gateway')
        # Source authorization is a separate mandatory permission from native
        # memory access. Never fall back to a direct provider on cloud failure.
        budget=grant.get('maxContextBytes')
        if type(budget) is not int or not 256<=budget<=65536:raise ValueError('invalid authorized context budget')
        receipt_path='/v1/workspaces/'+workspace+'/sources/'+source_id+'/receipts'
        try:result=self.executor(config,operation,text,budget=budget)
        except Exception:
            try:client.request(receipt_path,method='POST',body={'operation':operation,'status':'gateway_reported_error','authorizationId':grant.get('authorizationId')})
            except Exception:pass
            raise
        activity_reported=True
        try:client.request(receipt_path,method='POST',body={'operation':operation,'status':'gateway_reported_success','authorizationId':grant.get('authorizationId')})
        except Exception:activity_reported=False
        return {'source_id':source_id,'operation':operation,'scope':grant['scope'],'result':result,'activity_reported':activity_reported}
