// Clerk handles the sign-in form. Once it has a session, its short-lived token is
// exchanged for this app's own session, which the server creates after verifying it.
window.addEventListener('load', async () => {
  const box = document.getElementById('clerk-auth');
  const status = document.getElementById('auth-status');
  if (!box) return;
  const say = (message, isError = false) => {
    status.textContent = message;
    status.className = isError ? 'error' : '';
    status.hidden = !message;
  };
  let exchanging = false;

  async function openWorkspace() {
    if (exchanging) return;
    exchanging = true;
    say(t('Opening your workspace…'));
    try {
      const token = await window.Clerk.session.getToken();
      const response = await fetch('/auth/clerk', {
        method: 'POST',
        headers: {
          'Authorization': 'Bearer ' + token,
          'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content,
          'Accept': 'application/json',
        },
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || t('We could not open your workspace. Please try again.'));
      window.location.replace(result.redirect);
    } catch (error) {
      say(error.message || t('We could not open your workspace. Please try again.'), true);
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.className = 'primary wide';
      retry.textContent = t('Try again');
      retry.addEventListener('click', () => window.location.reload());
      const leave = document.createElement('button');
      leave.type = 'button';
      leave.className = 'quiet';
      leave.textContent = t('Use a different account');
      leave.addEventListener('click', () => window.Clerk.signOut({ redirectUrl: '/auth/login' }));
      box.replaceChildren(retry, leave);
    }
  }

  try {
    if (!window.Clerk) throw new Error('Clerk did not load');
    // Clerk publishes its own Thai text; without it the form still works in English.
    const localization = pageLanguage === 'th' ? await fetch('/static/clerk-th.json').then(response => response.json()).catch(() => undefined) : undefined;
    await window.Clerk.load({
      localization,
      ui: { ClerkUI: window.__internal_ClerkUICtor },
      signInUrl: '/auth/login',
      signUpUrl: '/auth/register',
      signInForceRedirectUrl: '/auth/complete',
      signUpForceRedirectUrl: '/auth/complete',
      afterSignOutUrl: '/auth/login',
    });
    const query = new URLSearchParams(window.location.search);
    if (query.has('signed_out')) {
      // Without this, a browser still signed in to Clerk would walk straight back in.
      if (window.Clerk.isSignedIn) {
        await window.Clerk.signOut({ redirectUrl: '/auth/login' });
        return;
      }
      window.history.replaceState(null, '', window.location.pathname);
    }
    if (window.Clerk.isSignedIn) {
      await openWorkspace();
      return;
    }
    if (box.dataset.mode === 'complete') {
      window.location.replace('/auth/login');
      return;
    }
    const appearance = { variables: { colorPrimary: '#a92b1f', borderRadius: '4px', fontFamily: getComputedStyle(document.body).fontFamily } };
    if (box.dataset.mode === 'register') window.Clerk.mountSignUp(box, { routing: 'hash', appearance });
    else window.Clerk.mountSignIn(box, { routing: 'hash', appearance });
    say('');
  } catch (error) {
    console.error(error);
    say(t('Sign-in could not load. Check your connection or ad blocker, then reload this page.'), true);
  }
});
