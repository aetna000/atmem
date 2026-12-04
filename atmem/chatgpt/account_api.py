"""Browser dashboard API. Only a Firebase bearer token identifies the account."""
import re
import time

from google.auth import jwt
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2.id_token import verify_firebase_token
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from .auth import CODEX_CLIENT_ID
from .repository import AccountClosed, Conflict
from .service import Denied


def site_method(path):
    if path == "/api/sign-in" or path == "/api/account/memories/forget":
        return "POST"
    if path == "/api/account/memory":
        return "GET"
    if re.fullmatch(r"/api/account/actions/[^/]+", path):
        return "POST"
    if re.fullmatch(r"/api/account/apps/[^/]+", path):
        return "DELETE"
    return None


def preflight(request, method):
    allowed = {"content-type"} if request.url.path == "/api/sign-in" else {"content-type", "authorization"}
    headers = {h.strip().lower() for h in request.headers.get("access-control-request-headers", "").split(",") if h}
    if request.headers.get("access-control-request-method") != method or not headers <= allowed:
        return JSONResponse({"error": "origin_rejected"}, 403)
    return Response(status_code=204, headers={"Access-Control-Allow-Methods": method,
                    "Access-Control-Allow-Headers": ", ".join(sorted(allowed)), "Access-Control-Max-Age": "300"})


async def json_fields(request, *fields):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise Denied("invalid_request")
    try:
        data = await request.json()
    except (ValueError, RecursionError):
        raise Denied("invalid_request") from None
    if not isinstance(data, dict) or data.keys() != set(fields) or not all(isinstance(v, str) for v in data.values()):
        raise Denied("invalid_request")
    return data


def bearer_account(settings, authorization):
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not 1 <= len(token) <= 16384:
        raise Denied("invalid_token")
    try:
        header = jwt.decode_header(token)
        if settings.emulator:
            if header.get("alg") != "none" or not token.endswith("."):
                raise ValueError
            claims = jwt.decode(token, verify=False)
        else:
            if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str) or not header["kid"]:
                raise ValueError
            claims = verify_firebase_token(token, GoogleRequest(), audience=settings.project, clock_skew_in_seconds=10)
        uid = claims["sub"]
        now = time.time()
        if (claims["aud"] != settings.project or claims["iss"] != "https://securetoken.google.com/" + settings.project
                or not isinstance(uid, str) or not 1 <= len(uid) <= 128 or claims["iat"] > now + 10 or claims["exp"] <= now):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        raise Denied("invalid_token") from None
    if not settings.permits_account(uid):
        raise Denied("account_rejected")
    return uid


def app_view(public_id, grant):
    client = grant["client_id"]
    if client == CODEX_CLIENT_ID:
        name = "Codex"
    elif re.fullmatch(r"https://chatgpt\.com/oauth/(?:[A-Za-z0-9_-]+/)?client\.json", client):
        name = "ChatGPT"
    else:
        name = "Other app"
    return {"id": public_id, "name": name, "permissions": grant["scopes"],
            "connected_at": grant.get("connected_at"), "last_renewed_at": grant.get("renewed_at")}


def install_account_api(mcp, settings, repository, service):
    @mcp.custom_route("/api/account/memory", methods=["GET"])
    @mcp.custom_route("/api/account/actions/{action_id}", methods=["POST"])
    @mcp.custom_route("/api/account/memories/forget", methods=["POST"])
    @mcp.custom_route("/api/account/apps/{app_id}", methods=["DELETE"])
    async def account_api(request):
        try:
            account = await run_in_threadpool(bearer_account, settings, request.headers.get("authorization", ""))
            if not repository.claim_account_request(account):
                return JSONResponse({"error": "rate_limited"}, 429, headers={"Retry-After": "60"})
            if request.method == "GET":
                result = service.dashboard_memory(account)
                result["apps"] = [app_view(key, grant) for key, grant in repository.live_grants(account)]
            elif request.method == "DELETE":
                app_id = request.path_params["app_id"]
                if not re.fullmatch(r"[a-f0-9]{64}", app_id) or not repository.disconnect(account, app_id):
                    raise Denied("app_not_found")
                result = {"disconnected": True}
            elif "action_id" in request.path_params:
                action_id = request.path_params["action_id"]
                if not re.fullmatch(r"act_[a-f0-9]{32}", action_id):
                    raise Denied("action_not_available")
                data = await json_fields(request, "decision", "intent_sha256")
                if data["decision"] not in {"approve", "deny"} or not re.fullmatch(r"[a-f0-9]{64}", data["intent_sha256"]):
                    raise Denied("invalid_request")
                decision = service.approve(account, action_id, approve=data["decision"] == "approve",
                                           intent_sha256=data["intent_sha256"])
                result = {"state": decision["state"]}
            else:
                data = await json_fields(request, "scope", "record_id", "version")
                if not 1 <= len(data["record_id"]) <= 100 or not re.fullmatch(r"[a-f0-9]{64}", data["version"]):
                    raise Denied("invalid_request")
                result = service.dashboard_forget(account, **data)
            return JSONResponse(result)
        except AccountClosed:
            return JSONResponse({"error": "account_closed"}, 403)
        except Conflict:
            return JSONResponse({"error": "generation_conflict"}, 409)
        except Denied as error:
            code = str(error)
            status = {"invalid_token": 401, "account_rejected": 403, "invalid_scope": 400,
                      "invalid_request": 400, "scope_not_available": 404, "memory_not_available": 404,
                      "app_not_found": 404, "action_not_available": 404, "action_expired": 410,
                      "stale_version": 409, "action_not_pending": 409, "intent_changed": 409,
                      "stale_record_requires_new_approval": 409, "intent_integrity_failure": 409}.get(code)
            return JSONResponse({"error": code if status else "backend_unavailable"}, status or 503)
