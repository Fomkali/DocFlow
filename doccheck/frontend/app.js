'use strict';

const $ = id => document.getElementById(id);
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, character => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
})[character]);

const stateLabels = { done: 'Проверено', error: 'Ошибка проверки', queued: 'В очереди', running: 'Проверяется' };
const stateClasses = { done: 'ok', error: 'error', queued: 'pending', running: 'pending' };
const pages = ['home', 'lawyer', 'new', 'history', 'rules', 'analytics', 'compare'];
const supportedExtensions = new Set($('file-input').accept.split(','));
let files = [];
let listSignature = '';
let selected = null;
let activeId = null;
let page = 'new';
let uploading = false;
let connection;
let statusRefreshing = false;
let detailRequest = 0;
let detailSignature = '';
let mutation = false;
let toastTimer;
let dragDepth = 0;
let comparisonRequest = 0;
let comparing = false;
let comparisonOptions = '';
const comparisonInputs = [$('compare-left'), $('compare-right')];

function formatSize(bytes) {
  return bytes < 1048576 ? Math.ceil(bytes / 1024) + ' КБ' : (bytes / 1048576).toFixed(1) + ' МБ';
}

function formatDate(value) {
  return new Date(value).toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

function toast(message) {
  $('toast').textContent = message;
  $('toast').classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $('toast').classList.add('hidden'), 7000);
}

async function api(path, options = {}) {
  const response = await fetch('/api' + path, {
    ...options,
    headers: { 'X-Doccheck-Client': '1', ...options.headers }
  });
  if (response.status === 401 && response.headers.has('X-DocFlow-Login')) window.showAccountLogin();
  if (response.ok) return response.json();

  const error = await response.json().catch(() => ({}));
  const failure = new Error(typeof error.detail === 'string' ? error.detail : 'Не удалось выполнить запрос. Попробуйте снова.');
  failure.status = response.status;
  throw failure;
}

function showPage(name, focus) {
  page = name;
  if (page === 'analytics') refreshAnalytics();
  document.querySelectorAll('.page').forEach(element => {
    element.classList.toggle('hidden', element.id !== 'page-' + name);
  });
  const section = name === 'detail' || name === 'compare' ? 'history' : name;
  document.querySelectorAll('.nav-item').forEach(link => {
    const current = link.dataset.page === section;
    link.classList.toggle('active', current);
    if (current) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  if (focus) {
    window.scrollTo(0, 0);
    $('page-' + name).querySelector('h1').focus({ preventScroll: true });
  }
}

function route(focus = false) {
  const hash = location.hash.slice(1);
  if (hash.startsWith('document/')) {
    openDocument(hash.slice(9), focus);
    return;
  }
  activeId = null;
  const target = hash.startsWith('lawyer/') ? 'lawyer' : hash;
  showPage(pages.includes(target) ? target : 'home', focus);
}

document.querySelectorAll('button[data-page]').forEach(button => {
  button.addEventListener('click', () => { location.hash = button.dataset.page; });
});
window.addEventListener('hashchange', () => route(true));

const disclosures = document.querySelectorAll('.guide');
function closeDisclosures() {
  for (const panel of disclosures) panel.open = false;
}
document.addEventListener('click', event => {
  for (const panel of disclosures) {
    if (!panel.contains(event.target) || event.target.closest('button[data-page]')) panel.open = false;
  }
});
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  for (const panel of disclosures) {
    if (!panel.open) continue;
    panel.open = false;
    panel.querySelector('summary').focus();
  }
});
window.addEventListener('hashchange', closeDisclosures);

function setFileError(message = '') {
  $('file-error').textContent = message;
  $('file-error').classList.toggle('hidden', !message);
}

