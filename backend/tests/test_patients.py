import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core import auth
from app.db import Base, get_db
from app.db.models import UserAccount
from app.main import app



@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=__import__('sqlalchemy').pool.StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    def override_db():
        with factory() as session:
            yield session
    app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(auth, 'JWT_SECRET', 'patient-tests-secret-32-bytes-minimum')
    with factory.begin() as session:
        session.add_all([
            UserAccount(username='doctor-reader', password_hash='unused', role='doctor'),
            UserAccount(username='admin-reader', password_hash='unused', role='admin'),
            UserAccount(username='analyst-reader', password_hash='unused', role='analyst'),
        ])
    tokens = {
        role: auth.create_access_token(username, role)
        for role, username in [
            ('doctor', 'doctor-reader'),
            ('admin', 'admin-reader'),
            ('analyst', 'analyst-reader'),
        ]
    }
    with TestClient(app) as test_client:
        test_client.headers.update({'Authorization': 'Bearer ' + tokens['doctor']})
        yield test_client, tokens
    app.dependency_overrides.clear()
    engine.dispose()


def test_patient_endpoints_and_bounds(client):
    client, _tokens = client
    page = client.get('/api/v1/patients?offset=0&limit=2')
    assert page.status_code == 200 and len(page.json()) == 2
    assert client.get('/api/v1/patients?offset=747&limit=1').json() == []
    gender = page.json()[0]['gender']
    filtered = client.get(f'/api/v1/patients?gender={gender}&limit=10')
    assert filtered.status_code == 200 and all(p['gender'] == gender for p in filtered.json())
    member = page.json()[0]['member_key']
    patient = client.get(f'/api/v1/patients/{member}')
    assert patient.status_code == 200 and patient.json()['member_key'] == member
    history = client.get(f'/api/v1/patients/{member}/history')
    assert history.status_code == 200 and len(history.json()) == 3
    assert [x['visit_month'] for x in history.json()] == sorted(x['visit_month'] for x in history.json())
    assert client.get('/api/v1/patients/no-such-member').status_code == 404
    assert client.get('/api/v1/patients/no-such-member/history').status_code == 404
    search = client.get(f'/api/v1/patients/search?q={member}')
    assert search.status_code == 200 and all(p['member_key'] == member for p in search.json())
    for url in ('?limit=0', '?limit=201', '?offset=-1'):
        assert client.get('/api/v1/patients' + url).status_code == 422


def test_missing_dataset_returns_503(monkeypatch, tmp_path, client):
    client, _tokens = client
    from app.api import patients
    monkeypatch.setattr(patients, 'service', lambda _db: (_ for _ in ()).throw(patients.HTTPException(503)))
    assert client.get('/api/v1/patients').status_code == 503


def test_dataset_summary_regression(client):
    client, _tokens = client
    response = client.get('/api/v1/datasets/summary')
    assert response.status_code == 200
    assert response.json()['runtime_file_count'] == 2


def test_patient_list_requires_authentication(client):
    client, _tokens = client
    response = client.get('/api/v1/patients', headers={'Authorization': ''})
    assert response.status_code == 401


def test_analyst_cannot_access_any_patient_route(client):
    client, tokens = client
    headers = {'Authorization': 'Bearer ' + tokens['analyst']}
    assert client.get('/api/v1/patients', headers=headers).status_code == 403
    assert client.get('/api/v1/patients/search?q=member', headers=headers).status_code == 403
    assert client.get('/api/v1/patients/unknown', headers=headers).status_code == 403
    assert client.get('/api/v1/patients/unknown/history', headers=headers).status_code == 403


def test_admin_can_access_list_search_patient_and_history(client):
    client, tokens = client
    headers = {'Authorization': 'Bearer ' + tokens['admin']}
    listing = client.get('/api/v1/patients?limit=1', headers=headers)
    assert listing.status_code == 200 and len(listing.json()) == 1
    member = listing.json()[0]['member_key']
    assert client.get(f'/api/v1/patients/search?q={member}', headers=headers).status_code == 200
    assert client.get(f'/api/v1/patients/{member}', headers=headers).status_code == 200
    assert client.get(f'/api/v1/patients/{member}/history', headers=headers).status_code == 200
