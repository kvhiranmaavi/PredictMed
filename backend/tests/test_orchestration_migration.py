from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_orchestration_migration_upgrade_downgrade_upgrade(tmp_path, monkeypatch):
    database_path = tmp_path / "isolated_migration_test.db"
    database_url = f"sqlite:///{database_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    config = Config("alembic.ini")

    command.upgrade(config, "head")
    engine = create_engine(database_url)
    expected = {"orchestration_runs", "agent_executions", "audit_events"}
    assert expected <= set(inspect(engine).get_table_names())
    command.downgrade(config, "0002_users")
    assert not (expected & set(inspect(engine).get_table_names()))
    command.upgrade(config, "head")
    assert expected <= set(inspect(engine).get_table_names())
    engine.dispose()
