# Security Checklist for Slider AI QA

## Pre-Commit

- [ ] `.venv/bin/python scripts/check_secrets.py --strict` — нет секретов
- [ ] Нет .env в коммите
- [ ] Нет JWT/hardcoded tokens в тестах

## Input Validation

- [ ] SQL параметризован: `cursor.execute("...", %s)` не `f"...{id}"`
- [ ] XSS: HTML-escape output, нет dangerouslySetInnerHTML
- [ ] File upload: type + size + content validation

## Auth & Authorization

- [ ] Каждый protected endpoint → 401 без Bearer
- [ ] JWT: проверка expiry, signature, issuer
- [ ] IDOR: user A не может читать данные user B

## Headers (qa-frontend-scan, security headers section)

- [ ] Content-Security-Policy
- [ ] Strict-Transport-Security (max-age>=31536000)
- [ ] X-Frame-Options (DENY/SAMEORIGIN)
- [ ] X-Content-Type-Options (nosniff)
- [ ] Referrer-Policy
- [ ] Permissions-Policy

## Dependency Audit

- [ ] `./.venv/bin/python -m pip audit` или safety check из `.venv`
- [ ] Нет зависимостей с known CVE
- [ ] Все зависимости в pyproject.toml

## Data Protection

- [ ] Нет PII в логах/отчётах
- [ ] Нет stack traces в ответах API
- [ ] HTTPS везде
- [ ] Токены не логируются в Allure
