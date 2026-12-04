import dataclasses
import json
from unittest.mock import MagicMock

import ops
import pytest
from lightkube.core.exceptions import ApiError
from ops import testing

from charm import FastAPIDemoCharm
from migrations import Migrator

# The default Pebble layer in the application image.
# Defined in https://github.com/canonical/api_demo_server/blob/master/rockcraft.yaml
ROCK_LAYER = ops.pebble.Layer(
    {
        "services": {
            "fastapi": {
                "override": "replace",
                "summary": "FastAPI demo server",
                "command": "/bin/uvicorn api_demo_server.app:app --host 0.0.0.0 --port 8000",
                "startup": "enabled",
                "on-success": "shutdown",
                "on-failure": "shutdown",
            }
        },
    }
)


def mock_get_version(port: int):
    """Get a mock version string without executing the workload code."""
    return "0.0.1"


@pytest.fixture
def mock_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("fastapi_demo.get_version", mock_get_version)


def test_pebble_layer(mock_version):
    ctx = testing.Context(FastAPIDemoCharm)
    container = testing.Container(
        name="demo-server", can_connect=True, layers={"rock": ROCK_LAYER}
    )
    state_in = testing.State(
        containers={container},
        leader=True,
    )
    state_out = ctx.run(ctx.on.pebble_ready(container), state_in)
    # Expected plan after Pebble ready (our charm doesn't add any layers).
    expected_plan = ops.pebble.Plan(ROCK_LAYER.to_dict())

    # Check that we have the plan we expected:
    assert state_out.get_container(container.name).plan == expected_plan
    # Check the unit is active:
    assert state_out.unit_status == testing.BlockedStatus("Waiting for database relation")
    # Check the service was started:
    assert (
        state_out.get_container(container.name).service_statuses["fastapi"]
        == ops.pebble.ServiceStatus.ACTIVE
    )
    # Check the workload version is set:
    assert state_out.workload_version == "0.0.1"


def test_config_changed(mock_version):
    ctx = testing.Context(FastAPIDemoCharm)
    container = testing.Container(
        name="demo-server", can_connect=True, layers={"rocks": ROCK_LAYER}
    )
    state_in = testing.State(
        containers={container},
        config={"server-port": 8080},
        leader=True,
    )
    state_out = ctx.run(ctx.on.config_changed(), state_in)
    command = state_out.get_container(container.name).plan.services["fastapi"].command
    assert "--port 8080" in command


def test_config_changed_invalid_port(mock_version):
    ctx = testing.Context(FastAPIDemoCharm)
    container = testing.Container(
        name="demo-server", can_connect=True, layers={"rock": ROCK_LAYER}
    )
    state_in = testing.State(
        containers={container},
        config={"server-port": 22},
        leader=True,
    )
    state_out = ctx.run(ctx.on.config_changed(), state_in)
    assert state_out.unit_status == testing.BlockedStatus(
        "Invalid port number, 22 is reserved for SSH"
    )


def test_relation_data(mock_version):
    ctx = testing.Context(FastAPIDemoCharm)
    relation = testing.Relation(
        endpoint="database",
        interface="postgresql_client",
        remote_app_name="postgresql-k8s",
        remote_app_data={
            "endpoints": "example.com:5432",
            "username": "foo",
            "password": "bar",
        },
    )
    container = testing.Container(
        name="demo-server", can_connect=True, layers={"rocks": ROCK_LAYER}
    )
    state_in = testing.State(
        containers={container},
        relations={relation},
        leader=True,
    )

    state_out = ctx.run(ctx.on.relation_changed(relation), state_in)

    assert state_out.get_container(container.name).plan.services["fastapi"].environment == {
        **ROCK_LAYER.services["fastapi"].environment,
        "POSTGRESQL_DB_HOSTNAME": "example.com",
        "POSTGRESQL_DB_PORT": "5432",
        "POSTGRESQL_DB_USERNAME": "foo",
        "POSTGRESQL_DB_PASSWORD": "bar",
    }


def test_no_database_blocked(mock_version):
    ctx = testing.Context(FastAPIDemoCharm)
    container = testing.Container(
        name="demo-server", can_connect=True, layers={"rock": ROCK_LAYER}
    )
    state_in = testing.State(
        containers={container},
        leader=True,
    )

    state_out = ctx.run(ctx.on.collect_unit_status(), state_in)

    assert state_out.unit_status == testing.BlockedStatus("Waiting for database relation")


def test_get_db_info_action():
    ctx = testing.Context(FastAPIDemoCharm)
    relation = testing.Relation(
        endpoint="database",
        interface="postgresql_client",
        remote_app_name="postgresql-k8s",
        remote_app_data={
            "endpoints": "example.com:5432",
            "username": "foo",
            "password": "bar",
        },
    )
    container = testing.Container(
        name="demo-server", can_connect=True, layers={"rock": ROCK_LAYER}
    )
    state_in = testing.State(
        containers={container},
        relations={relation},
        leader=True,
    )

    ctx.run(ctx.on.action("get-db-info", params={"show-password": False}), state_in)

    assert ctx.action_results == {
        "db-host": "example.com",
        "db-port": "5432",
    }


def test_get_db_info_action_show_password():
    ctx = testing.Context(FastAPIDemoCharm)
    relation = testing.Relation(
        endpoint="database",
        interface="postgresql_client",
        remote_app_name="postgresql-k8s",
        remote_app_data={
            "endpoints": "example.com:5432",
            "username": "foo",
            "password": "bar",
        },
    )
    container = testing.Container(
        name="demo-server", can_connect=True, layers={"rock": ROCK_LAYER}
    )
    state_in = testing.State(
        containers={container},
        relations={relation},
        leader=True,
    )

    ctx.run(ctx.on.action("get-db-info", params={"show-password": True}), state_in)

    assert ctx.action_results == {
        "db-host": "example.com",
        "db-port": "5432",
        "db-username": "foo",
        "db-password": "bar",
    }