function choose(input) {
  if (!input.length || uploading) return;
  const valid = [];
  const rejected = [];
  for (const file of input) {
    const extension = file.name.toLowerCase().match(/\.[^.]+$/)?.[0];
    if (!supportedExtensions.has(extension) || !file.size || file.size > 50 * 1024 * 1024) {
      const reason = !supportedExtensions.has(extension) ? 'неподдерживаемый формат' :
        file.size ? 'размер превышает 50 МБ' : 'пустой файл';
      rejected.push(file.name + ' — ' + reason);
    } else {
      valid.push(file);
    }
  }
  resetFile();
  if (rejected.length) setFileError(rejected.join(' · '));
  if (!valid.length) return;
  selected = valid;
  $('selected-name').textContent = valid.length === 1 ? valid[0].name : 'Выбрано файлов — ' + valid.length;
  $('selected-size').textContent = formatSize(valid.reduce((size, file) => size + file.size, 0));
  $('selected-file').querySelector('.selected-icon').textContent = valid.length === 1 ? valid[0].name.split('.').pop().toUpperCase() : valid.length;
  $('selected-file').classList.remove('hidden');
  $('batch-names').textContent = valid.length > 1 ? valid.map(file => file.name).join(' · ') : '';
  updateUploadControls();
}

function resetFile() {
  selected = null;
  $('batch-names').textContent = '';
  $('file-input').value = '';
  $('selected-file').classList.add('hidden');
  setFileError();
  updateUploadControls();
}

function updateUploadControls() {
  $('check-button').disabled = !selected || uploading || (!connection && !$('basic').checked);
  $('check-label').textContent = uploading ? 'Отправляем…' : 'Проверить' + (selected ? ' · ' + selected.length : '');
  $('remove-file').disabled = uploading;
  $('stop-batch').hidden = !uploading;
  document.querySelectorAll('.choose-file, #basic, #align').forEach(button => { button.disabled = uploading; });
  if (!uploading) $('action-status').textContent = !connection && !$('basic').checked ?
    'Подключите Qwen или выберите режим без модели' : 'Готово к отправке';
}

$('basic').onchange = updateUploadControls;
let stopped = false;
$('stop-batch').onclick = () => { stopped = true; };

document.querySelectorAll('.choose-file').forEach(button => {
  button.addEventListener('click', () => $('file-input').click());
});
$('file-input').addEventListener('change', event => {
  const file = Array.from(event.target.files);
  event.target.value = '';
  choose(file);
});
$('remove-file').addEventListener('click', () => {
  resetFile();
  $('dropzone').querySelector('button').focus();
});

$('dropzone').addEventListener('dragenter', event => {
  event.preventDefault();
  dragDepth++;
  $('dropzone').classList.add('dragover');
});
$('dropzone').addEventListener('dragover', event => event.preventDefault());
$('dropzone').addEventListener('dragleave', () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (!dragDepth) $('dropzone').classList.remove('dragover');
});
$('dropzone').addEventListener('drop', event => {
  event.preventDefault();
  dragDepth = 0;
  $('dropzone').classList.remove('dragover');
  choose(Array.from(event.dataTransfer.files));
});

$('check-button').addEventListener('click', async () => {
  if (!selected || $('check-button').disabled) return;
  uploading = true;
  stopped = false;
  updateUploadControls();
  const options = new URLSearchParams({ align: $('align').checked, basic: $('basic').checked });
  const errors = [];
  const pending = [];
  const ids = [];
  for (const file of selected) {
    const form = new FormData();
    form.append('file', file);
    let handled = false;
    while (!stopped) {
      $('action-status').textContent = 'Отправлено ' + ids.length + ' из ' + selected.length + ' · ' + file.name;
      try {
        const result = await api('/documents?' + options, { method: 'POST', body: form });
        ids.push(result.id);
        handled = true;
        break;
      } catch (error) {
        if (error.status !== 429) {
          errors.push(file.name + ' — ' + error.message);
          pending.push(file);
          handled = true;
          break;
        }
        $('action-status').textContent = 'Очередь занята. Отправлено ' + ids.length + ' из ' + selected.length + '. Оставьте вкладку открытой.';
        await new Promise(resolve => setTimeout(resolve, 2000));
      }
    }
    if (stopped && !handled) pending.push(file);
    if (stopped) {
      pending.push(...selected.slice(selected.indexOf(file) + 1));
      break;
    }
  }
  uploading = false;
  resetFile();
  if (pending.length) choose(pending);
  if (errors.length) setFileError(errors.join(' · '));
  if (page === 'new' && !pending.length && !stopped) location.hash = ids.length === 1 ? 'document/' + ids[0] : 'history';
  if (ids.length > 1 || stopped) toast('В очередь отправлено файлов — ' + ids.length);
  refreshList().catch(() => {});
});

