import json

import pytest
from test_task import create_user_and_get_token

from cli import api_client, offline


def test_versions_reject_stale_update_delete_restore(client):
    headers = create_user_and_get_token(client)
    task = client.post("/v1/tasks", headers=headers, json={"task_title": "Original"}).json()
    path = f"/v1/tasks/{task['id']}"
    assert task["version"] == 1
    changed = client.put(
        path, headers=headers, json={"title": "Other device", "expected_version": 1}
    )
    assert changed.json()["version"] == 2
    assert (
        client.put(
            path, headers=headers, json={"title": "Stale", "expected_version": 1}
        ).status_code
        == 409
    )
    assert client.delete(path + "?expected_version=1", headers=headers).status_code == 409
    assert client.get(path, headers=headers).json()["title"] == "Other device"
    assert client.delete(path + "?expected_version=2", headers=headers).status_code == 204
    assert client.get(path + "?deleted=true", headers=headers).json()["version"] == 3
    assert client.post(path + "/restore?expected_version=2", headers=headers).status_code == 409
    restored = client.post(path + "/restore?expected_version=3", headers=headers)
    assert restored.json()["version"] == 4


@pytest.fixture
def offline_account(monkeypatch, tmp_path):
    monkeypatch.setattr(offline, "_credentials", lambda: ("token", "conflict-tests"))
    monkeypatch.setenv("FLUNKY_DATA_DIR", str(tmp_path))
    return {"id": 7, "title": "Cached", "version": 1, "is_completed": False}


def seed_queue(task):
    with offline.database() as db:
        offline._put(db, {**task, "title": "Local edit"})
        db.execute(
            "INSERT INTO outbox(method,task_id,payload) VALUES (?,?,?)",
            ("PUT", 7, json.dumps({"title": "Local edit", "_expected_version": 1})),
        )


def test_conflict_preserves_local_queue_and_accept_server(offline_account, monkeypatch):
    seed_queue(offline_account)

    def remote(method, path, payload=None, params=None):
        if method == "PUT":
            raise api_client.APIError("Stale task", 409)
        return {**offline_account, "title": "Server edit", "version": 2}

    monkeypatch.setattr(offline, "_remote", remote)
    with pytest.raises(api_client.APIError, match="queued changes are preserved"):
        offline.sync()
    with offline.database() as db:
        assert db.execute("SELECT count(*) FROM outbox").fetchone()[0] == 1
        assert (
            json.loads(db.execute("SELECT data FROM tasks").fetchone()[0])["title"] == "Local edit"
        )
    assert offline.sync(accept_server=7)["pending"] == 0
    with offline.database() as db:
        assert (
            json.loads(db.execute("SELECT data FROM tasks").fetchone()[0])["title"] == "Server edit"
        )


def test_explicit_retry_rebases_and_chains_versions(offline_account, monkeypatch):
    seed_queue(offline_account)
    with offline.database() as db:
        db.execute(
            "INSERT INTO outbox(method,task_id,payload) VALUES (?,?,?)",
            ("PUT", 7, json.dumps({"is_completed": True, "_expected_version": 1})),
        )
    versions = []

    def remote(method, path, payload=None, params=None):
        if method == "GET":
            return {**offline_account, "version": 5}
        versions.append(payload["_expected_version"])
        return {**offline_account, "version": payload["_expected_version"] + 1}

    monkeypatch.setattr(offline, "_remote", remote)
    assert offline.sync(retry_local=7)["synced"] == 2
    assert versions == [5, 6]


def test_old_queue_requires_explicit_resolution(offline_account, monkeypatch):
    with offline.database() as db:
        db.execute("INSERT INTO outbox(method,task_id,payload) VALUES (?,?,?)", ("DELETE", 7, "{}"))
    monkeypatch.setattr(
        offline, "_remote", lambda *a, **kw: pytest.fail("must not replay old queue")
    )
    with pytest.raises(api_client.APIError, match="without a base version"):
        offline.sync()


