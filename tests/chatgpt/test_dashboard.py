"""Service-side dashboard and sign-in journeys against both Firebase emulators."""
import base64
import hashlib
import json
import re
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from .conftest import csrf
from .test_integration import age_control, browser_session_id, call, control_store, key, renew

SITE = "http://localhost:8801"


@pytest.fixture(scope="module")
def dashboard(cloud):
    original = cloud.config.read_text()
    cloud.config.write_text(json.dumps(json.loads(original) | {"site_origin": SITE, "access_policy": "registered"}))
    cloud.restart()
    try:
        yield cloud
    finally:
        cloud.config.write_text(original)
        cloud.restart()


def federated(cloud, provider):
    sub = secrets.token_hex(12)
    claims = {"sub": sub, "name": "Example " + sub}
    if provider == "google.com":
        claims["email"] = sub + "@example.invalid"
    auth = "http://" + cloud.env["FIREBASE_AUTH_EMULATOR_HOST"]
    response = httpx.post(auth + "/identitytoolkit.googleapis.com/v1/accounts:signInWithIdp",
                          params={"key": "emulator"}, json={"returnSecureToken": True, "requestUri": "http://localhost",
                          "postBody": urlencode({"providerId": provider, "id_token": json.dumps(claims)})})
    assert response.status_code == 200
    person = response.json()
    assert person["localId"] and person["refreshToken"]
    if provider == "twitter.com":
        assert not person.get("email")
    return person


def start(browser, cloud, kind="login", identifier=None):
    params = {"next": kind}
    if identifier:
        params["id"] = identifier
    response = browser.get(cloud.base + "/sign-in/start", params=params)
    assert response.status_code == 303
    url = response.headers["location"]
    prefix = SITE + "/connect-memory" + ("?fresh=1" if kind == "delete" else "") + "#"
    assert url.startswith(prefix) and re.fullmatch(r"[A-Za-z0-9_-]{43}", url[len(prefix):])
    return url[len(prefix):]


def exchange(cloud, person, state, origin=SITE):
    return httpx.post(cloud.base + "/api/sign-in", headers={"Origin": origin},
                      json={"refresh_token": person["refreshToken"], "state": state})


def receipt(cloud, person, state):
    response = exchange(cloud, person, state)
    assert response.status_code == 200
    url = response.json()["return_url"]
    assert re.fullmatch(re.escape(cloud.base) + r"/sign-in/return\?receipt=[A-Za-z0-9_-]{43}", url)
    assert "set-cookie" not in response.headers
    return url


@pytest.mark.parametrize("provider", ["google.com", "twitter.com"])
def test_federated_remembered_browser_and_one_time_exchange(dashboard, provider):
    cloud = dashboard
    person = federated(cloud, provider)
    with httpx.Client() as browser:
        state = start(browser, cloud)
        assert exchange(cloud, person, state, "https://other.invalid").status_code == 403
        url = receipt(cloud, person, state)
        replay = exchange(cloud, person, state)
        assert replay.status_code == 410 and replay.json()["error"] == "sign_in_expired"
        assert browser.get(url).headers["location"] == cloud.base + "/login"
        assert browser.get(url).status_code == 403
        label = person.get("email") or person["displayName"]
        age_control(cloud, "browser", browser_session_id(cloud, browser), 601)
        assert label in browser.get(cloud.base + "/login").text


def test_state_and_receipt_bind_different_browsers(dashboard):
    cloud = dashboard
    person = federated(cloud, "twitter.com")
    with httpx.Client() as attacker, httpx.Client() as victim:
        # An attacker's completed login URL sent to a victim cannot switch the victim's account.
        start(victim, cloud)
        url = receipt(cloud, person, start(attacker, cloud))
        assert victim.get(url).status_code == 403
        assert attacker.get(url).status_code == 403  # wrong-browser attempt consumed it
        # A victim tricked into authenticating at the site with an attacker's state
        # receives the unpredictable receipt. The attacker's cookie and state alone cannot redeem it.
        phished = start(attacker, cloud)
        victim_url = receipt(cloud, person, phished)
        assert attacker.get(cloud.base + "/sign-in/return", params={"receipt": phished}).status_code == 403
        assert exchange(cloud, person, phished).status_code == 410
        assert victim.get(victim_url).status_code == 403
        for browser in [attacker, victim]:
            assert "Continue with Google or X" in browser.get(cloud.base + "/login").text
        expired = start(victim, cloud)
        age_control(cloud, "handoff", expired, 901)
        assert exchange(cloud, person, expired).status_code == 410
        expired_url = receipt(cloud, person, start(victim, cloud))
        age_control(cloud, "handoff-receipt", parse_qs(urlsplit(expired_url).query)["receipt"][0], 121)
        assert victim.get(expired_url).status_code == 403
        for params in [{"next": "https://other.invalid"}, {"next": "connect", "id": phished},
                       {"next": "approve", "id": "//other.invalid"}, {"next": "login", "id": phished}]:
            assert victim.get(cloud.base + "/sign-in/start", params=params).status_code == 400