async function refreshStatus() {
  if (statusRefreshing) return;
  statusRefreshing = true;
  $('refresh-status').disabled = true;
  $('reconnect').disabled = true;
  let label;
  try {
    const status = await api('/status');
    connection = status.online;
    label = connection ? 'Подключена' : status.message;
    if (!connection && label === 'Запустите сервер в LM Studio') label = 'Не в сети';
    const plans = (status.document_plans || []).map(plan =>
      '<div><dt>' + escapeHtml(plan.label) + '</dt><dd>' + escapeHtml(plan.checks.join(', ')) + '</dd></div>'
    ).join('');
    if ($('document-plans').dataset.plans !== plans) {
      $('document-plans').dataset.plans = plans;
      $('document-plans').innerHTML = plans;
    }
  } catch {
    connection = false;
    label = 'Сайт недоступен';
  } finally {
    statusRefreshing = false;
    $('refresh-status').disabled = false;
    $('reconnect').disabled = false;
  }
  if ($('connection-label').textContent !== label) $('connection-label').textContent = label;
  $('connection-dot').className = 'dot ' + (connection ? 'online' : 'offline');
  $('offline-banner').classList.toggle('hidden', connection);
  updateUploadControls();
}

$('refresh-status').addEventListener('click', refreshStatus);
$('reconnect').addEventListener('click', refreshStatus);

