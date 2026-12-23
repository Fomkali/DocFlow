'use strict';

(() => {
  const page = document.getElementById('page-lawyer');
  page.innerHTML = `
    <div class="law-heading">
      <h1 tabindex="-1">Онлайн-юрист</h1>
      <div class="law-tools">
        <button id="law-save" type="button" disabled>Скачать диалог</button>
        <button id="law-reset" type="button" disabled>Очистить</button>
      </div>
    </div>
    <div class="law-layout">
      <aside class="law-context">
        <div class="law-art"><img alt="" src="/justice.png" width="200" height="180"></div>
        <h2>Детали консультации</h2>
        <label>Страна или регион
          <input id="law-country" form="law-form" value="Россия" maxlength="100" required>
        </label>
        <label>Документ из истории
          <select id="law-file"><option value="">Без документа</option></select>
        </label>
        <a id="law-open" hidden>Открыть отчёт ↗</a>
        <p id="law-files-status" role="status"></p>
        <a href="#new">Проверить новый документ →</a>
      </aside>
      <div class="law-chat">
        <div id="law-welcome">
          <h2>Что хотите уточнить?</h2>
          <p>Опишите ситуацию своими словами. Чтобы обсудить конкретный документ, выберите его из истории.</p>
          <div class="law-examples">
            <button type="button">Что проверить перед подписанием договора аренды?</button>
            <button type="button">Как составить претензию продавцу?</button>
            <button type="button">Какие документы собрать для трудового спора?</button>
          </div>
        </div>
        <div id="law-log" role="log" aria-label="Диалог" tabindex="0" hidden></div>
        <p role="status" id="law-wait" hidden>ИИ-помощник готовит ответ…</p>
        <p role="alert" id="law-error" hidden></p>
        <form id="law-form">
          <textarea id="law-question" aria-label="Ваш вопрос" rows="3" maxlength="3000" placeholder="Напишите свой вопрос…" required></textarea>
          <div class="law-send">
            <span id="law-length">0 / 3000</span>
            <button type="submit" class="button primary" disabled>Отправить ↑</button>
          </div>
        </form>
        <p class="law-note">Отвечает локальный ИИ. Он может ошибаться. Сверяйте ссылки на законы и сроки с актуальными источниками. Диалог хранится до обновления страницы.</p>
      </div>
    </div>`;

  const file = $('law-file');
  const country = $('law-country');
  const question = $('law-question');
  const log = $('law-log');
  const form = $('law-form');
  const send = form.querySelector('button');
  const dialogs = new Map();
  let loading = false;
  let generation = 0;
  let active;

  function controls() {
    const busy = Boolean(active?.pending);
    $('law-length').textContent = question.value.length + ' / 3000';
    send.disabled = loading || busy || !question.value.trim() || !country.value.trim();
    $('law-save').disabled = !active?.messages.length;
    $('law-reset').disabled = !active?.messages.length && !busy && !question.value;
    country.disabled = busy || Boolean(active?.messages.length);
    question.readOnly = busy;
    $('law-wait').hidden = !busy;
    $('law-error').hidden = !active?.error;
    $('law-error').textContent = active?.error || '';
  }

  function addMessage(role, content) {
    const block = document.createElement('div');
    block.className = 'law-message law-' + role;
    const author = document.createElement('strong');
    author.textContent = role === 'user' ? 'Вы' : 'ИИ-помощник';
    const text = document.createElement('p');
    text.textContent = content;
    block.append(author, text);
    log.append(block);
  }

  function render() {
    question.value = active.pending ? '' : active.draft;
    country.value = active.country;
    log.replaceChildren();
    for (const message of active.messages) addMessage(message.role, message.content);
    if (active.pending) addMessage('user', active.draft);
    log.hidden = !log.childElementCount;
    $('law-welcome').hidden = !log.hidden;
    $('law-open').hidden = !active.id;
    $('law-open').href = '#document/' + encodeURIComponent(active.id);
    log.scrollTop = log.scrollHeight;
    controls();
  }

  function selectDialog(id) {
    if (!dialogs.has(id)) {
      dialogs.set(id, {id, messages: [], country: 'Россия', draft: '', error: '', pending: null});
    }
    active = dialogs.get(id);
    file.value = id;
    render();
  }

  async function loadDocuments() {
    const current = ++generation;
    if (!/^#lawyer(?:\/|$)/.test(location.hash)) return;
    const requested = location.hash.slice('#lawyer/'.length);
    loading = true;
    file.disabled = true;
    $('law-files-status').textContent = 'Загружаем историю…';
    controls();
    try {
      const items = await api('/documents');
      if (current !== generation) return;
      file.replaceChildren(new Option('Без документа', ''));
      for (const item of items.filter(item => item.status === 'done')) {
        file.add(new Option(item.name + ' · ' + formatDate(item.created), item.id));
      }
      const available = Array.from(file.options).some(option => option.value === requested);
      selectDialog(available ? requested : '');
      $('law-files-status').textContent = available ? '' : 'Отчёт недоступен. Выберите другой документ.';
    } catch {
      if (current !== generation) return;
      file.replaceChildren(new Option('Без документа', ''));
      selectDialog('');
      $('law-files-status').textContent = 'История недоступна. Можно задать общий вопрос.';
    } finally {
      if (current === generation) {
        loading = false;
        file.disabled = false;
        controls();
      }
    }
  }

  file.addEventListener('change', () => {
    const id = file.value;
    selectDialog(id);
    $('law-files-status').textContent = '';
    history.replaceState(null, '', id ? '#lawyer/' + encodeURIComponent(id) : '#lawyer');
  });
  country.addEventListener('input', () => {
    active.country = country.value;
    controls();
  });
  question.addEventListener('input', () => {
    active.draft = question.value;
    controls();
  });
  page.querySelectorAll('.law-examples button').forEach(button => {
    button.addEventListener('click', () => {
      active.draft = question.value = button.textContent;
      controls();
      question.focus();
    });
  });
  question.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && !matchMedia('(pointer: coarse)').matches) {
      event.preventDefault();
      if (!send.disabled) form.requestSubmit();
    }
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (send.disabled) return;
    const dialog = active;
    const request = new AbortController();
    dialog.pending = request;
    dialog.error = '';
    const content = dialog.draft.trim();
    render();
    try {
      const result = await api('/lawyer', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        signal: request.signal,
        body: JSON.stringify({
          question: content, document_id: dialog.id || null, jurisdiction: dialog.country.trim(),
          history: dialog.messages.slice(-12).map(({role, content}) => ({role, content: content.slice(0, 12000)}))
        })
      });
      if (request.signal.aborted) return;
      dialog.messages.push({role: 'user', content}, {role: 'assistant', content: result.answer});
      dialog.draft = '';
    } catch (error) {
      dialog.error = error instanceof TypeError ? 'Сервер недоступен. Проверьте подключение и повторите вопрос.' : error.message;
    } finally {
      dialog.pending = null;
      if (active === dialog) render();
    }
  });
  $('law-reset').addEventListener('click', () => {
    if (!confirm('Очистить текущий диалог и черновик вопроса?')) return;
    active.pending?.abort();
    dialogs.delete(active.id);
    selectDialog(active.id);
    question.focus();
  });
  $('law-save').addEventListener('click', () => {
    const lines = ['DocFlow · Консультация с ИИ', active.country, file.selectedOptions[0].text];
    for (const message of active.messages) {
      lines.push('', message.role === 'user' ? 'Вы' : 'ИИ-помощник', message.content);
    }
    lines.push('', $('law-form').nextElementSibling.textContent);
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob(['\ufeff', lines.join('\r\n')], {type: 'text/plain;charset=utf-8'}));
    link.download = 'DocFlow-dialog.txt';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  });
  selectDialog('');
  window.addEventListener('hashchange', loadDocuments);
  loadDocuments();
})();
