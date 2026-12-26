"""Everything that talks to Clerk. The rest of the app only sees a verified profile."""
import base64
import binascii
import logging
import os
import re

from clerk_backend_api import Clerk
from clerk_backend_api.models import ClerkBaseError
from clerk_backend_api.security import authenticate_request
from clerk_backend_api.security.types import AuthenticateRequestOptions

log = logging.getLogger(__name__)
TIMEOUT_MS = 8000


class SignInError(Exception):
    def __init__(self, message, status=401):
        super().__init__(message)
        self.status = status


def publishable_key():
    return os.environ.get('CLERK_PUBLISHABLE_KEY', '').strip()


def secret_key():
    return os.environ.get('CLERK_SECRET_KEY', '').strip()


def origins():
    # Render sets RENDER_EXTERNAL_URL to the site's own address.
    value = os.environ.get('APP_ORIGINS', '').strip() or os.environ.get('RENDER_EXTERNAL_URL', '').strip() or 'http://localhost:5001,http://127.0.0.1:5001'
    return [origin.strip().rstrip('/') for origin in value.split(',') if origin.strip()]


def frontend_host():
    """The publishable key is pk_test_ or pk_live_ followed by base64 of '<host>$'."""
    try:
        encoded = publishable_key().split('_', 2)[2]
        host = base64.b64decode(encoded + '=' * (-len(encoded) % 4)).decode('ascii').rstrip('$')
    except (IndexError, binascii.Error, UnicodeDecodeError):
        return ''
    return host if re.fullmatch(r'[A-Za-z0-9.-]+', host) else ''


def configured():
    return bool(frontend_host() and secret_key())


def content_security_policy():
    host = 'https://' + frontend_host()
    protect = 'https://*.protect.clerk.com'
    return '; '.join([
        "default-src 'self'",
        f"script-src 'self' {host} https://challenges.cloudflare.com {protect}",
        f"connect-src 'self' {host} {protect}:*",
        "img-src 'self' data: blob: https://img.clerk.com",
        "worker-src 'self' blob:",
        "style-src 'self' 'unsafe-inline'",
        f"frame-src 'self' https://challenges.cloudflare.com {protect}",
        "frame-ancestors 'none'",
        "form-action 'self'",
    ])


def client():
    # The SDK's default retry policy can keep a request waiting for up to an hour.
    return Clerk(bearer_auth=secret_key(), timeout_ms=TIMEOUT_MS, retry_config=None)


def verify(request):
    """Check the token the browser got from Clerk, then read the profile from Clerk itself."""
    if not configured():
        raise SignInError('Sign-in has not been set up yet.', 503)
    if not request.headers.get('Authorization', '').startswith('Bearer '):
        raise SignInError('Please sign in again.')
    try:
        state = authenticate_request(request, AuthenticateRequestOptions(secret_key=secret_key(), authorized_parties=origins()))
    except Exception as error:
        log.warning('Clerk token check failed: %s', type(error).__name__)
        raise SignInError('Clerk could not be reached. Please try again.', 503)
    if not state.is_signed_in:
        log.warning('Clerk token rejected: %s', state.reason)
        raise SignInError('That sign-in could not be verified. Please try again.')
    claims = state.payload
    if not claims.get('sub') or not claims.get('sid') or claims.get('sts') == 'pending':
        raise SignInError('Please finish signing in first.')
    try:
        with client() as clerk:
            user = clerk.users.get(user_id=claims['sub'])
    except Exception as error:
        log.warning('Clerk profile request failed: %s', type(error).__name__)
        raise SignInError('Clerk could not be reached. Please try again.', 503)
    email = verified_email(user)
    if not email:
        raise SignInError('Your account needs a verified email address before you can use it here.', 403)
    name = ' '.join(filter(None, [user.first_name, user.last_name])) or user.username or email.split('@')[0]
    return {'clerk_id': claims['sub'], 'session_id': claims['sid'], 'email': email, 'name': name[:80]}


def verified_email(user):
    for address in user.email_addresses:
        if address.id == user.primary_email_address_id:
            status = getattr(address.verification, 'status', None)
            if getattr(status, 'value', status) == 'verified':
                return address.email_address.lower()
    return None


def session_active(session_id):
    """True or False when Clerk answers, None when it cannot be reached."""
    if not session_id:
        return False
    try:
        with client() as clerk:
            status = clerk.sessions.get(session_id=session_id).status
        return getattr(status, 'value', status) == 'active'
    except ClerkBaseError as error:
        return False if error.status_code == 404 else None
    except Exception:
        return None


def end_session(session_id):
    if not session_id or not configured():
        return
    try:
        with client() as clerk:
            clerk.sessions.revoke(session_id=session_id)
    except Exception as error:
        # The sign-in page also signs the browser out of Clerk, so this is only a first attempt.
        log.warning('Clerk session could not be revoked: %s', type(error).__name__)
