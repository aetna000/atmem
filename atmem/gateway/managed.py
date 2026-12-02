"""Private credential handoff to an explicitly enabled paid regional gateway."""
import json
from urllib.request import Request,build_opener
from atmem.governance.client import NoRedirect
from atmem.gateway.registry import identifier


def configure(client,workspace,region,source,connection,*,consent=False):
    if region not in {'us-central1','europe-west1','australia-southeast1'}:raise ValueError('unsupported region')
    identifier(workspace);identifier(source)
    if connection is not None:
        if not consent:raise ValueError('explicit managed processing consent required')
        if connection.get('credential_file'):
            from atmem.gateway.registry import read_private
            connection={k:v for k,v in connection.items() if k!='credential_file'}|{'api_key':read_private(connection['credential_file'])['api_key']}
        if set(connection)-{'connector','endpoint','namespace','api_key'}:raise ValueError('unsupported managed connection fields')
    # The destination is fixed. A source connection file cannot choose where
    # its credentials are uploaded. Governance activation remains authoritative.
    url=f'https://atmem.ai/api/context/{region}/{workspace}/connections/{source}'
    req=Request(url,method='DELETE' if connection is None else 'PUT',data=None if connection is None else json.dumps({'connection':connection,'consent':True}).encode(),headers={'Authorization':'Bearer '+client.token,'Content-Type':'application/json'})
    try:
        with build_opener(NoRedirect).open(req,timeout=25) as response:raw=response.read(16385)
        if len(raw)>16384:raise ValueError('managed response too large')
        return json.loads(raw)['result']
    except Exception:raise RuntimeError('managed connection request failed; check paid status, region and gateway activation') from None
