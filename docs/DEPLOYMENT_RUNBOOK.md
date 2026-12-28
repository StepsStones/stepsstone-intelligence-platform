# StepsStone Intelligence Platform — Production Deployment Runbook

## 1. Architecture
- **Frontend:** React + TypeScript + Vite (static build served via CDN / HTTPS)
- **Backend:** FastAPI + Uvicorn/Gunicorn container (behind TLS reverse proxy)
- **Database:** Managed PostgreSQL 16+ with automated daily backups
- **Scheduler:** n8n (separate `infrastructure_15day_cycle` and `search_intelligence_15day` workflows)
- **Persistent Report Storage:** Object storage (S3 / Cloudflare R2) or mounted volume for `/generated_reports`

## 2. Required Production Environment Variables (NO secrets in Git)
```env
APP_ENV=production
DEBUG=false
CORS_ORIGINS=https://intelligence.stepsstone.in
DATABASE_URL=postgresql+psycopg://USER:PASS@HOST:5432/stepsstone_intelligence

# Phase H User Authentication (generate scrypt hashes server-side)
AUTH_ENABLED=true
AUTH_SESSION_SECRET=<64-char random hex>
AUTH_SESSION_TTL_HOURS=12
AUTH_ADMIN_USERNAME=<admin-username>
AUTH_ADMIN_PASSWORD_HASH=<scrypt$...>
AUTH_VIEWER_USERNAME=<viewer-username>
AUTH_VIEWER_PASSWORD_HASH=<scrypt$...>

# n8n Webhook Auth (NEVER expose in frontend)
N8N_WEBHOOK_SECRET=<random-secret>
AUTOMATION_ADMIN_API_KEY=<random-secret>

# Google Ads REST API v26 (Read-Only)
GOOGLE_ADS_CLIENT_ID=<oauth-client-id>
GOOGLE_ADS_CLIENT_SECRET=<oauth-client-secret>
GOOGLE_ADS_REFRESH_TOKEN=<oauth-refresh-token>
GOOGLE_ADS_CUSTOMER_ID=6667749819
GOOGLE_ADS_API_VERSION=v26

# SMTP Report Delivery
SMTP_ENABLED=false
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=<smtp-user>
SMTP_PASSWORD=<app-password>
SMTP_USE_TLS=true
SMTP_FROM_EMAIL=<sender-email>
AUTOMATION_TO_EMAILS=<approved-recipients>
```

## 3. Generate Password Hash (Server-Side Only)
```bash
python -c "from app.core.auth import hash_password; print(hash_password('YOUR_PASSWORD'))"
```

## 4. Database Migration & Backup Procedure
1. Backup first: `pg_dump "$DATABASE_URL" > backup_YYYYMMDD.sql`
2. Apply migrations: `cd backend && alembic upgrade head`
3. Verify head: `alembic current`
4. Rollback if needed: `alembic downgrade -1` (all Phase A–E migrations are tested reversible)

## 5. Health Check & Monitoring
- Liveness: `GET /api/v1/health` (returns `200 OK`)
- Search automation status: `GET /api/v1/search-intelligence/automation/status` (authenticated)
- Monitor HTTP `401/429/5xx` rates, OAuth refresh errors, and disk/storage usage.

## 6. Rollback Procedure
1. Pause n8n workflows (`active: false`).
2. Redeploy previous container image tag.
3. Restore database backup or run `alembic downgrade <prev_rev>` only if schema change caused the issue.
4. Confirm `GET /api/v1/health` returns `200 OK`.
