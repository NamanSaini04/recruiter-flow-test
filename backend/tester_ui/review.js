const form = document.getElementById('access');
const password = document.getElementById('password');
const email = document.getElementById('email');
const button = document.getElementById('submit');
const message = document.getElementById('message');
const setupKey = 'recruiter-invite-setup';
const url = new URL(window.location.href);
let proof = new URLSearchParams(url.hash.slice(1)).get('invite');
if (proof || url.searchParams.has('login')) sessionStorage.removeItem(setupKey);
if (proof) history.replaceState(null, '', url.pathname);
let setup = JSON.parse(sessionStorage.getItem(setupKey) || 'null');
let activating = Boolean(proof || setup);
function showLogin(address) {
  activating = false;
  document.getElementById('title').textContent = 'Recruiter sign-in';
  document.getElementById('intro').textContent = 'Your password is saved. Sign in to open your workspace.';
  document.getElementById('email-label').hidden = false;
  email.required = true;
  email.value = address;
  password.value = '';
  password.autocomplete = 'current-password';
  password.minLength = 1;
  button.textContent = 'Sign in';
  document.getElementById('return').hidden = true;
}
if (activating) {
  document.getElementById('title').textContent = 'Accept your invitation';
  document.getElementById('intro').textContent = 'Choose a password of at least 15 characters for your recruiter workspace.';
  document.getElementById('email-label').hidden = true;
  email.required = false;
  password.autocomplete = 'new-password';
  password.minLength = 8;
  password.maxLength = 128;
  button.textContent = 'Set password and open workspace';
  document.getElementById('return').hidden = false;
}
async function post(path, data, token) {
  const headers = {'Content-Type': 'application/json'};
  if (token) headers.Authorization = 'Bearer ' + token;
  const result = await fetch('/invitation/' + path, {method:'POST',headers,body:JSON.stringify(data),cache:'no-store'});
  const body = await result.json();
  if (!result.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Please check the form and try again.');
  return body;
}
form.addEventListener('submit', async event => {
  event.preventDefault();
  button.disabled = true;
  message.textContent = '';
  let address = email.value.trim();
  const chosen = password.value;
  try {
    if (activating) {
      if (!setup) {
        setup = await post('accept',{token_hash:proof});
        sessionStorage.setItem(setupKey,JSON.stringify(setup));
        proof = null;
      }
      const changed = await post('password',{password:chosen},setup.setup_token);
      address = changed.email;
      sessionStorage.removeItem(setupKey);
      setup = null;
      showLogin(address);
    }
    const session = await post('login',{email:address,password:chosen});
    sessionStorage.setItem('session',session.access_token);
    window.location.replace('/login');
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
