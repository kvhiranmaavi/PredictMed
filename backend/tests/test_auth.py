import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core import auth
from app.db import Base, get_db
from app.db.models import UserAccount
from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'auth.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    def override_db():
        with factory() as session:
            yield session
    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(auth, 'JWT_SECRET', 'test-secret-long-enough-for-tests')
    with TestClient(app) as test_client:
        yield test_client, factory
    app.dependency_overrides.clear()
    engine.dispose()


def test_registration_login_me_and_duplicate(client):
    client, factory = client
    payload = {'username':'doc1','password':'valid-password-123','role':'doctor'}
    assert client.post('/api/v1/auth/register', json=payload).status_code == 201
    assert client.post('/api/v1/auth/register', json=payload).status_code == 409
    from app.db.models import UserAccount
    with factory() as session:
        user = session.get(UserAccount, 'doc1')
        assert user.password_hash != payload['password']
    token = client.post('/api/v1/auth/login', json={'username':'doc1','password':payload['password']})
    assert token.status_code == 200
    assert client.get('/api/v1/auth/me', headers={'Authorization':'Bearer '+token.json()['access_token']}).json() == {'username':'doc1','role':'doctor'}
    assert client.post('/api/v1/auth/login', json={'username':'doc1','password':'wrong-password'}).status_code == 401


def test_missing_invalid_expired_tokens_and_roles(client):
    client, _factory = client
    assert client.get('/api/v1/auth/me').status_code == 401
    assert client.get('/api/v1/auth/me', headers={'Authorization':'Bearer invalid'}).status_code == 401
    assert client.post('/api/v1/auth/register', json={'username':'ana','password':'valid-password-123','role':'analyst'}).status_code == 201
    token = client.post('/api/v1/auth/login', json={'username':'ana','password':'valid-password-123'}).json()['access_token']
    assert client.get('/api/v1/patients', headers={'Authorization':'Bearer '+token}).status_code == 403
    assert client.get('/api/v1/patients/search?q=ana', headers={'Authorization':'Bearer '+token}).status_code == 403
    assert client.get('/api/v1/patients/unknown', headers={'Authorization':'Bearer '+token}).status_code == 403
    monkeypatch_token = auth.create_access_token
    auth.JWT_ACCESS_MINUTES = -1
    expired = monkeypatch_token('ana', 'analyst')
    auth.JWT_ACCESS_MINUTES = 30
    assert client.get('/api/v1/auth/me', headers={'Authorization':'Bearer '+expired}).status_code == 401
    assert client.post('/api/v1/auth/register', json={'username':'root','password':'valid-password-123','role':'admin'}).status_code == 422