def test_remote_transmits_versions_for_updates_and_deletes(
    offline_account, monkeypatch, respx_mock
):
    from cli import config, settings

    monkeypatch.setattr(config, "load_token", lambda: "token")
    monkeypatch.setattr(settings, "api_url", lambda: "http://test")
    put = respx_mock.put("http://test/v1/tasks/7", params={"expected_version": 3}).respond(
        200, json={**offline_account, "version": 4}
    )
    offline._remote("PUT", "/7", {"title": "Edit", "_expected_version": 3})
    assert json.loads(put.calls[0].request.content)["expected_version"] == 3
    delete = respx_mock.delete("http://test/v1/tasks/7", params={"expected_version": 4}).respond(
        204
    )
    offline._remote("DELETE", "/7", {"_expected_version": 4})
    assert delete.called


@pytest.mark.asyncio
async def test_simultaneous_writes_are_detected(tmp_path):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.orm.exc import StaleDataError

    from backend.models import Base, Task, User

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'race.db'}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    try:
        async with factory() as seed:
            user = User(username="race", email="race@example.com", hashed_password="test")
            seed.add(user)
            await seed.flush()
            task = Task(title="Original", user_id=user.id)
            seed.add(task)
            await seed.commit()
            task_id = task.id
        async with factory() as first, factory() as second:
            a = await first.get(Task, task_id)
            b = await second.get(Task, task_id)
            a.title = "First writer"
            await first.commit()
            b.title = "Stale writer"
            with pytest.raises(StaleDataError):
                await second.commit()
        async with factory() as check:
            assert (await check.get(Task, task_id)).title == "First writer"
    finally:
        await engine.dispose()


def test_server_inspection_preserves_pending_cache(offline_account, monkeypatch):
    seed_queue(offline_account)
    monkeypatch.setattr(
        offline,
        "_remote",
        lambda *a, **kw: {**offline_account, "title": "Server edit", "version": 2},
    )
    remote, cached = offline.get_task(7, server=True)
    assert remote["title"] == "Server edit" and not cached
    local, cached = offline.get_task(7)
    assert local["title"] == "Local edit" and cached


def test_new_offline_task_delete_and_restore_chain_versions(offline_account, monkeypatch):
    def disconnected(*args, **kwargs):
        raise api_client.APIError("Can't reach server")

    monkeypatch.setattr(offline, "_remote", disconnected)
    task, _ = offline.add_task({"task_title": "Temporary"})
    offline.mutate(task["id"], {}, action="delete")
    offline.undo()
    calls = []

    def remote(method, path, payload=None, params=None):
        calls.append((method, path, payload.get("_expected_version")))
        if method == "POST" and path == "":
            return {**offline_account, "id": 42, "version": 1}
        if method == "DELETE":
            return None
        return {**offline_account, "id": 42, "version": 3}

    monkeypatch.setattr(offline, "_remote", remote)
    assert offline.sync()["synced"] == 3
    assert calls == [("POST", "", None), ("DELETE", "/42", 1), ("POST", "/42/restore", 2)]


def test_synced_deletion_keeps_version_for_undo(offline_account, monkeypatch):
    with offline.database() as db:
        offline._put(db, {**offline_account, "deleted_at": "2026-11-30T12:00:00Z"})
        db.execute(
            "INSERT INTO outbox(method,task_id,payload) VALUES (?,?,?)",
            ("DELETE", 7, json.dumps({"_expected_version": 1})),
        )
        db.execute(
            "INSERT INTO history(task_id,payload,action) VALUES (?,?,?)",
            (7, json.dumps(offline_account), "delete"),
        )

    def remote(method, path, payload=None, params=None):
        if method == "DELETE":
            return None
        assert payload["_expected_version"] == 2
        return {**offline_account, "version": 3}

    monkeypatch.setattr(offline, "_remote", remote)
    offline.sync()
    restored, cached = offline.undo()
    assert restored["version"] == 3 and not cached
