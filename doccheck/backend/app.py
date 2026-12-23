from collections import Counter
from .pages import annotate
import json
import logging
import os
import sqlite3
import threading
import time
import uuid
import base64
import binascii
import hmac
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .office import TEXT_TYPES
from .accounts import install_accounts
from .documents import FILE_TYPES, MAX_BYTES, SUPPORTED_FORMATS, ocr_status, prepare_document
from .engine import date_status, DOCUMENT_PLANS, MODEL, extract, make_report, model_status
from .lawyer import LawyerRequest, consult

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get('DOCCHECK_DATA_DIR', ROOT / 'data'))
DATA.mkdir(parents=True, exist_ok=True)
UPLOADS = DATA / 'uploads'
UPLOADS.mkdir(exist_ok=True)
DB = DATA / 'history.sqlite3'
executor = ThreadPoolExecutor(max_workers=1)
queue_lock = threading.Lock()
log = logging.getLogger('doccheck')


def db():
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, extension TEXT NOT NULL,
            size INTEGER NOT NULL, created TEXT NOT NULL, status TEXT NOT NULL,
            phase TEXT NOT NULL, error TEXT, extracted_text TEXT, mode TEXT,
            result TEXT, seconds REAL, model TEXT NOT NULL)''')
        c.execute("""CREATE TABLE IF NOT EXISTS pages (
            document TEXT, version TEXT, number INTEGER, image BLOB, PRIMARY KEY(document,number))""")
        c.execute("UPDATE documents SET status='error', phase='Прервано', error='Сервер был перезапущен. Повторите проверку.' WHERE status IN ('queued','running')")


@asynccontextmanager
async def lifespan(app):
    init_db()
    yield
    executor.shutdown(wait=False, cancel_futures=True)


app = FastAPI(title='Документ — локальная проверка', docs_url=None, redoc_url=None, lifespan=lifespan)


install_accounts(app, DATA)


@app.middleware('http')
async def local_only(request: Request, call_next):
    host = request.headers.get('host', '')
    remote = None
    remote_file = DATA / 'remote.json'
    try:
        remote = json.loads(remote_file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        pass
    is_remote = bool(remote and re.fullmatch(r'[a-z0-9-]+\.trycloudflare\.com', host) and hmac.compare_digest(host, remote.get('host', '')))
    if host not in {'127.0.0.1:8000', 'localhost:8000', 'testserver'} and not is_remote:
        return JSONResponse({'detail': 'Доступ разрешён только через localhost:8000.'}, status_code=403)
    origin = request.headers.get('origin')
    if origin and origin != ('https://' if is_remote else 'http://') + host:
        return JSONResponse({'detail': 'Запрос с другого сайта запрещён.'}, status_code=403)
    # With a tunnel active, protect local Host headers as well: reverse proxies
    # can forward a client-controlled Host. Only the local readiness probe is public.
    if remote and remote.get('public') is not True and (is_remote or request.url.path != '/api/health'):
        valid = False
        try:
            kind, encoded = request.headers.get('authorization', '').split(' ', 1)
            credentials = base64.b64decode(encoded, validate=True).decode('utf-8')
            valid = kind.lower() == 'basic' and hmac.compare_digest(credentials, 'doccheck:' + remote['password'])
        except (ValueError, KeyError, UnicodeError, binascii.Error):
            pass
        if not valid:
            return Response('Требуется пароль доступа.', status_code=401, headers={'WWW-Authenticate': 'Basic realm="Doccheck", charset="UTF-8"', 'Cache-Control':'no-store'})
    if request.method in {'POST', 'DELETE', 'PUT', 'PATCH'}:
        if request.headers.get('x-doccheck-client') != '1':
            return JSONResponse({'detail': 'Откройте приложение и повторите действие.'}, status_code=403)
    if request.headers.get('content-length', '').isdigit() and int(request.headers['content-length']) > MAX_BYTES + 65536:
        return JSONResponse({'detail': 'Максимальный размер файла — 50 МБ.'}, status_code=413)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; frame-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'self'"
    return response


def get_record(doc_id):
    with db() as c:
        row = c.execute('SELECT * FROM documents WHERE id=?', (doc_id,)).fetchone()
    if not row:
        raise HTTPException(404, 'Документ не найден.')
    item = dict(row)
    item['result'] = json.loads(item['result']) if item['result'] else None
    return item


def update(doc_id, **values):
    with db() as c:
        c.execute('UPDATE documents SET ' + ','.join(k + '=?' for k in values) + ' WHERE id=?', [*values.values(), doc_id])


def worker(doc_id, align=True, basic=False):
    start = time.monotonic()
    try:
        item = get_record(doc_id)
        update(doc_id, status='running', phase='Читаем документ')
        document = prepare_document(UPLOADS / (doc_id + item['extension']), align=align)
        text = document['text']
        if document.get('ocr_text'):
            text = '\n\n'.join(
                page.strip() or ocr for page, ocr in zip(document['page_texts'], document['page_ocr'])
            ).strip()
        update(doc_id, extracted_text=text, mode=document['mode'], phase='Проверяем документ')
        if basic:
            report = dict(checks=[], inconsistencies=[], uncertainties=[], model='Без Qwen',
                          document_type_label='Даты и расчёты', ocr=document['ocr_engine'],
                          notice='Проверены числовые даты и расчёты в распознанном тексте. Поля и подписи без Qwen не анализируются.')
            for index, page in enumerate(document['layout']):
                text = ' '.join(word[0] for word in page['words'])
                for date in re.findall(r'(?<!\d)\d{1,2}[./-]\d{1,2}[./-]\d{4}(?!\d)', text):
                    status, message = date_status(date)
                    report['checks'].append(dict(key='date', label='Дата', page=index, status=status,
                                                 value=date, evidence=date, message=message))
                if not text.strip():
                    report['uncertainties'].append(f'Стр. {index+1} — нет текста для проверки.')
        else:
            report = make_report(extract(document), document)
        if item['extension'] in TEXT_TYPES:
            report['notice'] += ' Показана текстовая версия без исходной вёрстки, изображений и подписей.'
            if item['extension'] == '.xlsx':
                report['notice'] += ' Формулы показаны без вычисления.'
        annotate(report, document['layout'])
        version = uuid.uuid4().hex
        report.update(version=version, basic=basic, align=align)
        with db() as c:
            c.execute('DELETE FROM pages WHERE document=?', (doc_id,))
            for index, url in enumerate(document['images']):
                c.execute('INSERT INTO pages VALUES (?,?,?,?)',
                          (doc_id, version, index, base64.b64decode(url.partition(',')[2])))
            c.execute("UPDATE documents SET result=?, status='done', phase='Готово', seconds=?, error=NULL WHERE id=?",
                      (json.dumps(report, ensure_ascii=False), round(time.monotonic() - start, 1), doc_id))
    except Exception as ex:
        log.exception('Check failed: %s', doc_id)
        message = str(ex) if isinstance(ex, ValueError) else 'Не удалось прочитать файл или обработать ответ. Проверьте файл и повторите попытку.'
        update(doc_id, status='error', phase='Не удалось проверить', error=message[:1000], seconds=round(time.monotonic() - start, 1))


@app.post('/api/lawyer')
async def lawyer(request: LawyerRequest):
    item = get_record(request.document_id) if request.document_id else None
    if item and (item['status'] != 'done' or not item['result']):
        raise HTTPException(409, 'Дождитесь готовности отчёта по выбранному документу.')
    return {'answer': await consult(request, item)}


@app.get('/api/health')
def health():
    return {'ok': True, 'service': 'doccheck', 'version': '1.0', 'public_mode': os.environ.get('DOCCHECK_PUBLIC') == '1'}


@app.get('/api/status')
def status():
    result = model_status()
    result['ocr'] = ocr_status()
    result['document_plans'] = [
        {'label': label, 'checks': list(fields.values())} for label, fields in DOCUMENT_PLANS.values()
    ]
    with db() as c:
        result['pending'] = c.execute("SELECT count(*) FROM documents WHERE status IN ('queued','running')").fetchone()[0]
    return result


@app.get('/api/documents')
def documents():
    with db() as c:
        rows = c.execute('SELECT id,name,extension,size,created,status,phase,error,seconds FROM documents ORDER BY created DESC LIMIT 200').fetchall()
    return [dict(row) for row in rows]


@app.get('/api/comparison')
def compare_documents(left: str, right: str):
    if left == right:
        raise HTTPException(422, 'Выберите два разных документа.')
    with db() as c:
        rows = c.execute('SELECT id,name,status,result FROM documents WHERE id IN (?,?)', (left, right)).fetchall()
    if len(rows) != 2:
        raise HTTPException(404, 'Один из документов не найден в истории.')
    by_id = {row['id']: row for row in rows}
    left_item, right_item = by_id[left], by_id[right]
    if any(row['status'] != 'done' or not row['result'] for row in rows):
        raise HTTPException(409, 'Дождитесь готовности обоих отчётов.')

    left_report = json.loads(left_item['result'])
    right_report = json.loads(right_item['result'])
    if left_report.get('basic') or right_report.get('basic'):
        raise HTTPException(422, 'Выберите два полных отчёта. В базовом режиме поля не извлекаются.')
    # Older reports without a type used the employment plan.
    kind = left_report.get('document_type', 'employment')
    if kind != right_report.get('document_type', 'employment'):
        raise HTTPException(422, 'Выберите два документа одного вида.')
    if kind == 'other' or kind not in DOCUMENT_PLANS:
        raise HTTPException(422, 'Сравнение доступно для документов с определённым видом.')

    plan_label, fields = DOCUMENT_PLANS[kind]
    left_checks, right_checks = (
        {check['key']: check for check in report['checks']} for report in (left_report, right_report)
    )
    result = []
    for key, label in fields.items():
        if key == 'signature':
            continue
        first, second = left_checks.get(key, {}), right_checks.get(key, {})
        first_value, second_value = first.get('value'), second.get('value')
        first_text = ' '.join((first_value or '').split())
        second_text = ' '.join((second_value or '').split())
        state = 'review'
        if first_text and second_text and first.get('status') == second.get('status') == 'ok':
            state = 'equal' if first_text == second_text else 'different'
        result.append({
            'key': key, 'label': label, 'state': state,
            'left': {'value': first_value, 'evidence': first.get('evidence')},
            'right': {'value': second_value, 'evidence': second.get('evidence')},
        })
    return {
        'document_type_label': plan_label,
        'left': {'id': left, 'name': left_item['name']},
        'right': {'id': right, 'name': right_item['name']},
        'fields': result,
    }


@app.post('/api/documents', status_code=202)
def upload(file: UploadFile = File(...), align: bool = True, basic: bool = False):
    name = Path((file.filename or 'документ').replace('\\', '/')).name[:180]
    extension = Path(name).suffix.lower()
    if extension not in FILE_TYPES:
        raise HTTPException(415, SUPPORTED_FORMATS)
    content = file.file.read(MAX_BYTES + 1)
    if not content:
        raise HTTPException(400, 'Файл пуст.')
    if len(content) > MAX_BYTES:
        raise HTTPException(413, 'Размер файла превышает 50 МБ.')
    with queue_lock:
        with db() as c:
            count = c.execute("SELECT count(*) FROM documents WHERE status IN ('queued','running')").fetchone()[0]
        if count >= 5:
            raise HTTPException(429, 'В очереди уже 5 документов. Дождитесь завершения проверки.')
        doc_id = uuid.uuid4().hex
        path = UPLOADS / (doc_id + extension)
        path.write_bytes(content)
        try:
            with db() as c:
                c.execute('INSERT INTO documents (id,name,extension,size,created,status,phase,model) VALUES (?,?,?,?,?,?,?,?)',
                          (doc_id, name, extension, len(content), datetime.now(timezone.utc).isoformat(), 'queued', 'В очереди', MODEL))
        except Exception:
            path.unlink(missing_ok=True)
            raise
        executor.submit(worker, doc_id, align, basic)
    return {'id': doc_id}


@app.get('/api/documents/{doc_id}')
def document(doc_id: str):
    return get_record(doc_id)


@app.get('/api/documents/{doc_id}/file')
def original(doc_id: str):
    item = get_record(doc_id)
    extension = item['extension']
    if extension not in FILE_TYPES:
        raise HTTPException(415, SUPPORTED_FORMATS)
    # Never serve unvalidated uploads inline.
    if not item['mode']:
        raise HTTPException(409, 'Документ ещё не прочитан или имеет неподдерживаемое содержимое.')
    return FileResponse(UPLOADS / (doc_id + extension), media_type=FILE_TYPES[extension], filename=item['name'], content_disposition_type='attachment' if extension in TEXT_TYPES else 'inline')


@app.post('/api/documents/{doc_id}/retry', status_code=202)
def retry(doc_id: str, align: bool = True, basic: bool = False):
    with queue_lock:
        item = get_record(doc_id)
        if item['extension'] not in FILE_TYPES:
            raise HTTPException(415, SUPPORTED_FORMATS)
        if item['status'] not in {'done', 'error'}:
            raise HTTPException(409, 'Этот документ уже проверяется.')
        with db() as c:
            count = c.execute("SELECT count(*) FROM documents WHERE status IN ('queued','running')").fetchone()[0]
        if count >= 5:
            raise HTTPException(429, 'Очередь заполнена. Дождитесь завершения проверки.')
        update(doc_id, status='queued', phase='В очереди', error=None, result=None, seconds=None)
        executor.submit(worker, doc_id, align, basic)
    return {'id': doc_id}


@app.delete('/api/documents/{doc_id}')
def delete(doc_id: str):
    with queue_lock:
        item = get_record(doc_id)
        if item['status'] in {'running', 'queued'}:
            raise HTTPException(409, 'Дождитесь завершения проверки перед удалением.')
        (UPLOADS / (doc_id + item['extension'])).unlink(missing_ok=True)
        with db() as c:
            c.execute('DELETE FROM pages WHERE document=?', (doc_id,))
            c.execute('DELETE FROM documents WHERE id=?', (doc_id,))
    return {'ok': True}


@app.get('/api/documents/{doc_id}/report')
def download_report(doc_id: str, format: str = 'txt'):
    item = get_record(doc_id)
    report = item['result']
    if not report:
        raise HTTPException(409, 'Отчёт ещё не готов.')
    if format == 'json':
        data = json.dumps(item, ensure_ascii=False, indent=2)
        mime, extension = 'application/json', 'json'
    else:
        kind = report.get('document_type', 'employment')
        heading = 'ПРОВЕРКА ЗАЯВЛЕНИЯ' if kind in {'employment', 'application'} else 'ПРОВЕРКА ДОКУМЕНТА'
        lines = [heading, item['name'], 'Модель: ' + report['model']]
        if report.get('document_type_label'):
            lines.append('План проверки: ' + report['document_type_label'])
        if report.get('ocr'):
            lines.append('OCR: ' + report['ocr'])
        lines.append('')
        for check in report['checks']:
            lines.extend([check['label'] + ': ' + (check['value'] or 'Не найдено'), check['message'], 'Цитата: ' + (check['evidence'] or '—'), ''])
        lines.append('ВОЗМОЖНЫЕ ПРОТИВОРЕЧИЯ')
        lines += [x['description'] + '\nЦитата: ' + x['evidence'] for x in report['inconsistencies']] or ['Не обнаружены.']
        lines += ['', 'ТРЕБУЕТ УТОЧНЕНИЯ', *report['uncertainties'], '', report['notice']]
        data, mime, extension = '\n'.join(lines), 'text/plain; charset=utf-8', 'txt'
    return Response(data.encode('utf-8'), media_type=mime, headers={'Content-Disposition': f'attachment; filename="report-{doc_id[:8]}.{extension}"'})


@app.get('/api/documents/{doc_id}/pages/{number}')
def preview(doc_id: str, number: int, version: str):
    with db() as c:
        row = c.execute('SELECT image FROM pages WHERE document=? AND version=? AND number=?',
                        (doc_id, version, number)).fetchone()
    if not row:
        raise HTTPException(404, 'Обновите страницу документа.')
    return Response(row[0], media_type='image/jpeg')


@app.get('/api/analytics')
def analytics():
    statuses, types, issues, dates = Counter(), Counter(), Counter(), Counter()
    seconds = []
    review = errors = 0
    with db() as c:
        for row in c.execute('SELECT created,status,result,seconds FROM documents'):
            statuses[row['status']] += 1
            dates[row['created'][:10]] += 1
            if not row['result']:
                continue
            report = json.loads(row['result'])
            types[report.get('document_type_label') or 'Без типа'] += 1
            if row['seconds'] is not None:
                seconds.append(row['seconds'])
            for check in report['checks']:
                if check['status'] != 'ok':
                    issues[check['label']] += 1
                    errors += check['status'] == 'issue'
                    review += check['status'] == 'review'
    return dict(total=sum(statuses.values()), statuses=statuses, types=types, issues=dict(issues.most_common(8)),
                dates=dict(sorted(dates.items())[-7:]), errors=errors, review=review,
                average=round(sum(seconds)/len(seconds), 1) if seconds else None)


app.mount('/', StaticFiles(directory=ROOT / 'frontend', html=True), name='frontend')