def test_federated_deletion_requires_fresh_auth_time_and_confirmation(dashboard):
    cloud = dashboard
    person = federated(cloud, "twitter.com")
    with httpx.Client() as browser:
        assert browser.get(receipt(cloud, person, start(browser, cloud))).status_code == 303
        delete = cloud.base + "/account/delete"
        form = browser.get(delete)
        assert browser.post(delete, headers={"Origin": cloud.base}, data={
            "csrf": csrf(form), "understood": "yes", "decision": "delete"}).status_code == 409
        old = receipt(cloud, person, start(browser, cloud, "delete"))
        proof_id = parse_qs(urlsplit(old).query)["receipt"][0]
        repo = control_store(cloud)
        proof = repo.get_control("handoff-receipt", proof_id)
        assert 0 <= time.time() - proof["auth_time"] < 300
        repo.put_control("handoff-receipt", proof_id, proof | {"auth_time": time.time() - 301})
        assert browser.get(old).status_code == 403
        assert "Confirm account deletion" not in browser.get(delete).text
        assert browser.get(receipt(cloud, person, start(browser, cloud, "delete"))).headers["location"] == delete
        confirm = browser.get(delete)
        assert person["displayName"] in confirm.text and "Confirm account deletion" in confirm.text
        result = browser.post(delete, headers={"Origin": cloud.base}, data={
            "csrf": csrf(confirm), "understood": "yes", "decision": "delete"})
        assert result.status_code == 200 and "Account deleted" in result.text
        assert api(cloud, person, "GET", "memory").status_code == 403


def api(cloud, person, method, path, **kwargs):
    headers = {"Origin": SITE, "Authorization": "Bearer " + person["idToken"]}
    return httpx.request(method, cloud.base + "/api/account/" + path, headers=headers, **kwargs)


def connect(browser, cloud, person):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = cloud.authorize_params(challenge=challenge)
    url = browser.get(cloud.base + "/authorize", params=params).headers["location"]
    state = start(browser, cloud, "connect", url.rsplit("/", 1)[1])
    assert browser.get(receipt(cloud, person, state)).headers["location"] == url
    form = browser.get(url)
    consent = browser.post(url, headers={"Origin": cloud.base}, data={"csrf": csrf(form), "decision": "approve"})
    code = parse_qs(urlsplit(consent.headers["location"]).query)["code"][0]
    tokens = httpx.post(cloud.base + "/token", data={"grant_type": "authorization_code", "code": code,
                        "client_id": params["client_id"], "redirect_uri": params["redirect_uri"],
                        "resource": params["resource"], "code_verifier": verifier})
    assert tokens.status_code == 200
    return tokens.json() | {"uid": person["localId"], "browser": browser}


