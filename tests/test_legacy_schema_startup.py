from unittest.mock import patch

import app as app_module


def test_legacy_schema_startup_adds_subscription_columns_for_postgres():
    with patch.object(app_module, 'DATABASE_URL', 'postgresql+psycopg2://example'), \
         patch.object(app_module, '_IS_WORKER_PROCESS', False), \
         patch.object(app_module.db.session, 'execute') as execute_mock, \
         patch.object(app_module.db.session, 'commit') as commit_mock, \
         patch.object(app_module.db.session, 'rollback') as rollback_mock:
        app_module._ensure_postgres_legacy_schema_columns()

    executed_sql = [str(call.args[0]) for call in execute_mock.call_args_list]
    assert any('billing_provider' in statement for statement in executed_sql)
    assert any('billing_auto_renewing' in statement for statement in executed_sql)
    assert any('last_payment_date' in statement for statement in executed_sql)
    assert any('created_at' in statement for statement in executed_sql)
    commit_mock.assert_called_once()
    rollback_mock.assert_not_called()


def test_legacy_schema_startup_skips_non_postgres():
    with patch.object(app_module, 'DATABASE_URL', 'sqlite:///dev.db'), \
         patch.object(app_module, '_IS_WORKER_PROCESS', False), \
         patch.object(app_module.db.session, 'execute') as execute_mock:
        app_module._ensure_postgres_legacy_schema_columns()

    execute_mock.assert_not_called()
