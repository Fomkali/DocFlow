import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.accounts import configure, install_accounts


def test_workspace_access(tmp_path):
    app = FastAPI()
    install_accounts(app, tmp_path)

    @app.api_route('/api/documents', methods=['GET', 'DELETE'])
    def documents():
        return []

    path = tmp_path / 'accounts.sqlite3'
    password = 'example-password'
    with TestClient(app) as client:
        assert client.get('/api/session').json() == {'enabled': False}
        assert client.get('/api/documents').status_code == 200
        with pytest.raises(ValueError):
            configure(path, 'member', 'staff', password)
        assert not path.exists()
        configure(path, 'owner', 'admin', password)
        configure(path, 'member', 'staff', password)
        with pytest.raises(ValueError):
            configure(path, 'owner', 'staff', password)
        assert client.get('/api/documents').status_code == 401
        assert client.post('/api/session', json={'username': 'owner', 'password': 'wrong'}).status_code == 401
        for username, role, status in [('member', 'staff', 403), ('owner', 'admin', 200)]:
            response = client.post('/api/session', json={'username': username, 'password': password})
            assert response.status_code == 200
            assert 'HttpOnly' in response.headers['set-cookie']
            assert client.get('/api/session').json()['role'] == role
            assert client.get('/api/documents').status_code == 200
            assert client.delete('/api/documents').status_code == status
            if role == 'staff':
                configure(path, username, role, password + '2')
            else:
                assert client.delete('/api/session').status_code == 200
            assert client.get('/api/documents').status_code == 401
