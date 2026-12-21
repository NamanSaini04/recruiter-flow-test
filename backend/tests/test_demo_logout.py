"""Offline demo logout behavior; no Supabase network calls."""
import time
import jwt


def test_demo_logout_revokes_only_the_current_token(client, local_app, auth_headers):
    a = auth_headers
    login = client.post("/session", json={
        "email": "demo@example.test", "password": local_app.PASSWORD
    })
    assert login.status_code == 200
    b = {"Authorization": "Bearer " + login.json()["access_token"]}
    assert a != b
    assert client.get("/clients", headers=a).status_code == 200
    assert client.get("/clients", headers=b).status_code == 200
    result = client.post("/logout", headers=a)
    assert result.status_code == 200
    assert result.json()["signed_out"] is True
    assert client.get("/clients", headers=a).status_code == 401
    assert client.get("/clients", headers=b).status_code == 200


def test_demo_logout_requires_authentication(client):
    assert client.post("/logout").status_code == 401


def test_demo_logout_rejects_expired_token(client, local_app):
    token = jwt.encode({
        "sub": local_app.DEMO_ID, "aud": "local-demo",
        "exp": int(time.time()) - 10
    }, local_app.SECRET, algorithm="HS256")
    assert client.post("/logout", headers={
        "Authorization": "Bearer " + token
    }).status_code == 401


def test_demo_logout_rejects_already_revoked_token(client, auth_headers):
    assert client.post("/logout", headers=auth_headers).status_code == 200
    assert client.post("/logout", headers=auth_headers).status_code == 401
