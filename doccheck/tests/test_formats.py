from datetime import date
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from backend.documents import prepare_document


@pytest.mark.parametrize('extension', ['docx', 'odt', 'xlsx', 'txt', 'csv'])
def test_text_preview(tmp_path, extension):
    path = tmp_path / ('пример.' + extension)
    text = 'Договор № 42 от 31.02.2026'
    if extension == 'docx':
        with ZipFile(path, 'w') as archive:
            archive.writestr('word/document.xml', f'<w:document xmlns:w="urn:test"><w:body>'
                             f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    elif extension == 'odt':
        with ZipFile(path, 'w') as archive:
            archive.writestr('content.xml', f'<body xmlns:text="urn:test"><text:p>{text}</text:p></body>')
    elif extension == 'xlsx':
        book = Workbook()
        book.active.append(['Дата', date(2026, 12, 1)])
        book.create_sheet('Условия').append([text, '=1+2'])
        book.save(path)
    else:
        path.write_text(text + ';100' if extension == 'csv' else text, encoding='cp1251')
    result = prepare_document(path)
    assert result['mode'] == 'text'
    assert text in result['text']
    assert result['images'] and not result['ocr_text']
    assert '31.02.2026' in [word[0] for word in result['layout'][0]['words']]
    if extension == 'xlsx':
        assert '01.12.2026' in result['text']
        assert '=1+2' in result['text']


@pytest.mark.parametrize('extension', ['docx', 'xlsx', 'odt', 'txt'])
def test_invalid_document(tmp_path, extension):
    path = tmp_path / ('broken.' + extension)
    path.write_bytes(b'bad\x00file')
    with pytest.raises(ValueError):
        prepare_document(path)
