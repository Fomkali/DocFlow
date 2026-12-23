(() => {
  const account = document.getElementById('account');
  const login = document.createElement('dialog');
  login.id = 'account-login';
  login.setAttribute('aria-labelledby', 'account-title');
  login.innerHTML = `
    <form>
      <h2 id="account-title">Вход в DocFlow</h2>
      <label>Логин<input name="username" autocomplete="username" maxlength="80" required autofocus></label>
      <label>Пароль<input name="password" type="password" autocomplete="current-password" maxlength="256" required></label>
      <p role="alert"></p>
      <button class="button primary">Войти</button>
    </form>`;
  document.body.append(login);
  login.addEventListener('cancel', event => event.preventDefault());
  window.showAccountLogin = () => {
    if (!login.open) login.showModal();
  };

  async function session(method, payload) {
    const response = await fetch('/api/session', {
      method,
      headers: { 'X-Doccheck-Client': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Проверьте данные.');
    return result;
  }

  const form = login.querySelector('form');
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const button = form.querySelector('button');
    const error = form.querySelector('p');
    error.textContent = '';
    button.disabled = true;
    try {
      await session('POST', Object.fromEntries(new FormData(form)));
      location.reload();
    } catch (failure) {
      error.textContent = failure.message;
      form.elements.password.value = '';
      form.elements.password.focus();
    } finally {
      button.disabled = false;
    }
  });

  session('GET').then(user => {
    if (!user.enabled) return;
    if (!user.username) return window.showAccountLogin();
    const staff = user.role === 'staff';
    document.getElementById('delete-button').hidden = staff;
    const logout = document.createElement('button');
    logout.className = 'text-button';
    logout.textContent = 'Выйти';
    logout.title = user.username + ' · ' + (staff ? 'Сотрудник' : 'Администратор');
    logout.addEventListener('click', async () => {
      logout.disabled = true;
      try {
        await session('DELETE');
        location.reload();
      } catch {
        logout.textContent = 'Повторить выход';
        logout.disabled = false;
      }
    });
    account.append(logout);
  }).catch(() => {
    account.textContent = 'Нет связи';
  });
})();
