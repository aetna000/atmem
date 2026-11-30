"""CLI and agent administration using explicit workspace-scoped delegation."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import secrets
import time

from .client import GovernanceClient, connection_path, load_connection, save_connection


def workspace_operation(operation: str, *, file: str | None = None, agent: str | None = None,
                        scopes: list[str] | None = None, permissions: list[str] | None = None,
                        expires_days: int = 30, out: str | None = None, key_id: str | None = None,
                        policy: dict | None = None, activate_memory: bool = False):
    if type(activate_memory) is not bool:
        raise ValueError("activate_memory must be a boolean")
    client, binding = load_connection()
    identity = client.identity()
    if identity['workspaceId'] != binding['workspaceId'] or identity['agentId'] != binding['agentId']:
        raise PermissionError('governance credential binding changed; log in again')
    path = '/v1/workspaces/' + identity['workspaceId']
    if operation == 'policy':
        if file and policy is not None:
            raise ValueError('provide policy JSON or a policy file, not both')
        if file or policy is not None:
            value = json.loads(Path(file).read_text()) if file else policy
            if not isinstance(value, dict):
                raise ValueError('policy file must contain a JSON object including expectedRevision')
            return client.request(path + '/policy', method='PUT', body=value)
        return client.policy(identity)
    if operation == 'keys':
        return client.request(path + '/keys')
    if operation == 'revoke-key':
        if not key_id or len(key_id) != 32 or any(c not in 'abcdef0123456789' for c in key_id):
            raise ValueError('a 32-character key ID is required')
        return client.request(path + '/keys/' + key_id, method='DELETE')
    if operation != 'create-key':
        raise ValueError('unsupported workspace operation')
    if not agent or not out or not 1 <= expires_days <= 90:
        raise ValueError('create-key requires --agent, --out and an expiry of 1–90 days')
    target = Path(out).expanduser().absolute()
    if target.resolve() == connection_path().resolve():
        raise ValueError('save delegated credentials separately from your active connection')
    wanted_scopes, wanted_permissions = sorted(set(scopes or [])), sorted(set(permissions or []))
    if target.exists():
        candidate, saved = load_connection(target)
        registration = json.loads(target.read_text()).get('registration')
        if (candidate.api_base != client.api_base or saved['workspaceId'] != identity['workspaceId'] or
            saved['agentId'] != agent or not isinstance(registration, dict) or
            bool(registration.get('activateMemory', False)) != activate_memory or
            registration.get('allowedScopes') != wanted_scopes or registration.get('permissions') != wanted_permissions):
            raise ValueError('output file belongs to a different registration; select a new path')
    else:
        secret = secrets.token_urlsafe(32)
        key_id = secrets.token_hex(16)
        candidate = GovernanceClient(client.api_base, 'atm_' + key_id + '.' + secret)
        expires = min(int(time.time() * 1000) + expires_days * 86400000, identity.get('expiresAt') or 2**53-1)
        registration = {'keyId':key_id, 'keyDigest':hashlib.sha256(secret.encode()).hexdigest(),
            'agentId':agent, 'allowedScopes':wanted_scopes, 'permissions':wanted_permissions, 'expiresAt':expires}
        if activate_memory:
            registration['activateMemory'] = True
        # Save before the network call. An uncertain response can be retried with
        # the same key/digest instead of losing a newly created server credential.
        save_connection(candidate, {'agentId':agent,'workspaceId':identity['workspaceId']}, target, registration=registration)
    result = client.request(path + '/keys', method='POST', body=registration)
    return {'registered':True, 'credential_file':str(target), 'key':result,
            'next_command': 'atmem connect --credential-file ' + str(target) + ' --scope <permitted-scope>'}
