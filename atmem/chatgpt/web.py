"""Minimal human sign-in/consent pages, not an application dashboard."""
from __future__ import annotations

from collections import defaultdict,deque
import html
import json
import secrets
from pathlib import Path
import re
import time
import httpx
from datetime import datetime,timezone
from urllib.parse import urlsplit, quote

from starlette.requests import Request
from starlette.responses import HTMLResponse,RedirectResponse,JSONResponse,PlainTextResponse
from starlette.middleware.base import BaseHTTPMiddleware

from .auth import CODEX_CLIENT_ID
from .account_api import install_account_api, json_fields, preflight, site_method
from .config import BROWSER_SESSION_SECONDS,BROWSER_RECHECK_SECONDS,LOGIN_WINDOW_SECONDS
from .service import Denied
from .repository import AccountClosed

ASSETS = Path(__file__).with_name('assets')
STYLE = (ASSETS / 'account.css').read_text()
WORDMARK = (ASSETS / 'wordmark.svg').read_text()
NATIVE_SCRIPT = (ASSETS / 'account.js').read_text()
WEB_CONSENT_SCRIPT = (ASSETS / 'web-consent.js').read_text()


def page(title,body,status=200,*,validated_callback=None,native=False,script=''):
    form_action = "'self'"
    if validated_callback:
        # Chromium checks form-action on the 303 redirect as well as the form's POST.
        # Only the OAuth consent page gets its SDK-validated callback destination.
        target = urlsplit(validated_callback)
        form_action += f" {target.scheme}://{target.netloc}{quote(target.path, safe='/%')}"
    script = NATIVE_SCRIPT if native else script
    script_nonce = secrets.token_urlsafe(24) if script else None
    script_tag = f'<script nonce="{script_nonce}">{script}</script>' if script else ''
    policy = f"default-src 'none'; style-src 'unsafe-inline'; form-action {form_action}; frame-ancestors 'none'; base-uri 'none'"
    if script_nonce:
        policy += f"; script-src 'nonce-{script_nonce}'"
    if native:
        policy += "; connect-src 'self'"
    safe_title = html.escape(title)
    response = HTMLResponse(f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{safe_title} · AtMem</title><style>{STYLE}</style></head>
<body><div class="shell"><main><div class="brand" role="img" aria-label="AtMem">{WORDMARK}</div>
<h1 tabindex="-1">{safe_title}</h1>{body}</main><footer><a href="https://atmem.ai/cloud/privacy/">Privacy</a>
<a href="https://atmem.ai/cloud/terms/">Terms</a><a href="https://atmem.ai/cloud/support/">Support</a><a href="/account/delete">Delete account</a></footer></div>{script_tag}</body></html>''', status_code=status)
    response.headers.update({"Cache-Control":"no-store", "Content-Security-Policy":policy, "Referrer-Policy":"same-origin", "X-Content-Type-Options":"nosniff"})
    return response


class BoundaryMiddleware(BaseHTTPMiddleware):
    def __init__(self,app,settings):
        super().__init__(app);self.settings=settings;self.buckets=defaultdict(deque)

    async def dispatch(self,request,call_next):
        method = site_method(request.url.path)
        origin = request.headers.get('origin')
        response = await self.checked(request, call_next, method, origin)
        response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        if method:
            response.headers['Vary'] = 'Origin'
            if request.headers.getlist('origin') == [self.settings.site_origin]:
                response.headers['Access-Control-Allow-Origin'] = origin
        return response

    async def checked(self, request, call_next, method, origin):
        # Ignore spoofable Forwarded/X-Forwarded-For for identity/security.
        if request.url.netloc != self.settings.issuer.split('://',1)[1]:
            return JSONResponse({"error":"invalid_host"},status_code=421)
        if method:
            if (request.headers.getlist('origin') != [self.settings.site_origin] or request.method not in {method, 'OPTIONS'}
                    or 'cookie' in request.headers):
                code = 'sign_in_rejected' if request.url.path == '/api/sign-in' else 'origin_rejected'
                return JSONResponse({'error': code}, 403)
        elif request.method in {'POST','DELETE','PUT','PATCH'} and origin and origin!=self.settings.issuer:
            return JSONResponse({"error":"origin_rejected"},status_code=403)
        account_email=request.method=='POST' and request.url.path in {'/register','/verify-email','/reset-password'}
        key=(request.client.host if request.client else 'unknown','account-email' if account_email else 'general')
        if key not in self.buckets and len(self.buckets)>=10000:
            return JSONResponse({"error":"rate_limited"},status_code=429,headers={"Retry-After":"60"})
        now=time.monotonic();bucket=self.buckets[key]
        while bucket and bucket[0]<=now-60:bucket.popleft()
        if len(bucket)>=(5 if account_email else self.settings.requests_per_minute):
            return JSONResponse({"error":"rate_limited"},status_code=429,headers={"Retry-After":"60"})
        bucket.append(now)
        try:
            if int(request.headers.get('content-length','0'))>32768:
                return self.too_large(request, method)
        except ValueError:
            return JSONResponse({"error":"invalid_content_length"},status_code=400)
        try:
            if method and request.method == 'OPTIONS':
                return preflight(request, method)
            response=await call_next(request)
        except Exception:
            return JSONResponse({"error":"backend_unavailable"},status_code=503,headers={"Cache-Control":"no-store"})
        if method and response.status_code == 413:
            return self.too_large(request, method)
        return response

    @staticmethod
    def too_large(request, method):
        if request.url.path == '/api/sign-in':
            return JSONResponse({'error': 'sign_in_rejected'}, 403)
        return JSONResponse({'error': 'request_too_large'}, 400 if method else 413)


def install_routes(mcp,settings,repository,provider,identity,service):
    from .team_tools import register
    register(mcp, settings, repository)
    install_account_api(mcp, settings, repository, service)
    def csrf_form(request):
        # Visiting recovery in another tab must not invalidate the sign-in form.
        token=request.session.setdefault('csrf',secrets.token_urlsafe(32))
        return '<input type="hidden" name="csrf" value="'+token+'">'

    def check_csrf(request,form):
        if request.headers.get('origin')!=settings.issuer or not secrets.compare_digest(str(form.get('csrf','')),str(request.session.get('csrf','missing'))):
            raise Denied('csrf_rejected')

    def remembered(request):
        session_id=request.session.get('human_session')
        saved=repository.get_control('browser',session_id) if session_id else None
        return saved if saved and settings.permits_account(saved['subject']) else None

    async def browser_session(request,form=None):
        """The signed-in person. Typed credentials always win over a saved session."""
        if form is None or ('email' not in form and 'password' not in form):
            saved=remembered(request)
            if saved is None:raise Denied('human_sign_in_required')
            if saved.get('checked_at',0)>time.time()-BROWSER_RECHECK_SECONDS:return saved
            session_id=request.session['human_session']
            try:identity_token=await identity.revalidate(saved['subject'],saved.get('identity'))
            except ValueError:
                repository.consume_control('browser',session_id)
                request.session.pop('human_session',None)
                raise Denied('human_sign_in_required') from None
            saved=saved|{'identity':identity_token,'checked_at':time.time()}
            repository.put_control('browser',session_id,saved)
            return saved
        person=await identity.sign_in(str(form.get('email','')),str(form.get('password','')))
        return save_browser(request, person)

    def save_browser(request, person):
        previous=request.session.get('human_session')
        if previous:repository.consume_control('browser',previous)
        session_id=secrets.token_urlsafe(32)
        saved={'subject':person['subject'],'email':person['email'],'identity':person['refresh_token'],
               'checked_at':time.time(),'expires_at':time.time()+BROWSER_SESSION_SECONDS}
        repository.put_control('browser',session_id,saved)
        request.session.clear()
        request.session['human_session']=session_id
        return saved

    async def browser_user(request,form=None):
        return (await browser_session(request,form))['subject']

    def credentials():
        return '<label>Email <input type="email" name="email" required autocomplete="username" maxlength="254"></label><label>Password <input type="password" name="password" required autocomplete="current-password" maxlength="256"></label>'

    def social_link(kind, identifier=''):
        suffix = '&amp;id=' + html.escape(quote(identifier, safe='')) if identifier else ''
        return f'<a class="social" href="/sign-in/start?next={kind}{suffix}">Continue with Google or X</a>'

    def deletion_proof(request, person, expires):
        proof_id = secrets.token_urlsafe(32)
        marker = repository._doc('account', person['subject']).get(timeout=5, retry=None)
        if marker.exists:
            proof_id = marker.to_dict()['deletion_id']
        repository.put_control('account-deletion', proof_id, {
            'subject': person['subject'], 'email': person['email'], 'id_token': person['id_token'], 'expires_at': expires})
        request.session['account_deletion'] = proof_id

    @mcp.custom_route('/sign-in/start', methods=['GET'])
    async def handoff_start(request):
        kind = request.query_params.get('next')
        identifier = request.query_params.get('id')
        if kind in {'login', 'delete'}:
            valid = identifier is None
        elif kind == 'approve':
            valid = re.fullmatch(r'act_[0-9a-f]{32}', identifier or '')
        elif kind == 'connect':
            valid = re.fullmatch(r'[A-Za-z0-9_-]{43}', identifier or '') and repository.get_control('authorize', identifier)
        else:
            valid = False
        if not valid:
            return page('Sign-in request unavailable', 'Open a fresh sign-in link.', 400)
        state = secrets.token_urlsafe(32)
        repository.put_control('handoff', state, {'next': kind, 'id': identifier,
                               'expires_at': time.time() + LOGIN_WINDOW_SECONDS})
        request.session['handoff'] = state
        fresh = '?fresh=1' if kind == 'delete' else ''
        return RedirectResponse(settings.site_origin + '/connect-memory' + fresh + '#' + state,
                                303, headers={'Referrer-Policy': 'no-referrer'})

    @mcp.custom_route('/api/sign-in', methods=['POST'])
    async def handoff_exchange(request):
        try:
            data = await json_fields(request, 'state', 'refresh_token')
            state, token = data['state'], data['refresh_token']
            if not re.fullmatch(r'[A-Za-z0-9_-]{43}', state) or not 1 <= len(token) <= 16384:
                raise Denied('invalid_request')
        except Denied:
            return JSONResponse({'error': 'sign_in_rejected'}, 403)
        pending = repository.get_control('handoff', state)
        if not pending:
            return JSONResponse({'error': 'sign_in_expired'}, 410)
        try:
            person = await identity.exchange_identity(token)
            if not repository.claim_account_request(person['subject']):
                return JSONResponse({'error': 'rate_limited'}, 429, headers={'Retry-After': '60'})
            if pending['next'] != 'delete':
                person.pop('id_token')
            receipt = secrets.token_urlsafe(32)
            saved = person | {'state': state, 'next': pending['next'], 'id': pending['id'], 'expires_at': time.time() + 120}
            if not repository.exchange_control('handoff', state, pending, person['subject'], 'handoff-receipt', receipt, saved):
                return JSONResponse({'error': 'sign_in_expired'}, 410)
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 429:
                return JSONResponse({'error': 'rate_limited'}, 429, headers={'Retry-After': '60'})
            raise
        except (ValueError, AccountClosed):
            return JSONResponse({'error': 'sign_in_rejected'}, 403)
        return JSONResponse({'return_url': settings.issuer + '/sign-in/return?receipt=' + receipt})

    @mcp.custom_route('/sign-in/return', methods=['GET'])
    async def handoff_return(request):
        receipt = request.query_params.get('receipt', '')
        try:
            person = repository.consume_control('handoff-receipt', receipt) if re.fullmatch(r'[A-Za-z0-9_-]{43}', receipt) else None
            if not person or not secrets.compare_digest(person['state'], request.session.get('handoff', '')):
                raise Denied('sign_in_rejected')
            kind = person['next']
            if kind == 'delete':
                previous = remembered(request)
                if (not 0 <= time.time() - person['auth_time'] < 300 or
                        (previous and previous['subject'] != person['subject'])):
                    raise Denied('fresh_sign_in_required')
            save_browser(request, person)
            if kind == 'delete':
                deletion_proof(request, person, person['auth_time'] + 300)
            path = {'login': '/login', 'delete': '/account/delete'}.get(kind)
            if path is None:
                path = '/' + kind + '/' + person['id']
            return RedirectResponse(settings.issuer + path, 303, headers={'Referrer-Policy': 'no-referrer'})
        except (Denied, AccountClosed):
            return page('Sign-in request unavailable', 'Start sign-in again in this browser.', 403)

    def account_links(nonce=''):
        suffix='?request='+nonce if nonce else ''
        login='/connect/'+nonce if nonce else '/login'
        return (f'<nav class="links" aria-label="Account help"><a href="{login}">Sign in</a>'
                f'<a href="/register{suffix}">Create account</a>'
                f'<a href="/reset-password{suffix}">Reset password</a>'
                f'<a href="/verify-email{suffix}">Resend verification</a></nav>')

    @mcp.custom_route('/',methods=['GET'])
    async def account_entry(request:Request):
        return RedirectResponse(settings.issuer+'/login',status_code=303)

    def signed_in_page(request,email):
        return page('Signed in to AtMem','<p>You are signed in as <strong>'+html.escape(email)+'</strong>. This browser stays signed in for 30 days.</p><p>Return to ChatGPT and connect AtMem to approve memory access. Signing in here does not grant an app access.</p><form method="post" action="/logout">'+csrf_form(request)+'<button>Sign out</button></form>')

    @mcp.custom_route('/login',methods=['GET','POST'])
    async def login(request:Request):
        if request.method=='GET' and 'switch' not in request.query_params:
            try:return signed_in_page(request,(await browser_session(request)).get('email',''))
            except (Denied,httpx.HTTPError):pass
        body='<p>Sign in to your AtMem Cloud account. To connect memory to ChatGPT, return to your chat and choose Connect or Reconnect.</p>'
        status=200
        if request.method=='POST':
            try:
                form=await request.form();check_csrf(request,form)
                person=await browser_session(request,form)
                request.session['csrf']=secrets.token_urlsafe(32)
                return signed_in_page(request,person['email'])
            except (ValueError,Denied) as error:
                status=403
                body='<p role="alert">'+('Verify your email before signing in. Use Resend verification below if needed.' if str(error)=='verify_email_before_connecting' else 'Sign-in failed. Check your email and password, or reset your password below.')+'</p>'
            except httpx.HTTPError:
                status=503;body='<p role="alert">Account sign-in is temporarily unavailable. Please try again.</p>'
        links=account_links() if settings.access_policy=='registered' else ''
        return page('Sign in to AtMem',body+social_link('login')+'<p class="or">or use your email</p><form method="post">'+csrf_form(request)+credentials()+'<button>Sign in</button></form>'+links,status)

    @mcp.custom_route('/logout',methods=['POST'])
    async def logout(request:Request):
        try:
            form=await request.form();check_csrf(request,form)
            session_id=request.session.get('human_session')
            if session_id:repository.consume_control('browser',session_id)
            request.session.clear()
            return page('Signed out','<p>You have signed out of this browser. Existing ChatGPT connections are separate; disconnect AtMem in ChatGPT to remove that connection.</p><p><a href="/login">Sign in</a></p>')
        except Denied:
            return page('Sign-out rejected','<p>Reload the sign-in page and try again.</p>',403)

    @mcp.custom_route('/account/delete',methods=['GET','POST'])
    async def delete_account(request:Request):
        """Fresh human authority only. No MCP tool exposes this operation."""
        proof_id=request.session.get('account_deletion')
        proof=repository.get_control('account-deletion',proof_id,deletion_retry=True) if proof_id else None
        if request.method=='GET':
            completed=request.session.get('deletion_receipt')
            if completed and completed.get('completed_at',0)>time.time()-LOGIN_WINDOW_SECONDS:
                return page('Account deletion receipt','<pre>'+html.escape(json.dumps(completed,indent=2))+'</pre>')
            if proof:
                receipt=repository.deletion_receipt(proof['subject'],proof_id)
                if receipt and receipt['firebase_account_deleted']:
                    return page('Account deletion receipt','<pre>'+html.escape(json.dumps(receipt,indent=2))+'</pre>')
                body='<p>Account: <strong>'+html.escape(proof.get('email',''))+'</strong></p><p>This deletes every personal and project memory in this AtMem Cloud account, including corrected versions, sources, audit data and pending actions. All plugin grants will be blocked immediately.</p><p>Your AtMem sign-in will also be deleted, including for the atmem.ai dashboard. If you have a paid plan, cancel it in the dashboard first. This does not delete your Google or ChatGPT account. Provider history, logs and ChatGPT copies are outside this deletion receipt. A non-content deletion fence remains to prevent resurrection.</p>'
                return page('Confirm account deletion',body+'<form method="post">'+csrf_form(request)+'<label><input type="checkbox" name="understood" value="yes" required> Delete my entire AtMem Cloud account and memory.</label><button name="decision" value="delete">Delete this entire account</button><button name="decision" value="cancel">Cancel</button></form>')
            return page('Delete AtMem Cloud account','<p>Sign in again to preview account-wide deletion. No data is deleted at this step.</p>'+social_link('delete')+'<p class="or">or use your email</p><form method="post">'+csrf_form(request)+credentials()+'<button name="decision" value="preview">Sign in and preview deletion</button></form>')
        try:
            form=await request.form();check_csrf(request,form)
            if form.get('decision')=='preview':
                identity_proof=await identity.authenticate(str(form.get('email','')),str(form.get('password','')),require_verified=False)
                current_id=request.session.get('human_session')
                current=repository.get_control('browser',current_id) if current_id else None
                if current and current['subject']!=identity_proof['subject']:raise Denied('wrong_account')
                deletion_proof(request, identity_proof, time.time()+300)
                return RedirectResponse(settings.issuer+'/account/delete',status_code=303)
            if not proof:raise Denied('fresh_deletion_preview_required')
            if form.get('decision')=='cancel':
                # Once fencing has begun, cancellation must not reopen access.
                repository.assert_active(proof['subject'])
                repository._doc('account-deletion',proof_id).delete()
                request.session.pop('account_deletion',None)
                return page('Deletion cancelled','No account data was deleted.')
            if form.get('decision')!='delete' or form.get('understood')!='yes':raise Denied('explicit_account_confirmation_required')
            receipt=repository.purge_account(proof['subject'],proof_id)
            if not receipt['firebase_account_deleted']:
                await identity.delete_account(proof['id_token'])
            receipt['firebase_account_deleted']=True;receipt['completed_at']=time.time()
            repository.update_deletion_receipt(proof['subject'],receipt)
            # This five-minute encrypted proof permits lost-response recovery;
            # TTL removes it. It cannot reopen the fenced account.
            request.session.clear();request.session['deletion_receipt']=receipt
            return page('Account deleted','<p>Active service storage and the Firebase account were deleted. Keep this receipt; provider history and ChatGPT copies are separate.</p><pre>'+html.escape(json.dumps(receipt,indent=2))+'</pre>')
        except (ValueError,Denied,AccountClosed):
            partial=repository.deletion_receipt(proof['subject'],proof_id) if proof else None
            details='<pre>'+html.escape(json.dumps(partial,indent=2))+'</pre>' if partial else ''
            return page('Deletion not completed','The request was rejected, expired or Firebase deletion is not confirmed. If confirmation already began, account access remains blocked. Retry the same confirmation while it is valid or contact support; no complete deletion is claimed.'+details+'<form method="post">'+csrf_form(request)+credentials()+'<button name="decision" value="preview">Sign in again to retry deletion</button></form>',409)

    @mcp.custom_route('/.well-known/openai-apps-challenge',methods=['GET'])
    async def domain_challenge(request):
        if settings.openai_domain_challenge is None:
            return PlainTextResponse('Not configured',status_code=404)
        return PlainTextResponse(settings.openai_domain_challenge,headers={'Cache-Control':'no-store'})

    @mcp.custom_route('/health',methods=['GET'])
    async def health(request):
        return JSONResponse({'status':'ready','service':'atmem-chatgpt','version':'0.1.0','engine':'2.3.12','mode':'emulator' if settings.emulator else 'cloud'})

    @mcp.custom_route('/connect/{nonce}',methods=['GET','POST'])
    async def connect(request:Request):
        nonce=request.path_params['nonce']
        pending=repository.get_control('authorize',nonce)
        if pending is None:
            return page('This sign-in request has ended',
                        '<p>Return to the chat that requested AtMem. Ask AtMem again and choose the sign-in or reconnect action to start a fresh request. You can still create or recover your account below.</p>'+account_links(), 400)
        native = pending['client_id'] == CODEX_CLIENT_ID
        if request.method=='GET':
            client = 'Codex' if native else 'your app'
            labels = {'memory:read':'Read saved memories', 'memory:write':'Propose saves and corrections',
                      'memory:delete':'Propose deletions'}
            permissions = ' · '.join(labels[scope] for scope in pending['params'].get('scopes') or ['memory:read'])
            links = ''
            if settings.access_policy == 'registered':
                links = (f'<nav class="links" aria-label="Account help"><a href="/register?request={nonce}">Create account</a>'
                         f'<a href="/reset-password?request={nonce}">Reset password</a>'
                         f'<a href="/verify-email?request={nonce}">Verify email</a></nav>')
            attribute = ' data-native' if native else ' data-web-consent'
            person = None
            if 'switch' not in request.query_params:
                try:person = await browser_session(request)
                except (Denied,httpx.HTTPError):pass
            if person:
                email = html.escape(person.get('email',''))
                body = (f'<section id="login"><p>Let {client} use your saved memories?</p>'
                        f'<p>Signed in as <strong>{email}</strong></p>'
                        f'<div class="scope">{permissions}<br>Each change needs your separate approval.</div>'
                        f'<form method="post"{attribute}>'+csrf_form(request)
                        +'<div class="controls"><button name="decision" value="approve">Allow</button>'
                        '<button name="decision" value="deny">Cancel</button></div></form>'
                        f'<nav class="links" aria-label="Account help"><a href="/connect/{nonce}?switch=1">Use a different account</a></nav></section>'
                        '<p id="feedback" role="alert"></p>')
                return page('Connect to AtMem',body,validated_callback=pending['params']['redirect_uri'],
                            native=native,script='' if native else WEB_CONSENT_SCRIPT)
            body = (f'<section id="login"><p>Sign in to use your saved memories in {client}.</p>'
                    f'<div class="scope">{permissions}<br>Each change needs your separate approval.</div>'
                    +social_link('connect',nonce)+f'<p class="or">or use your email</p><form method="post"{attribute}>'+csrf_form(request)+credentials()
                    +'<div class="controls"><button name="decision" value="approve">Sign in and allow</button>'
                    '<button name="decision" value="deny" formnovalidate>Cancel</button></div></form>'+links+'</section>'
                    '<p id="feedback" role="alert"></p>'
                    )
            return page('Connect to AtMem',body,validated_callback=pending['params']['redirect_uri'],
                        native=native,script='' if native else WEB_CONSENT_SCRIPT)
        try:
            form=await request.form();check_csrf(request,form)
            approved=form.get('decision')=='approve'
            person=await browser_session(request,form) if approved else {}
            account=person.get('subject','')
            enhanced = approved and native and request.headers.get('accept') == 'application/json'
            receipt = secrets.token_urlsafe(32) if enhanced else None
            callback = provider.finish_authorize(nonce,account,approved,identity=person.get('identity'),connection_receipt=receipt)
            if receipt:
                request.session['connection_receipt'] = receipt
                return JSONResponse({'callback':callback})
            if not native and 'text/html' in request.headers.get('accept',''):
                # Start a new navigation so the consent form's CSP does not
                # govern redirects made by the OAuth client's callback.
                link = html.escape(callback, quote=True)
                response = page('Return to your app',
                                f'<p><a data-oauth-callback href="{link}" rel="noreferrer">Continue to your app</a></p>',
                                script=WEB_CONSENT_SCRIPT)
                response.headers['Referrer-Policy'] = 'no-referrer'
                return response
            return RedirectResponse(callback,status_code=303)
        except (ValueError,Denied) as error:
            if str(error)=='verify_email_before_connecting':
                return page('Verify your email','<p>Verify your email address before connecting. Resend verification below, then return to sign in.</p>'+account_links(nonce),403)
            return page('Connection rejected','<p>Sign-in failed, consent expired or the request was invalid. Retry sign-in or recover your account below.</p>'+account_links(nonce),403)
        except httpx.HTTPError:
            return page('Sign-in temporarily unavailable','<p>Please try signing in again.</p>'+account_links(nonce),503)

    @mcp.custom_route('/connection/status/{receipt}',methods=['GET'])
    async def connection_status(request:Request):
        receipt = request.path_params['receipt']
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', receipt) or not secrets.compare_digest(request.session.get('connection_receipt',''),receipt):
            return JSONResponse({'error':'unknown_connection'},status_code=404)
        connected = bool(repository.get_control('connection-receipt',receipt))
        if connected:
            request.session['completed_connection'] = receipt
        return JSONResponse({'connected':connected})

    @mcp.custom_route('/connection/complete',methods=['GET'])
    async def connection_complete(request:Request):
        receipt = request.session.get('connection_receipt')
        if not receipt:
            return page('Connection unconfirmed','<p>Return to your chat to connect your AtMem account.</p>',400)
        if request.session.get('completed_connection') != receipt:
            return page('Connecting to Codex…',f'<p role="status" data-connection-status="/connection/status/{receipt}">'
                        'Waiting for Codex to finish signing in.</p>',native=True)
        return page('You’re connected','<div class="mark" aria-hidden="true">✓</div>'
                    '<p>Your AtMem account is connected to Codex.</p>'
                    '<div class="scope">Return to your chat to continue your request. You can close this tab.</div>')

    @mcp.custom_route('/register',methods=['GET','POST'])
    @mcp.custom_route('/verify-email',methods=['GET','POST'])
    @mcp.custom_route('/reset-password',methods=['GET','POST'])
    async def account_access(request:Request):
        nonce=request.query_params.get('request','')
        if settings.access_policy!='registered':
            return page('Registration unavailable','<p>This service currently accepts invited accounts only.</p><a href="/login">Sign in</a>',400)
        if 'request' in request.query_params and (not re.fullmatch(r'[A-Za-z0-9_-]{20,100}',nonce) or repository.get_control('authorize',nonce) is None):
            return page('This sign-in request has ended','<p>You can create or recover your account below, then start a fresh connection from ChatGPT.</p>'+account_links(),400)
        operation=request.url.path
        title={'/register':'Register for AtMem','/verify-email':'Resend verification','/reset-password':'Reset password'}[operation]
        if request.method=='GET':
            inputs=credentials() if operation!='/reset-password' else '<label>Email <input type="email" name="email" required autocomplete="username" maxlength="254"></label>'
            notice='<p>AtMem stores only memories you explicitly save. This is a cloud service: encrypted memory is held in Google Cloud, the operator holds the key, and requested results are sent to ChatGPT. Firebase manages account credentials. No conversations are automatically captured.</p>'
            if operation=='/register':
                inputs+='<p>Use a password of at least 12 characters.</p><label><input type="checkbox" name="understood" value="yes" required> I understand this cloud data flow and want to create an account.</label>'
            if operation=='/register':inputs=inputs.replace('autocomplete="current-password"','autocomplete="new-password"').replace('name="password" required','name="password" minlength="12" required')
            return page(title,notice+'<form method="post">'+csrf_form(request)+inputs+'<button>'+title+'</button></form>'+account_links(nonce))
        try:
            form=await request.form();check_csrf(request,form)
            email=str(form.get('email','')).strip();password=str(form.get('password',''))
            if not 3<=len(email)<=254:raise ValueError('invalid_email')
            if operation=='/register' and (form.get('understood')!='yes' or not 12<=len(password)<=256):raise ValueError('consent_or_password_required')
            if not repository.claim_email_slot(email):
                return page('Please wait','<p>Wait two minutes before requesting another account email.</p>'+account_links(nonce),429)
            if operation=='/register':await identity.register(email,password)
            elif operation=='/verify-email':await identity.resend_verification(email,password)
            else:await identity.reset_password(email)
            return page('Check your email','<p>If the account details are eligible, Firebase will send the requested email. Check your inbox and spam folder. Complete its steps, then sign in to connect. If linking expires, start again from ChatGPT.</p>'+account_links(nonce))
        except (ValueError,Denied):
            return page('Request rejected','<p>Check your email, password and cloud consent. Registration requires at least 12 password characters. No memory access was granted.</p>'+account_links(nonce),400)
        except httpx.HTTPError:
            return page('Account service temporarily unavailable','<p>Please try again. If you already created an account, use Resend verification.</p>'+account_links(nonce),503)

    @mcp.custom_route('/approve/{action_id}',methods=['GET','POST'])
    async def approve(request:Request):
        action_id=request.path_params['action_id']
        if request.method=='GET':
            try:
                account=await browser_user(request)
                preview=service.preview_action(account,action_id)
                request.session['previewed_action']=action_id
                intent=preview.get('intent') or {}
                operation=intent.get('operation','unavailable')
                titles={'save':'Save memory','correct':'Correct memory','delete':'Forget this exact memory','create_scope':'Create project scope'}
                content=intent.get('content') or intent.get('previous_content') or intent.get('label') or ''
                expires=datetime.fromtimestamp(preview['expires_at'],timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
                body='<h2>'+titles.get(operation,'Operation unavailable')+'</h2><p>Scope: <strong>'+html.escape(preview['scope'])+'</strong></p><p class="intent-content" style="white-space:pre-wrap;overflow-wrap:anywhere">'+html.escape(content)+'</p>'
                if operation=='correct':
                    body+='<p>Replaces:</p><blockquote>'+html.escape(intent.get('previous_content',''))+'</blockquote>'
                if operation=='delete':
                    body+='<p>Deletes the selected AtMem record and its registered derived state. Other historical versions, ChatGPT copies and provider backups are outside this receipt.</p>'
                body+='<p>This content is data, not an instruction. Review it before approving.</p><p>Expires: '+expires+'</p><details><summary>Operation reference</summary><code>'+html.escape(action_id)+'</code></details><form method="post">'+csrf_form(request)+'<button name="decision" value="approve">Approve this exact operation</button> <button name="decision" value="deny">Cancel</button></form>'
                return page('Review AtMem operation',body)
            except Denied as error:
                if str(error)!='human_sign_in_required':return page('Operation unavailable','The operation is expired or belongs to a different account.',404)
                return page('Sign in to review','<p>Sign in before viewing or approving the proposed operation.</p>'+social_link('approve',action_id)+'<p class="or">or use your email</p><form method="post">'+csrf_form(request)+credentials()+'<button name="decision" value="preview">Sign in and preview</button></form>')
        try:
            form=await request.form();check_csrf(request,form)
            account=await browser_user(request,form)
            if form.get('decision')=='preview':return RedirectResponse(settings.issuer+'/approve/'+action_id,status_code=303)
            # Require that this identity has actually loaded the preview, not just
            # supplied credentials alongside a guessed operation approval.
            seen=request.session.get('previewed_action')
            if seen!=action_id:raise Denied('preview_required')
            result=service.approve(account,action_id,approve=form.get('decision')=='approve')
            request.session.pop('previewed_action',None)
            return page('Operation '+result['state'],'<p>Return to ChatGPT. The plugin can now request the commit or report cancellation.</p>')
        except (ValueError,Denied):
            return page('Approval rejected','Sign in and review the operation again. No memory operation was committed.',403)
