"""Read local document data and paginate a text-only preview for the existing viewer."""
import csv
import io
import textwrap
from datetime import date, datetime
from html import escape
from zipfile import ZipFile, BadZipFile
from xml.etree.ElementTree import ParseError

import pymupdf
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from openpyxl import load_workbook

TEXT_TYPES = {
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.odt': 'application/vnd.oasis.opendocument.text',
    '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    '.txt': 'text/plain',
    '.csv': 'text/csv',
}
MAX_CHARS = 250_000
TOO_LARGE = 'Слишком большой объём текста. Разделите документ на несколько файлов.'


def plain_rows(path):
    if path.stat().st_size > MAX_CHARS * 4:
        raise ValueError(TOO_LARGE)
    raw = path.read_bytes()
    try:
        text = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('cp1251')
    if any(ord(char) < 32 and char not in '\t\r\n\f' for char in text):
        raise ValueError('Ожидался текстовый файл. Сохраните его в кодировке UTF-8.')
    if path.suffix.lower() == '.txt':
        yield from text.splitlines()
        return
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=',;\t|')
    except csv.Error:
        dialect = csv.excel
    for row in csv.reader(io.StringIO(text), dialect):
        yield ' | '.join(row)


def cell_text(value):
    if isinstance(value, datetime) and value.time():
        return value.strftime('%d.%m.%Y %H:%M:%S')
    if isinstance(value, date):
        return value.strftime('%d.%m.%Y')
    return '' if value is None else str(value)


def sheet_rows(path):
    # Read formulas as text. Never recalculate them or resolve external links.
    book = load_workbook(path, read_only=True, keep_links=False)
    try:
        for sheet in book.worksheets:
            sheet.reset_dimensions()
            first = True
            for index, row in enumerate(sheet.iter_rows(values_only=True)):
                if index > 10000:
                    raise ValueError(TOO_LARGE)
                if any(value is not None for value in row):
                    if first:
                        yield 'Лист «' + sheet.title + '»'
                        first = False
                    yield ' | '.join(map(cell_text, row))
    finally:
        book.close()


def office_rows(path):
    ext = path.suffix.lower()
    with ZipFile(path) as archive:
        if len(archive.filelist) > 4000 or sum(i.file_size for i in archive.filelist) > 100 * 1024**2:
            raise ValueError('Документ слишком велик после распаковки. Разделите его на части.')
        if ext == '.xlsx':
            yield from sheet_rows(path)
            return
        name = 'word/document.xml' if ext == '.docx' else 'content.xml'
        if archive.getinfo(name).file_size > 16 * 1024**2:
            raise ValueError(TOO_LARGE)
        root = ElementTree.fromstring(archive.read(name))
    if ext == '.docx':
        for paragraph in root.findall('.//{*}p'):
            yield ''.join((node.text or '') if node.tag.endswith('}t') else ' '
                          for node in paragraph.iter() if node.tag.endswith(('}t', '}tab', '}br', '}cr')))
    else:
        for paragraph in root.iter():
            if paragraph.tag.endswith(('}p', '}h')):
                yield ''.join(paragraph.itertext())


def text_preview(path, max_pages):
    lines = []
    size = 0
    try:
        rows = plain_rows(path) if path.suffix.lower() in {'.csv', '.txt'} else office_rows(path)
        for row in rows:
            size += len(row) + 1
            if size > MAX_CHARS:
                raise ValueError(TOO_LARGE)
            for line in row.splitlines():
                if line.strip():
                    lines.extend(textwrap.wrap(line, width=86, break_on_hyphens=False))
    except (BadZipFile, ParseError, DefusedXmlException, KeyError, RuntimeError, UnicodeError, csv.Error, OSError) as exc:
        raise ValueError('Не удалось прочитать документ. Проверьте формат и снимите защиту паролем.') from exc
    if not lines:
        raise ValueError('В файле нет доступного текста. Для проверки сканов загрузите PDF или изображение.')
    html = '<br>'.join(escape(line) for line in lines)
    story = pymupdf.Story(html=html, user_css='body {font: 11pt sans-serif; line-height: 1.45}')
    buffer = io.BytesIO()
    with pymupdf.DocumentWriter(buffer) as writer:
        for _ in range(max_pages):
            device = writer.begin_page(pymupdf.paper_rect('a4'))
            more, _ = story.place(pymupdf.Rect(32, 32, 563, 810))
            story.draw(device)
            writer.end_page()
            if not more:
                break
        else:
            raise ValueError(f'Текст занимает больше {max_pages} страниц. Разделите файл на части.')
    return pymupdf.open(stream=buffer.getvalue(), filetype='pdf')