def test_dashboard_reads_approves_forgets_and_disconnects(dashboard):
    cloud = dashboard
    person = federated(cloud, "twitter.com")
    other = federated(cloud, "google.com")
    repo = control_store(cloud)
    with httpx.Client() as browser:
        user = connect(browser, cloud, person)
        initial = api(cloud, person, "GET", "memory").json()
        assert not initial["exists"] and not initial["scopes"] and not initial["pending"]
        app, = initial["apps"]
        grant_id = repo.get_control("access", user["access_token"])["grant_id"]
        assert app["id"] != grant_id and grant_id not in json.dumps(initial)
        assert app["name"] == "Other app" and app["permissions"] == user["scope"].split()
        assert app["connected_at"] and app["last_renewed_at"] is None
        assert repo.load(user["uid"]).generation == 0
        proposed = call(cloud, user, "propose_memory", {"scope": "personal", "content": "I prefer jasmine tea.",
                        "idempotency_key": key()})["data"]
        generation = repo.load(user["uid"]).generation
        overview = api(cloud, person, "GET", "memory").json()
        assert overview["exists"] and repo.load(user["uid"]).generation == generation
        entry, = overview["pending"]
        assert entry["content"] == "I prefer jasmine tea." and entry["id"] == proposed["action_id"]
        assert browser.get(receipt(cloud, person, start(browser, cloud, "approve", entry["id"]))).headers[
            "location"] == proposed["approval_url"]
        action = "actions/" + entry["id"]
        decision = {"decision": "approve", "intent_sha256": entry["intent_sha256"]}
        assert api(cloud, other, "POST", action, json=decision).status_code == 404
        assert api(cloud, person, "POST", action, json=decision | {"intent_sha256": "0"*64}).status_code == 409
        assert api(cloud, person, "POST", action, json=decision).json() == {"state": "approved"}
        assert api(cloud, person, "GET", "memory").json()["scopes"][0]["count"] == 0
        assert call(cloud, user, "commit_memory_action", {"scope": "personal", "operation": "save",
                    "action_id": entry["id"]})["ok"]
        memory, = api(cloud, person, "GET", "memory").json()["scopes"][0]["memories"]
        forget = {"scope": "personal", "record_id": memory["id"], "version": memory["version"]}
        assert api(cloud, other, "POST", "memories/forget", json=forget).status_code == 404
        assert api(cloud, person, "POST", "memories/forget", json=forget | {"version": "0"*64}).status_code == 409
        result = api(cloud, person, "POST", "memories/forget", json=forget).json()
        assert result["forgotten"] and result["receipt"]["purged_record_ids"] == [memory["id"]]
        assert api(cloud, person, "GET", "memory").json()["scopes"][0]["memories"] == []
        from atmem.chatgpt.service import Service
        service = Service(repo.settings, repo)
        with service.household(user["uid"], read_only=True) as ctx:
            event = ctx["memory"].store.get_audit_event(result["receipt"]["subject_id"], result["receipt"]["audit_event_id"])
            assert event["actor"] == "atmem-dashboard"
        # A pre-dashboard grant gains its locator and scopes on normal renewal.
        from google.cloud import firestore
        repo._doc("grant", grant_id).update({"locator": firestore.DELETE_FIELD})
        renewed = renew(cloud, user["refresh_token"])
        assert renewed.status_code == 200 and api(cloud, person, "GET", "memory").json()["apps"][0]["last_renewed_at"]
        path = "apps/" + app["id"]
        assert api(cloud, other, "DELETE", path).status_code == 404
        for _ in range(2):
            assert api(cloud, person, "DELETE", path).json() == {"disconnected": True}
        assert api(cloud, person, "GET", "memory").json()["apps"] == []
        assert httpx.post(cloud.base + "/mcp", headers={"Authorization": "Bearer " + user["access_token"]}, json={}).status_code == 401
        assert renew(cloud, renewed.json()["refresh_token"]).status_code == 400


