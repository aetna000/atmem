import json
from pathlib import Path
from unittest.mock import Mock
from datetime import datetime, timezone

import pytest

from atmem.delegated.config import DelegatedRegistration
from atmem.delegated.contracts import DelegatedBinding
from atmem.delegated.service import DelegatedContextService
from atmem.governance.guard import GovernanceGuard
from atmem.control.store import ControlStore
from atmem.delegated.validation import parse_and_verify_envelope

FIXTURES=Path(__file__).parents[2]/'docs/contracts/delegated-context-provider-v1'


def fixture():
    trust=json.loads((FIXTURES/'trust.json').read_text());trust.pop('fixture_key_only')
    registration=DelegatedRegistration(**trust,endpoint='http://127.0.0.1:8788/v1/delegated-context',
        timeout_ms=3000,max_context_bytes=262144,enabled=True,native_fallback_on_failure=True)
    binding=DelegatedBinding.from_dict(json.loads((FIXTURES/'inject.valid.json').read_text())['binding'])
    config=Mock();config.match.return_value=registration
    store=Mock();store.reserve_delegated_failure.return_value={'id':'reservation'};store.append_evidence.return_value={'id':'event'}
    return registration,binding,config,store


@pytest.mark.parametrize('denial',['scope','identity','egress','unavailable'])
def test_delegated_governance_denies_before_query_egress_without_native_fallback(monkeypatch,denial):
    registration,binding,config,store=fixture()
    guard=Mock(binding={'agentId':binding.agent_id,'workspaceId':binding.workspace_id},policy={'remoteContextAllowed':True})
    guard.check.return_value=512
    if denial=='scope':guard.check.side_effect=PermissionError('scope denied')
    if denial=='identity':guard.binding['agentId']='different-agent'
    if denial=='egress':guard.policy['remoteContextAllowed']=False
    if denial=='unavailable':monkeypatch.setattr(GovernanceGuard,'configured',Mock(side_effect=PermissionError('unavailable')))
    else:monkeypatch.setattr(GovernanceGuard,'configured',lambda:guard)
    transport=Mock()
    result=DelegatedContextService(config,transport=transport).prepare(query='private query',binding=binding,migration_id='migration',store=store)
    assert result['inject'] is False and result['native_fallback'] is False
    transport.assert_not_called();store.accept_delegated_context.assert_not_called()


def test_allowed_delegated_request_uses_governed_byte_limit_and_preserves_signed_validation(monkeypatch):
    registration,binding,config,store=fixture()
    guard=Mock(binding={'agentId':binding.agent_id,'workspaceId':binding.workspace_id},policy={'remoteContextAllowed':True})
    guard.check.return_value=512
    monkeypatch.setattr(GovernanceGuard,'configured',lambda:guard)
    transport=Mock(return_value=b'{}')
    result=DelegatedContextService(config,transport=transport).prepare(query='permitted query',binding=binding,migration_id='migration',store=store)
    guard.check.assert_called_once_with(binding.user_id,provider=registration.provider_id)
    assert transport.call_args.args[0].max_context_bytes==512
    assert result['inject'] is False and result['native_fallback'] is False
    store.accept_delegated_context.assert_not_called()


def test_unenrolled_delegated_provider_keeps_its_explicit_local_fallback(monkeypatch):
    _,binding,config,store=fixture();monkeypatch.setattr(GovernanceGuard,'configured',lambda:None)
    result=DelegatedContextService(config,transport=Mock(side_effect=OSError('provider offline'))).prepare(query='query',binding=binding,migration_id='migration',store=store)
    assert result['native_fallback'] is True


def test_governed_signed_context_delivers_through_real_authority_without_persisting_query(tmp_path,monkeypatch):
    registration,binding,config,_=fixture()
    guard=Mock(binding={'agentId':binding.agent_id,'workspaceId':binding.workspace_id},policy={'remoteContextAllowed':True})
    guard.check.return_value=512;monkeypatch.setattr(GovernanceGuard,'configured',lambda:guard)
    # Freeze only the clock for this published signed fixture; real signature,
    # binding, result digest, budget and canonical acceptance remain exercised.
    monkeypatch.setattr('atmem.delegated.service.parse_and_verify_envelope',
        lambda raw,**kwargs:parse_and_verify_envelope(raw,**kwargs,now=datetime(2026,9,1,12,1,tzinfo=timezone.utc)))
    raw=(FIXTURES/'inject.valid.json').read_bytes()
    store=ControlStore(tmp_path/'control.db');store.create_migration('migration','openclaw','subject')
    try:
        result=DelegatedContextService(config,transport=lambda *args,**kwargs:raw).prepare(
            query='private governed query',binding=binding,migration_id='migration',store=store)
        assert result['inject'] is True and result['context']=='Reviewed context 🧠\r\nKeep these bytes.'
        assert result['authorization_event_id'] and result['exposure_id']
        dump='\n'.join(store._conn.iterdump())
        assert 'private governed query' not in dump and result['context'] not in dump
    finally:store.close()
