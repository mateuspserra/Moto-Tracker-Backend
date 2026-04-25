import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


def _load_migration(filename, module_name):
    root = Path(__file__).resolve().parents[1]
    path = root / 'migrations' / 'versions' / filename
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _postgres_bind():
    return SimpleNamespace(dialect=SimpleNamespace(name='postgresql'))


def test_google_auth_migration_is_idempotent_when_columns_already_exist():
    module = _load_migration(
        'b7c8d9e0f1a2_add_google_auth_columns.py',
        'migration_b7_existing',
    )
    bind = _postgres_bind()
    inspector = Mock()
    inspector.get_columns.return_value = [
        {'name': 'id'},
        {'name': 'auth_provider'},
        {'name': 'google_sub'},
        {'name': 'google_email'},
        {'name': 'google_linked'},
    ]
    inspector.get_indexes.return_value = [{'name': 'ix_users_google_sub'}]

    with patch.object(module.op, 'get_bind', return_value=bind), \
         patch.object(module.sa, 'inspect', return_value=inspector), \
         patch.object(module.op, 'add_column') as add_column, \
         patch.object(module.op, 'create_index') as create_index, \
         patch.object(module.op, 'execute') as execute, \
         patch.object(module.op, 'alter_column') as alter_column:
        module.upgrade()

    add_column.assert_not_called()
    create_index.assert_not_called()
    assert execute.call_count == 2
    assert alter_column.call_count == 2


def test_google_auth_migration_adds_only_missing_columns():
    module = _load_migration(
        'b7c8d9e0f1a2_add_google_auth_columns.py',
        'migration_b7_partial',
    )
    bind = _postgres_bind()
    inspector = Mock()
    inspector.get_columns.return_value = [
        {'name': 'id'},
        {'name': 'auth_provider'},
    ]
    inspector.get_indexes.return_value = []

    with patch.object(module.op, 'get_bind', return_value=bind), \
         patch.object(module.sa, 'inspect', return_value=inspector), \
         patch.object(module.op, 'add_column') as add_column, \
         patch.object(module.op, 'create_index') as create_index, \
         patch.object(module.op, 'execute'), \
         patch.object(module.op, 'alter_column'):
        module.upgrade()

    added_names = [call.args[1].name for call in add_column.call_args_list]
    assert added_names == ['google_sub', 'google_email', 'google_linked']
    create_index.assert_called_once()


def test_index_migration_avoids_concurrently_inside_alembic_transaction():
    module = _load_migration(
        'c3d4e5f6a7b8_add_indexes_drop_rate_limits.py',
        'migration_c3_indexes',
    )
    bind = _postgres_bind()
    bind.execute = Mock()
    inspector = Mock()
    inspector.get_table_names.return_value = ['admin_logs', 'subscriptions', 'support_tickets']
    inspector.get_indexes.return_value = []

    with patch.object(module.op, 'get_bind', return_value=bind), \
         patch.object(module.sa, 'inspect', return_value=inspector):
        module.upgrade()

    sql_statements = [str(call.args[0]) for call in bind.execute.call_args_list]
    assert sql_statements
    assert all('CONCURRENTLY' not in sql for sql in sql_statements)
    assert any('ix_admin_logs_created_at' in sql for sql in sql_statements)
    assert any('ix_subscriptions_expiry_date' in sql for sql in sql_statements)
    assert any('ix_support_tickets_status' in sql for sql in sql_statements)


def test_password_hash_migration_expands_column_to_512():
    module = _load_migration(
        'e5f6a7b8c9d0_expand_password_hash_length.py',
        'migration_e5_password_hash',
    )
    bind = _postgres_bind()

    with patch.object(module.op, 'get_bind', return_value=bind), \
         patch.object(module.op, 'alter_column') as alter_column:
        module.upgrade()

    alter_column.assert_called_once()
    _, column_name = alter_column.call_args.args[:2]
    assert column_name == 'password_hash'
    assert alter_column.call_args.kwargs['type_'].length == 512