def _state(leader=True, pending=True, done=()):
    relation = testing.Relation(
        endpoint="database",
        interface="postgresql_client",
        remote_app_name="postgresql-k8s",
        remote_app_data={"endpoints": "example.com:5432", "username": "foo", "password": "bar"},
        local_app_data={"database": "names_db"},
    )
    peer = testing.PeerRelation(
        endpoint="migrations",
        local_app_data={
            "migrations-pending": "true" if pending else "false",
            "migrations-done": json.dumps(list(done)),
        },
    )
    container = testing.Container(name="demo-server", can_connect=True, layers={"rock": ROCK_LAYER})
    return testing.State(
        containers={container}, relations={relation, peer}, leader=leader
    )


def _job(succeeded=None, failed=None):
    job = MagicMock()
    job.status.succeeded = succeeded
    job.status.failed = failed
    return job


def _client(monkeypatch, jobs=None):
    """Mock lightkube; `jobs` maps job name to a Job, anything else is 404."""
    jobs = jobs or {}
    client = MagicMock()

    def get(res, name):
        if name not in jobs:
            raise ApiError(response=MagicMock(status_code=404, json=lambda: {"code": 404}))
        return jobs[name]

    client.get.side_effect = get
    monkeypatch.setattr("migrations.Client", lambda **kw: client)
    monkeypatch.setattr(Migrator, "_image", lambda self, step: f"registry/{step}:1")
    return client


def _created(client):
    return [c.args[0].metadata.name for c in client.create.call_args_list]


def _peer_data(state):
    return next(iter(state.get_relations("migrations"))).local_app_data


def test_upgrade_charm_runs_only_first_step(mock_version, monkeypatch):
    client = _client(monkeypatch)
    ctx = testing.Context(FastAPIDemoCharm)
    state_out = ctx.run(ctx.on.upgrade_charm(), _state(pending=False))
    assert _created(client) == ["fastapi-demo-migration-migration-1"]
    assert isinstance(state_out.unit_status, testing.MaintenanceStatus)


def test_next_step_starts_after_success(mock_version, monkeypatch):
    jobs = {"fastapi-demo-migration-migration-1": _job(succeeded=1)}
    client = _client(monkeypatch, jobs)
    ctx = testing.Context(FastAPIDemoCharm)
    state_out = ctx.run(ctx.on.update_status(), _state())
    assert json.loads(_peer_data(state_out)["migrations-done"]) == ["migration-1"]
    assert _created(client) == ["fastapi-demo-migration-migration-2"]


def test_all_steps_done_configures_workload(mock_version, monkeypatch):
    jobs = {"fastapi-demo-migration-migration-2": _job(succeeded=1)}
    _client(monkeypatch, jobs)
    ctx = testing.Context(FastAPIDemoCharm)
    state_out = ctx.run(ctx.on.update_status(), _state(done=["migration-1"]))
    assert _peer_data(state_out)["migrations-pending"] == "false"
    assert "fastapi" in state_out.get_container("demo-server").plan.services


def test_failure_blocks_and_resumes_at_failed_step(mock_version, monkeypatch):
    jobs = {"fastapi-demo-migration-migration-2": _job(failed=1)}
    client = _client(monkeypatch, jobs)
    ctx = testing.Context(FastAPIDemoCharm)
    state_out = ctx.run(ctx.on.update_status(), _state(done=["migration-1"]))
    assert isinstance(state_out.unit_status, testing.BlockedStatus)
    assert "migration-2" in _peer_data(state_out)["migrations-error"]

    # A new upgrade-charm clears the error and retries only the failed step.
    client = _client(monkeypatch)
    state_in = _state(done=["migration-1"])
    state_in = dataclasses.replace(
        state_in,
        relations={
            r if r.endpoint != "migrations" else dataclasses.replace(
                r, local_app_data={**r.local_app_data, "migrations-error": "x"}
            )
            for r in state_in.relations
        },
    )
    ctx.run(ctx.on.upgrade_charm(), state_in)
    assert _created(client) == ["fastapi-demo-migration-migration-2"]


def test_non_leader_does_not_migrate(mock_version, monkeypatch):
    client = _client(monkeypatch)
    ctx = testing.Context(FastAPIDemoCharm)
    ctx.run(ctx.on.upgrade_charm(), _state(leader=False))
    client.create.assert_not_called()


def test_reconcile_requests_missing_database(mock_version, monkeypatch):
    _client(monkeypatch)
    ctx = testing.Context(FastAPIDemoCharm)
    state_in = _state(pending=False)
    db = next(iter(state_in.get_relations("database")))
    state_in = dataclasses.replace(
        state_in,
        relations={r for r in state_in.relations if r is not db}
        | {dataclasses.replace(db, local_app_data={})},
    )
    state_out = ctx.run(ctx.on.config_changed(), state_in)
    assert next(iter(state_out.get_relations("database"))).local_app_data["database"] == "names_db"


def test_missing_rbac_blocks_without_sticky_error(mock_version, monkeypatch):
    client = _client(monkeypatch)
    client.create.side_effect = ApiError(
        response=MagicMock(status_code=403, json=lambda: {"code": 403})
    )
    ctx = testing.Context(FastAPIDemoCharm)
    state_out = ctx.run(ctx.on.update_status(), _state())
    assert isinstance(state_out.unit_status, testing.BlockedStatus)
    assert "juju trust fastapi-demo --scope=cluster" in state_out.unit_status.message
    assert _peer_data(state_out).get("migrations-error", "") == ""
    assert _peer_data(state_out)["migrations-pending"] == "true"
