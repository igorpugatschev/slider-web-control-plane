# Read-only linked context Slider AI

## Назначение

Linked-context дополняет fresh Bitrix intake внешними requirement/design
источниками. Transport ничего не изменяет, не комментирует и не публикует.

## Yandex Wiki readiness

**Текущий маршрут:** Wiki читается через проектный read-only REST reader.
`scripts/context_fetch.py fetch <task-url>` автоматически разрешает Wiki links
из Bitrix и сохраняет отдельные sources в ignored manifest. Для нового clone
нужны `.venv`, `yandex_wiki_oauth_token` с `wiki:read`,
`yandex_wiki_org_id` и, если нужен нестандартный заголовок,
`yandex_wiki_org_header` в локальном `.env` (права файла `600`). Значения не
коммитятся и не выводятся. 21.09.2026 live readiness и чтение страницы
`/homepage/slajjder-prezentacii/87bcd77a9897/ssylki/` прошли без
дополнительной настройки окружения; ранее `CONNECTIVITY` был вызван отсутствием
доверенного CA bundle в Python. Другая проверенная ссылка на страницу размера
слайда вернула `404`; её актуальность и права доступа требуют отдельной проверки.

```bash
./.venv/bin/python scripts/yandex_wiki_read.py --mode readiness
```

Штатные `readiness` и `resolve` требуют полную OAuth-пару и не переходят в
браузер автоматически. Настройка:

1. Создать пользовательское OAuth-приложение с разрешением `wiki:read` и
   получить токен; администратор организации должен разрешать API-доступ.
2. Указать токен и ID организации в локальном `.env`; `X-Org-Id` подходит для
   Яндекс 360, `X-Cloud-Org-Id` задаётся явно для Identity Hub.
3. Выполнить `--mode readiness`, затем `--mode resolve` на странице задачи.
   `AUTH`/`ACCESS` требуют проверки токена, типа организации и прав пользователя;
   `INCOMPLETE_CONTEXT` при `404` требует проверки URL или существования страницы.

Общий контракт:

- официальный access contract:
  <https://yandex.ru/support/wiki/ru/api-ref/access>;
- source host: exact `https://wiki.example.internal`;
- API: только `GET https://api.wiki.yandex.net/v1/pages?slug=<slug>`;
- readiness slug: `homepage`, либо slug явно указанной контрольной страницы;
- OAuth scope: только `wiki:read`;
- credentials берутся только из локального `.env`/vault, значения не
  логируются: OAuth-пара для API либо `yandex_login`/`yandex_password` для
  browser channel;
- default organization header — `X-Org-Id` для Яндекс 360.
  `X-Cloud-Org-Id` разрешён только при явном
  `yandex_wiki_org_header=X-Cloud-Org-Id`;
- API: один retry только для `CONNECTIVITY`; `401/403` не переключают channel;
- browser: exact allowlist `wiki.example.internal` + `auth.cloud.yandex.ru`, отдельный
  ignored state с правами `600`; при `AUTH` ровно один credential bootstrap и
  один повтор чтения, при `CONNECTIVITY/INCOMPLETE_CONTEXT` — один read retry;
- CAPTCHA, 2FA, неоднозначные auth controls и неожиданный redirect дают
  fail-closed `AUTH`; ambient IAB session не является evidence;
- browser transport выполняет только navigation/read и auth bootstrap; edits,
  comments и другие product mutations отсутствуют.

Task page разрешается только после successful readiness:

```bash
./.venv/bin/python scripts/yandex_wiki_read.py \
  --mode resolve \
  --url https://wiki.example.internal/<exact-path>/ \
  --output .reports/linked-context/wiki.json
```

Query/fragment удаляются, decoded path traversal запрещён. Context всегда
содержит точный `channel`; сохраняются только title, bounded body, slug при
наличии и updated metadata.

Явный diagnostic mode использует тот же secure browser read-only engine:

```bash
./.venv/bin/python scripts/yandex_wiki_read.py \
  --mode browser-diagnostic \
  --url https://wiki.example.internal/<exact-path>/ \
  --output .reports/linked-context/wiki-browser-diagnostic.json
```

Это только явная диагностика по отдельному решению пользователя; обычные
`readiness` и `resolve` не используют browser channel.

## Figma public

Разрешены только public HTTPS URLs hosts `figma.com` и `www.figma.com` с
resource path `design|file|proto|board|slides`. Resolver не использует
credentials и извлекает только доступные title, page/frame labels и bounded
text context. Login wall или unsupported interaction получает `ACCESS`;
неполный публичный DOM — `INCOMPLETE_CONTEXT`. Эти статусы не заменяются
предположением о макете.

## Provenance

- `BITRIX_REQUIREMENT` — описание/комментарий/вложение карточки;
- `YANDEX_WIKI_REQUIREMENT` — resolved Wiki requirement;
- `FIGMA_DESIGN` — resolved public visual/design context.

Figma не заменяет business requirement при конфликте. Недоступный supported
source должен быть явно `BLOCKED`; analysis не считается complete, пока все
применимые sources не классифицированы.

Query, fragment, credentials, cookies и storage state не попадают в report.