def test_api_origin_bearer_and_preflight(dashboard):
    cloud = dashboard
    person = federated(cloud, "google.com")
    url = cloud.base + "/api/account/memory"
    response = httpx.options(url, headers={"Origin": SITE, "Access-Control-Request-Method": "GET",
                                          "Access-Control-Request-Headers": "authorization"})
    assert response.status_code == 204 and response.headers["access-control-allow-origin"] == SITE
    assert "access-control-allow-credentials" not in response.headers
    for origin in ["https://other.invalid", SITE + ".other.invalid", cloud.base]:
        response = httpx.get(url, headers={"Origin": origin, "Authorization": "Bearer " + person["idToken"]})
        assert response.status_code == 403 and "access-control-allow-origin" not in response.headers
        assert response.headers["cache-control"] == "no-store"
    assert httpx.get(url, headers={"Origin": SITE}).status_code == 401
    assert httpx.post(cloud.base + "/logout", headers={"Origin": SITE}).status_code == 403
    assert httpx.get(url, headers={"Origin": SITE, "Cookie": "atmem_human=invalid"}).status_code == 403
    oversized = httpx.post(cloud.base + "/api/account/memories/forget", headers={"Origin": SITE},
                           content=(b"x" * 8192 for _ in range(5)))
    assert oversized.status_code == 400 and oversized.json()["error"] == "request_too_large"
    assert oversized.headers["cache-control"] == "no-store"
    header, body, _ = person["idToken"].split(".")
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    for changes in [{"aud": "demo-other"}, {"iss": "https://other.invalid"}, {"exp": 0}]:
        body = base64.urlsafe_b64encode(json.dumps(claims | changes).encode()).rstrip(b"=").decode()
        wrong = person | {"idToken": header + "." + body + "."}
        assert api(cloud, wrong, "GET", "memory").status_code == 401
    repo = control_store(cloud)
    quota = repo._doc("account-quota", person["localId"])
    quota.set({"window": int(time.time() // 60), "count": repo.settings.tool_requests_per_minute})
    limited = api(cloud, person, "GET", "memory")
    assert limited.status_code == 429 and limited.json()["error"] == "rate_limited"
    assert limited.headers["access-control-allow-origin"] == SITE


def test_changed_stored_intent_and_bounded_memory_list(dashboard):
    from atmem.chatgpt.service import Service, digest

    cloud = dashboard
    person = federated(cloud, "google.com")
    repo = control_store(cloud)
    service = Service(repo.settings, repo)
    with httpx.Client() as browser:
        user = connect(browser, cloud, person)
        action = call(cloud, user, "propose_memory", {"scope": "personal", "content": "My tea is mint.",
                      "idempotency_key": key()})["data"]["action_id"]
        original, = api(cloud, person, "GET", "memory").json()["pending"]
        with service.household(user["uid"]) as ctx:
            db = ctx["connection"]
            intent = json.loads(db.execute("SELECT payload FROM chatgpt_actions WHERE id=?", (action,)).fetchone()[0])
            intent["content"] = "My tea is lemon."
            db.execute("UPDATE chatgpt_actions SET payload=?,intent_hash=? WHERE id=?",
                       (json.dumps(intent), digest(intent), action))
            subject = service._subject(db, user["uid"], "personal")
            store = ctx["memory"].store
            with store.transaction():
                for i in range(201):
                    store.insert_record(subject_id=subject, content=str(i), source_type="user_message",
                                        trust_tier="user", source_session_id=None, source_turn_id=None,
                                        episode_id=None, confidence=None, scope="personal")
            newest = [row["id"] for row in reversed(store.list_records(subject))][:200]
        stale = {"decision": "approve", "intent_sha256": original["intent_sha256"]}
        response = api(cloud, person, "POST", "actions/" + action, json=stale)
        assert response.status_code == 409 and response.json()["error"] == "intent_changed"
        overview = api(cloud, person, "GET", "memory").json()
        scope, = overview["scopes"]
        assert scope["count"] == 201 and scope["truncated"] and [m["id"] for m in scope["memories"]] == newest
        updated, = overview["pending"]
        assert api(cloud, person, "POST", "actions/" + action, json={
            "decision": "deny", "intent_sha256": updated["intent_sha256"]}).json() == {"state": "cancelled"}


def test_production_verifier_with_local_signing_keys(monkeypatch):
    from types import SimpleNamespace
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from google.auth import crypt, jwt
    from atmem.chatgpt import account_api
    from atmem.chatgpt.service import Denied

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = private.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    keys = SimpleNamespace(status=200, data=json.dumps({"local": public.decode()}).encode())
    monkeypatch.setattr(account_api, "GoogleRequest", lambda: lambda url, method: keys)
    settings = SimpleNamespace(emulator=False, project="demo-test", permits_account=lambda uid: True)
    now = int(time.time())
    claims = {"sub": "local-user", "aud": settings.project, "iss": "https://securetoken.google.com/demo-test",
              "iat": now - 10, "exp": now + 60}

    def token(body, key=private):
        return "Bearer " + jwt.encode(crypt.RSASigner(key, key_id="local"), body).decode()

    assert account_api.bearer_account(settings, token(claims)) == claims["sub"]
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for invalid in [token(claims, other), token(claims | {"aud": "demo-other"}),
                    token(claims | {"iss": "https://other.invalid"}), token(claims | {"exp": now - 1})]:
        with pytest.raises(Denied, match="invalid_token"):
            account_api.bearer_account(settings, invalid)
    settings.emulator = True
    with pytest.raises(Denied, match="invalid_token"):
        account_api.bearer_account(settings, token(claims))
