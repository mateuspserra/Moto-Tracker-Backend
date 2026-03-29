-- ============================================================
-- Migration Manual: Índices + Drop rate_limits
-- Execute no Railway → PostgreSQL → Query Editor
-- ============================================================

-- 1. Índice em admin_logs.created_at (filtros por data no painel)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_admin_logs_created_at
    ON admin_logs (created_at DESC);

-- 2. Índice em subscriptions.expiry_date (query de expiração periódica)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_subscriptions_expiry_date
    ON subscriptions (expiry_date)
    WHERE expiry_date IS NOT NULL;

-- 3. Índice em support_tickets.status (filtros open/replied/closed)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_support_tickets_status
    ON support_tickets (status);

-- 4. Remove tabela rate_limits obsoleta (migrado para Redis)
DROP TABLE IF EXISTS rate_limits CASCADE;

-- Confirma
SELECT 'Migration executada com sucesso!' AS resultado;
