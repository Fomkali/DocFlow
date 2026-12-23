'use strict';

function jumpButton(check, index) {
  return check.boxes?.length ? `<button class="text-button jump" data-index="${index}">Показать на стр. ${check.page + 1} ↗</button>` : '';
}

function mountViewer(item) {
  const { pages, version, checks, inconsistencies } = item.result;
  const endpoint = '/api/documents/' + item.id;
  const viewer = $('preview');
  const findings = checks.concat(inconsistencies);
  let focus = null;
  const sheets = [];
  viewer.innerHTML = `
    <div class="tools">
      <button class="text-button" id="zoom">Увеличить</button>
      <button class="text-button" id="show-all">Все отметки</button>
    </div><div id="sheets"></div>`;
  const container = $('sheets');
  function draw() {
    sheets.forEach(({ image, canvas }, index) => {
      if (!image.naturalWidth) return;
      const ctx = canvas.getContext('2d');
      const w = canvas.width, h = canvas.height;
      ctx.drawImage(image, 0, 0);
      function paint([x, y, right, bottom], color) {
        ctx.fillStyle = color;
        ctx.fillRect(x*w-2, y*h-2, (right-x)*w+4, (bottom-y)*h+4);
      }
      for (const check of focus ? [focus] : findings) {
        if (check.page !== index || !check.boxes) continue;
        const color = { ok: '#12ac6644', issue: '#f2292966' }[check.status] || '#ffb70066';
        check.boxes.forEach(box => paint(box, color));
      }
    });
  }

  pages.forEach((page, index) => {
    const label = document.createElement('p');
    label.textContent = 'Страница ' + (index + 1) + (page.aligned ? ' · Выровнена' : '');
    const image = new Image();
    const canvas = document.createElement('canvas');
    canvas.setAttribute('aria-label', label.textContent);
    container.append(label, canvas);
    sheets.push({ image, canvas });
    image.onload = () => {
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
      draw();
    };
    image.onerror = () => { label.textContent += ' · Обновите страницу для загрузки'; };
    image.src = endpoint + '/pages/' + index + '?version=' + version;
  });

  $('zoom').onclick = () => {
    const large = container.classList.toggle('large');
    $('zoom').textContent = large ? 'По ширине' : 'Увеличить';
  };
  $('show-all').onclick = () => { focus = null; draw(); };
  for (const button of $('report').querySelectorAll('.jump')) {
    button.onclick = () => {
      focus = findings[button.dataset.index];
      draw();
      const canvas = sheets[focus.page].canvas;
      const x = Math.min(...focus.boxes.map(box => box[0]));
      const y = Math.min(...focus.boxes.map(box => box[1]));
      const r = Math.max(...focus.boxes.map(box => box[2]));
      const b = Math.max(...focus.boxes.map(box => box[3]));
      container.classList.toggle('large', r - x < 0.48);
      $('zoom').textContent = container.classList.contains('large') ? 'По ширине' : 'Увеличить';
      const trigger = button.closest('.check, .extra-card');
      if (window.matchMedia('(max-width: 900px)').matches) {
        viewer.scrollIntoView({ block: 'center' });
      } else if (trigger) {
        trigger.scrollIntoView({ block: 'center' });
      }
      const rect = canvas.getBoundingClientRect();
      const parent = container.getBoundingClientRect();
      container.scrollBy(rect.left-parent.left + rect.width*(x+r)/2 - parent.width/2,
                         rect.top-parent.top + rect.height*(y+b)/2 - parent.height/2);
    };
  }
}

async function refreshAnalytics() {
  try {
    const data = await api('/analytics');
    const cards = [
      ['Документов', data.total], ['Готово', data.statuses.done || 0],
      ['В обработке', (data.statuses.queued || 0) + (data.statuses.running || 0)],
      ['Сбоев', data.statuses.error || 0], ['Ошибок в полях', data.errors],
      ['Сверить вручную', data.review], ['Среднее время', data.average === null ? '—' : data.average + ' с']
    ];
    function bars(title, values) {
      const max = Math.max(...Object.values(values), 1);
      const rows = Object.entries(values).map(([name,value]) =>
        `<div><span>${escapeHtml(name)}</span><b>${value}</b><progress max="${max}" value="${value}"></progress></div>`).join('');
      return `<section class="card"><h2>${title}</h2>${rows || '<p>Нет данных</p>'}</section>`;
    }
    $('metrics').innerHTML = '<div class="totals">' + cards.map(([label,value]) =>
      `<div class="card"><strong>${value}</strong>${label}</div>`).join('') + '</div><div class="charts">' +
      bars('Виды документов', data.types) + bars('Частые замечания', data.issues) +
      bars('Загрузки за 7 активных дней · UTC', data.dates) + '</div>';
  } catch (error) { $('metrics').textContent = error.message; }
}


