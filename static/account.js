// The card beside the form shows changes while they are typed.
const accountForm = document.querySelector('[data-account-form]');
for (const field of ['name', 'bio']) {
  accountForm.elements[field].addEventListener('input', event => {
    document.querySelector(`[data-preview="${field}"]`).textContent = event.target.value;
  });
}
accountForm.addEventListener('cropchange', event => {
  const preview = document.querySelector('.writer-card-photo canvas'), crop = event.detail;
  preview.getContext('2d').drawImage(crop, 60, 40, 240, 240, 0, 0, 240, 240);
  preview.hidden = false;
});
const manage = document.querySelector('[data-manage-sign-in]');
if (manage) manage.addEventListener('click', async () => {
  const status = document.getElementById('account-status');
  manage.disabled = true;
  status.textContent = t('Loading…');
  try {
    const localization = pageLanguage === 'th' ? await fetch('/static/clerk-th.json').then(response => response.json()).catch(() => undefined) : undefined;
    await window.Clerk.load({localization, ui: {ClerkUI: window.__internal_ClerkUICtor}, signInUrl: '/auth/login', afterSignOutUrl: '/auth/login'});
    if (!window.Clerk.isSignedIn) {
      status.textContent = t('Please sign out and sign in again to change these.');
      return;
    }
    window.Clerk.openUserProfile({appearance: {variables: {colorPrimary: '#a92b1f', borderRadius: '4px', fontFamily: getComputedStyle(document.body).fontFamily}}});
    status.textContent = '';
  } catch (error) {
    console.error(error);
    status.textContent = t('This could not load. Check your connection or ad blocker, then try again.');
  } finally {
    manage.disabled = false;
  }
});
