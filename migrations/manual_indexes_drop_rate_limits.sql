-- ============================================================
-- Migration Manual: Indices + Drop rate_limits
-- Execute no editor SQL do seu PostgreSQL de producao
-- ============================================================

-- 1. Indice em admin_logs.created_at (filtros por data no painel)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_admin_logs_created_at
    ON admin_logs (created_at DESC);

-- 2. Indice em subscriptions.expiry_date (query de expiracao periodica)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_subscriptions_expiry_date
    ON subscriptions (expiry_date)
    WHERE expiry_date IS NOT NULL;

-- 3. Indice em support_tickets.status (filtros open/replied/closed)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_support_tickets_status
    ON support_tickets (status);

-- 4. Remove tabela rate_limits obsoleta (migrado para Redis)
DROP TABLE IF EXISTS rate_limits CASCADE;

-- Confirma
SELECT 'Migration executada com sucesso!' AS resultado;