function icon(name) {
  return `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
}

function listHTML(items, hasQuery) {
  if (!items.length) {
    if (hasQuery) return '<div class="empty-state"><strong>Ничего не найдено</strong><p>Попробуйте другое название файла.</p><button class="text-button clear-search">Очистить поиск</button></div>';
    return '<div class="empty-state"><strong>Пока нет проверок</strong><p>Загрузите документ, чтобы его результат появился здесь.</p></div>';
  }

  return `<div class="doc-list">
    <div class="list-head" aria-hidden="true">
      <span>Документ</span><span>Дата проверки</span><span>Размер</span><span>Время</span><span>Статус</span>
    </div>` + items.map(item => `
    <a class="doc-row" href="#document/${encodeURIComponent(item.id)}">
      <span class="file-icon ${item.extension === '.pdf' ? 'pdf' : ''}" aria-hidden="true">${icon(['.jpg', '.jpeg', '.png', '.webp'].includes(item.extension) ? 'photo' : 'file')}<span>${escapeHtml(item.extension.slice(1).toUpperCase())}</span></span>
      <span class="doc-row-text"><strong title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</strong>
        <small>${escapeHtml(item.extension.slice(1).toUpperCase())}</small></span>
      <span class="doc-date">${formatDate(item.created)}</span>
      <span class="size">${formatSize(item.size)}</span>
      <span class="duration">${item.seconds ? escapeHtml(item.seconds) + ' сек.' : '…'}</span>
      <span class="badge ${stateClasses[item.status]}">${icon(item.status === 'done' ? 'check' : item.status === 'error' ? 'alert' : 'clock')}${stateLabels[item.status]}</span>
      ${icon('external')}
    </a>
  `).join('') + '</div>';
}

function renderHistory() {
  const query = $('search').value.trim().toLowerCase();
  const matches = files.filter(file => file.name.toLowerCase().includes(query));
  $('history-list').innerHTML = listHTML(matches, Boolean(query));
}

$('search').addEventListener('input', renderHistory);
$('history-list').addEventListener('click', event => {
  if (!event.target.closest('.clear-search')) return;
  $('search').value = '';
  renderHistory();
  $('search').focus();
});

async function refreshList() {
  const items = await api('/documents');
  const signature = JSON.stringify(items);
  if (signature === listSignature) return;
  listSignature = signature;
  files = items;
  if (page === 'analytics') refreshAnalytics();
  $('recent-count').textContent = files.length;
  $('history-count').textContent = files.length;
  $('recent-list').innerHTML = listHTML(files.slice(0, 4), false);
  renderHistory();
  updateComparisonOptions();
}

function updateComparisonOptions() {
  const completed = files.filter(file => file.status === 'done');
  const options = '<option value="">Выберите документ</option>' + completed.map(file =>
    `<option value="${escapeHtml(file.id)}">${escapeHtml(file.name)} · ${formatDate(file.created)}</option>`
  ).join('');
  if (options === comparisonOptions) return;
  comparisonOptions = options;
  const previous = comparisonInputs.map(input => input.value);
  comparisonInputs.forEach((input, index) => {
    input.innerHTML = options;
    if (completed.some(file => file.id === previous[index])) input.value = previous[index];
    input.disabled = completed.length < 2;
  });
  if (comparisonInputs.some((input, index) => input.value !== previous[index])) resetComparison();
  else updateComparisonControls();
}

function updateComparisonControls() {
  const [left, right] = comparisonInputs;
  const same = left.value && left.value === right.value;
  $('compare-button').disabled = comparing || left.disabled || !left.value || !right.value || same;
  let message = '';
  if (comparing) message = 'Сравниваем отчёты…';
  else if (left.disabled) message = 'Для сравнения нужны две завершённые проверки.';
  else if (same) message = 'Выберите два разных документа.';
  else if ($('compare-result').hasChildNodes()) message = 'Сравнение готово.';
  $('compare-status').textContent = message;
}

function resetComparison() {
  comparisonRequest++;
  comparing = false;
  $('compare-result').innerHTML = '';
  $('compare-error').classList.add('hidden');
  updateComparisonControls();
}

function comparisonHTML(result) {
  const statuses = {
    equal: ['ok', 'Совпадает'],
    different: ['issue', 'Отличается'],
    review: ['review', 'Проверить вручную']
  };
  const documents = [result.left, result.right];
  const titles = ['Первый документ', 'Второй документ'];
  const links = documents.map((document, index) => `
    <div><strong>${titles[index]}</strong>
      <a class="text-button" href="#document/${encodeURIComponent(document.id)}">${escapeHtml(document.name)}</a></div>
  `).join('');
  const rows = result.fields.map(field => {
    const [badge, status] = statuses[field.state];
    const values = [field.left, field.right].map((check, index) => `
      <div><dt>${titles[index]}</dt><dd>${escapeHtml(check.value || 'Значение не извлечено')}</dd>
        ${check.evidence ? `<dd><blockquote>«${escapeHtml(check.evidence)}»</blockquote></dd>` : ''}</div>
    `).join('');
    return `<section class="compare-field">
      <div class="check-heading"><h3>${escapeHtml(field.label)}</h3><span class="badge ${badge}">${status}</span></div>
      <dl class="compare-columns">${values}</dl>
    </section>`;
  }).join('');
  return `<section class="card compare-report" aria-labelledby="compare-result-title">
    <h2 id="compare-result-title">${escapeHtml(result.document_type_label)}</h2>
    <div class="compare-columns compare-links">${links}</div>
    <p class="section-note">Сравнивается текст извлечённых значений. Разное написание одного значения может отобразиться как отличие. Подписи сверяйте по оригиналам.</p>
    ${rows}
  </section>`;
}

comparisonInputs.forEach(input => input.addEventListener('change', resetComparison));
$('compare-form').addEventListener('submit', async event => {
  event.preventDefault();
  if ($('compare-button').disabled) return;
  resetComparison();
  const request = comparisonRequest;
  comparing = true;
  updateComparisonControls();
  const [left, right] = comparisonInputs.map(input => input.value);
  try {
    const result = await api('/comparison?' + new URLSearchParams({ left, right }));
    if (request === comparisonRequest) {
      $('compare-result').innerHTML = comparisonHTML(result);
    }
  } catch (error) {
    if (request === comparisonRequest) {
      $('compare-error').textContent = error.message;
      $('compare-error').classList.remove('hidden');
    }
  } finally {
    if (request === comparisonRequest) {
      comparing = false;
      updateComparisonControls();
    }
  }
});

function reportHTML(item) {
  const report = item.result;
  if (!report) {
    const message = item.error ? 'Повторите проверку, чтобы получить отчёт.' : 'Отчёт появится после проверки.';
    return `<div class="card empty-state"><strong>Отчёт пока недоступен</strong><p>${message}</p></div>`;
  }

  const symbols = { ok: 'check', review: 'search', issue: 'alert' };
  const labels = { ok: 'Найдено', review: 'Проверить', issue: 'Ошибка' };
  const endpoint = '/api/documents/' + encodeURIComponent(item.id) + '/report';
  const checks = report.checks.map((check, index) => `
    <div class="check">
      <div class="check-heading"><h3>${escapeHtml(check.label)}</h3><span class="badge ${escapeHtml(check.status)}">${icon(symbols[check.status] || 'help')}${labels[check.status]}</span></div>
      <p class="check-value">${escapeHtml(check.value || 'Не найдено')}</p>
      <p class="check-message">${escapeHtml(check.message)}</p>
      ${check.evidence ? '<blockquote>«' + escapeHtml(check.evidence) + '»</blockquote>' : ''}
      ${jumpButton(check, index)}
    </div>`).join('');
  const contradictions = report.inconsistencies.map((item, index) => `<p>${escapeHtml(item.description)}</p><blockquote>«${escapeHtml(item.evidence)}»</blockquote>${jumpButton(item, report.checks.length + index)}`).join('');
  const uncertainties = report.uncertainties.map(value => '<p>' + escapeHtml(value) + '</p>').join('');
  return `
    <div class="report-ready">
      <section class="card report-card">
        <div class="report-heading"><h2>Результат проверки</h2><span class="badge review">${icon('search')}Сверьте с оригиналом</span></div>
        <p class="report-subtitle">${escapeHtml(report.model)} · ${escapeHtml(item.seconds)} сек.</p>
        ${report.document_type_label ? '<p class="report-subtitle"><strong>Вид документа</strong> · ' + escapeHtml(report.document_type === 'other' ? 'Прочее или не определён' : report.document_type_label) + '</p>' : ''}
        ${report.ocr ? '<p class="report-subtitle ocr-config"><strong>OCR этого отчёта</strong><br>' + escapeHtml(report.ocr) + '</p>' : ''}
        <div class="download-row"><a class="text-button" href="#lawyer/${encodeURIComponent(item.id)}">Обсудить с ИИ-юристом</a><a class="text-button" href="${endpoint}" download>${icon('download')}Скачать отчёт · TXT</a><a class="text-button" href="${endpoint}?format=json" download>${icon('download')}Скачать JSON</a></div>
        <div class="score-row"><div><strong>${escapeHtml(report.summary.ok)}</strong>без ошибок</div><div><strong class="amber">${escapeHtml(report.summary.review)}</strong>проверить вручную</div><div><strong class="red">${escapeHtml(report.summary.issue)}</strong>ошибок</div></div>
        ${report.document_type_label ? '<h2 class="report-plan">План проверки</h2>' : ''}
        ${checks || '<p>Числовых дат и поддерживаемых расчётов не найдено. Проверьте читаемость текста и наличие OCR.</p>'}
        <p class="report-bottom">${escapeHtml(report.notice)}</p>
      </section>
      ${report.basic ? uncertainties : `<section class="card extra-card"><h2>Возможные противоречия</h2>${contradictions || '<p>Модель не обнаружила явных противоречий.</p>'}${uncertainties ? '<h2>Что не удалось прочитать уверенно</h2>' + uncertainties : ''}</section>`}
    </div>`;
}

async function openDocument(id, focus) {
  activeId = id;
  detailSignature = '';
  $('document-name').textContent = 'Загружаем документ…';
  $('document-meta').textContent = '';
  $('preview').innerHTML = '';
  $('preview').dataset.key = '';
  $('report').innerHTML = '';
  $('processing').classList.add('hidden');
  $('detail-error').classList.add('hidden');
  $('original-link').classList.add('hidden');
  $('retry-button').disabled = true;
  $('delete-button').disabled = true;
  showPage('detail', focus);
  await refreshDetail();
}

async function refreshDetail() {
  const id = activeId;
  if (!id || page !== 'detail') return;
  const request = ++detailRequest;
  try {
    const item = await api('/documents/' + encodeURIComponent(id));
    if (activeId !== id || request !== detailRequest) return;
    const signature = JSON.stringify(item);
    if (signature === detailSignature) return;
    detailSignature = signature;
    $('document-name').textContent = item.name;
    const mode = { vision: 'Анализ изображения', text: 'Анализ текста' }[item.mode] || stateLabels[item.status];
    $('document-meta').textContent = [formatDate(item.created), formatSize(item.size), mode].join(' · ');
    const pending = item.status === 'queued' || item.status === 'running';
    const supported = supportedExtensions.has(item.extension);
    $('processing').classList.toggle('hidden', !pending);
    $('processing-phase').textContent = item.phase;
    $('retry-button').dataset.options = new URLSearchParams({
      basic: item.result?.basic ?? false, align: item.result?.align ?? true
    });
    $('retry-button').disabled = !supported || pending || mutation;
    $('delete-button').disabled = pending || mutation;
    $('detail-error').classList.toggle('hidden', !item.error);
    $('detail-error').textContent = item.error || '';

    const url = '/api/documents/' + encodeURIComponent(item.id) + '/file';
    const textPreview = ['.docx', '.odt', '.xlsx', '.csv', '.txt'].includes(item.extension);
    $('original-label').textContent = textPreview ? 'Скачать оригинал' : 'Открыть файл';
    $('original-link').href = url;
    $('original-link').classList.toggle('hidden', !supported || !item.mode);
    const previewKey = [item.id, item.mode, item.extension, item.status].join('|');
    $('preview-title').textContent = textPreview ? 'Текст документа' : (item.result?.pages ? 'Просмотр' : 'Оригинал');
    if ($('preview').dataset.key !== previewKey) {
      $('preview').dataset.key = previewKey;
      if (!supported) {
        $('preview').innerHTML = '<div class="empty-state"><p>Этот формат больше не поддерживается. Готовый отчёт доступен в истории.</p></div>';
      } else if (!item.mode) {
        $('preview').innerHTML = '<div class="empty-state"><p>Предпросмотр появится после чтения файла.</p></div>';
      } else if (textPreview) {
        $('preview').innerHTML = '<pre class="text-preview"></pre>';
        $('preview').firstChild.textContent = item.extracted_text || 'Готовим текст документа…';
      } else if (item.extension === '.pdf') {
        $('preview').innerHTML = '<iframe title="Оригинал документа в PDF" src="' + url + '#toolbar=0"></iframe>';
      } else {
        $('preview').innerHTML = '<img alt="Загруженный документ" src="' + url + '">';
      }
    }
    $('report').innerHTML = reportHTML(item);
    if (item.result?.pages) mountViewer(item);
  } catch (error) {
    if (activeId === id && request === detailRequest) {
      detailSignature = '';
      $('detail-error').textContent = error.message;
      $('detail-error').classList.remove('hidden');
    }
  }
}

$('back-button').addEventListener('click', () => { location.hash = 'history'; });
$('retry-button').addEventListener('click', async () => {
  const id = activeId;
  if (!id || mutation) return;
  mutation = true;
  $('retry-button').disabled = true;
  $('delete-button').disabled = true;
  try {
    await api('/documents/' + encodeURIComponent(id) + '/retry?' + $('retry-button').dataset.options, { method: 'POST' });
    refreshList().catch(() => {});
  } catch (error) {
    toast(error.message);
  } finally {
    mutation = false;
    if (activeId === id) detailSignature = '';
    await refreshDetail();
  }
});

$('delete-button').addEventListener('click', () => $('delete-dialog').showModal());
$('cancel-delete').addEventListener('click', () => $('delete-dialog').close());
$('confirm-delete').addEventListener('click', async () => {
  const id = activeId;
  if (!id || mutation) return;
  mutation = true;
  $('confirm-delete').disabled = true;
  try {
    await api('/documents/' + encodeURIComponent(id), { method: 'DELETE' });
    $('delete-dialog').close();
    if (activeId === id) location.hash = 'history';
    toast('Документ и отчёт удалены.');
    refreshList().catch(() => {});
  } catch (error) {
    toast(error.message);
  } finally {
    mutation = false;
    $('confirm-delete').disabled = false;
  }
});

let ticks = 0;
async function poll() {
  const [history] = await Promise.allSettled([refreshList(), refreshDetail()]);
  if (history.status === 'rejected' && !listSignature) {
    $('compare-status').textContent = 'Не удалось загрузить историю. Повторяем запрос…';
  }
  if (++ticks % 8 === 0) await refreshStatus();
  setTimeout(poll, 2500);
}
route();
refreshStatus();
poll();
