import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import app as server
from backend.lawyer import LM_URL


@pytest.fixture
def client():
    return TestClient(server.app, headers={'X-Doccheck-Client': '1'})


def test_lawyer_uses_selected_document_and_bounds_history(client, monkeypatch):
    item = {'status': 'done', 'extracted_text': 'Текст' * 2000, 'result': {'basic': True}}
    monkeypatch.setattr(server, 'get_record', lambda doc_id: {'doc': item}[doc_id])

    async def respond(self, url, *, headers, json):
        assert url == LM_URL + '/v1/chat/completions'
        messages = json['messages']
        assert [message['role'] for message in messages] == ['system', 'user']
        assert 'Вопрос' in messages[1]['content']
        assert 'Текст' * 1600 in messages[1]['content']
        assert 'Текст' * 1601 not in messages[1]['content']
        assert 'ранее' not in messages[1]['content']
        return httpx.Response(200, request=httpx.Request('POST', url),
                              json={'choices': [{'message': {'content': ' Ответ '}}]})

    monkeypatch.setattr(httpx.AsyncClient, 'post', respond)
    history = [{'role': 'user', 'content': 'ранее'}, {'role': 'assistant', 'content': 'Я' * 6000}]
    response = client.post('/api/lawyer', json={'question': 'Вопрос', 'jurisdiction': 'РФ',
                                                'document_id': 'doc', 'history': history})
    assert response.status_code == 200
    assert response.json()['answer'].endswith('\n\nОтвет')


@pytest.mark.parametrize('bad', [
    {'history': [{'role': 'system', 'content': 'test'}]}, {'question': ' '},
    {'question': 'a' * 3001}, {'jurisdiction': ''},
])
def test_invalid_input(client, bad):
    data = {'question': 'Вопрос', 'jurisdiction': 'РФ', **bad}
    assert client.post('/api/lawyer', json=data).status_code == 422


@pytest.mark.parametrize('status', ['running', 'done'])
def test_unreadable_document(client, monkeypatch, status):
    monkeypatch.setattr(server, 'get_record', lambda _: {'status': status, 'result': {'checks': []}})
    response = client.post('/api/lawyer', json={'question': 'Вопрос', 'jurisdiction': 'РФ', 'document_id': 'doc'})
    assert response.status_code == 409


@pytest.mark.parametrize('error,code', [(httpx.ConnectError, 503), (httpx.ReadTimeout, 504), (ValueError, 502)])
def test_lawyer_errors(client, monkeypatch, error, code):
    async def fail(self, url, **kwargs):
        data = json.loads(kwargs['json']['messages'][1]['content'])
        assert data == {'question': 'Вопрос', 'jurisdiction': 'РФ', 'history': []}
        raise error('private details')

    monkeypatch.setattr(httpx.AsyncClient, 'post', fail)
    response = client.post('/api/lawyer', json={'question': 'Вопрос', 'jurisdiction': 'РФ'})
    assert response.status_code == code
    assert 'private details' not in response.text
