# Структура проекта MobaChess

> Обновление 2 декабря 2026: игровой сервер подключён к отдельному CGPythonBackend через долговечную gRPC-доставку. Актуальный статус, настройки и ограничения — в [BACKEND_DELIVERY.md](decisions/BACKEND_DELIVERY.md). Формулировки об отложенном приёме результатов ниже относятся к исходному этапу; аккаунты и production-допуск ещё не реализованы.


Дата: 1 декабря 2026 года. Статус: целевая структура Python-проекта.

Документ уточняет физическую организацию кода из [ARCHITECTURE.md](ARCHITECTURE.md). Правила работы агентов определены в [AGENTS.md](AGENTS.md).

Основной принцип: **сначала группировать код по функциональности, затем разделять обязанности внутри функционального пакета**.

Например, всё необходимое для работы с профилем пользователя находится в пакете user: доменная модель, сценарии, router, DTO, контракт репозитория и SQLAlchemy-реализация. Общих каталогов со всеми роутерами, всеми сервисами и всеми репозиториями продукта не создаём.

Примеры файлов обозначают ответственность. Создавать пустые файлы и абстракции заранее не требуется. Структура описывает целевой результат, а не утверждает наличие готовой реализации.

## Содержание

1. [Общие правила](#1-общие-правила)
2. [Корень репозитория](#2-корень-репозитория)
3. [Пакеты бэкенда](#3-пакеты-бэкенда)
4. [Подробный пример user](#4-подробный-пример-user)
5. [Другие функциональные пакеты бэкенда](#5-другие-функциональные-пакеты-бэкенда)
6. [Общая инфраструктура бэкенда](#6-общая-инфраструктура-бэкенда)
7. [Взаимодействие пакетов и транзакции](#7-взаимодействие-пакетов-и-транзакции)
8. [Структура игрового сервера](#8-структура-игрового-сервера)
9. [Структура игрового ядра](#9-структура-игрового-ядра)
10. [Общие контракты gRPC](#10-общие-контракты-grpc)
11. [Тесты и fixtures](#11-тесты-и-fixtures)
12. [Когда делить пакет на подкаталоги](#12-когда-делить-пакет-на-подкаталоги)
13. [Сборка и запуск](#13-сборка-и-запуск)
14. [Правила для агентов](#14-правила-для-агентов)
15. [Критерии соблюдения структуры](#15-критерии-соблюдения-структуры)
16. [Клиент Java/Kotlin и LibGDX](#16-клиент-javakotlin-и-libgdx)
17. [Текущий этап, видимость и журнал драфта](#17-текущий-этап-видимость-и-журнал-драфта)

## 1. Общие правила

### 1.1. Именование

Python-пакеты и модули: lowercase / snake_case. Классы: PascalCase.

| Сущность | Имя |
| --- | --- |
| Пакет пользователя | user |
| Доменный класс | User |
| Прикладной сервис | UserService |
| Контракт репозитория | UserRepository |
| SQLAlchemy-реализация | SqlAlchemyUserRepository |
| ORM-класс | UserRow |
| HTTP router | user/router.py |
| HTTP DTO | UserResponse, UpdateUserRequest |

Использовать user, а не User, в имени Python-пакета. Имя User сохраняется у класса.

В Architecture.md встречались предварительные имена players/friends/matches. Здесь закрепляются конкретные Python-пакеты user/friendship/match. Ответственность и протоколы от этого не меняются.

### 1.2. Функциональные границы

«Всё про пользователя» означает владение профилем и его сценариями. Это не означает, что в user нужно складывать авторизацию, друзей, историю и игровую статистику лишь потому, что у них есть user_id.

| Пакет | За что отвечает |
| --- | --- |
| user | Идентичность и профиль пользователя: ID, имя, профильные изменения |
| auth | Парольные credentials, вход, access/refresh-сессии |
| friendship | Заявки и отношения друзей |
| match | Завершённые матчи, приём результата и история |
| stats | Счётчики и аналитика игроков/героев |
| game_access | Выдача игрового допуска |

Доменная идентичность игрока постоянна и не зависит от соединения, nickname или токена.

### 1.3. Логические слои остаются

Функциональная структура не отменяет архитектурные слои.

| Логический слой | Файлы внутри feature |
| --- | --- |
| Domain | domain.py, rules.py, errors.py |
| Application | service.py либо отдельные use-case модули |
| Выходные порты | repository.py, ports.py |
| Входные адаптеры | router.py, grpc_handler.py |
| Внешние DTO | schemas.py, grpc_mapper.py |
| Infrastructure | orm.py, sqlalchemy_repository.py |
| Сборка зависимостей | dependencies.py |
| Публичное API пакета | api.py |

Файлы domain.py и application-сценариев не получают FastAPI Request, WebSocket, Protobuf message или AsyncSession.

Домен хранит инварианты. Сервис организует сценарий. Router занимается HTTP. Репозиторий занимается хранением.

## 2. Корень репозитория

Для нового Python-проекта выбирается monorepo с несколькими отдельно запускаемыми приложениями и локальными пакетами.

Все пути в этом документе относительны корню этого репозитория. Java/Kotlin-клиент развивается в отдельно назначенной рабочей копии существующего проекта; его копия в Python-monorepo автоматически не создаётся. Замороженный снимок Java-ядра для сравнения хранится отдельно от изменяемого клиента.

| Путь | Назначение |
| --- | --- |
| AGENTS.md | Организация работы оркестратора и субагентов |
| Architecture.md | Архитектура продукта и контракты |
| STRUCTURE.md | Этот документ |
| pyproject.toml | uv workspace, общие настройки инструментов |
| uv.lock | Общий lockfile workspace |
| .python-version | Версия Python 3.12 для локальной работы |
| apps/backend/pyproject.toml | Метаданные и зависимости бэкенда |
| apps/backend/src/mobachess_backend/ | Импортируемый пакет бэкенда |
| apps/backend/tests/ | Тесты бэкенда, сгруппированные по feature |
| apps/backend/alembic.ini | Настройки Alembic |
| apps/backend/migrations/ | Единственная история миграций PostgreSQL |
| apps/game_server/pyproject.toml | Метаданные и зависимости игрового сервера |
| apps/game_server/src/mobachess_server/ | Импортируемый пакет игрового сервера |
| apps/game_server/tests/ | Тесты его функциональных пакетов |
| packages/game_core/pyproject.toml | Метаданные чистого ядра |
| packages/game_core/src/mobachess_core/ | Перенесённое игровое ядро |
| packages/game_core/tests/ | Поведенческие тесты ядра |
| packages/rpc_contracts/pyproject.toml | Метаданные генерируемого RPC-пакета |
| packages/rpc_contracts/src/mobachess_rpc/ | Общие сгенерированные Protobuf/gRPC модули |
| contracts/proto/ | Исходные .proto |
| tests/e2e/ | Сквозные сценарии нескольких приложений |
| tests/differential/ | Сравнение Java и Python |
| tests/fixtures/ | Общие эталонные данные |
| tools/ | Генерация контрактов и проверяемые инструменты разработки |
| docs/decisions/ | Зафиксированные архитектурные решения |
| deploy/ | Dockerfiles, Compose, Caddy |

Использовать src layout и уникальные имена mobachess_backend, mobachess_server, mobachess_core и mobachess_rpc. Не создавать в обоих приложениях конфликтующие верхнеуровневые пакеты app или src.

При разделении на несколько репозиториев сохраняются те же импортируемые пакеты, а rpc_contracts публикуется версионируемым внутренним пакетом. Отдельные способы распространения не реализуются одновременно без необходимости.

## 3. Пакеты бэкенда

Все пути ниже начинаются с apps/backend/src/mobachess_backend/.

| Путь | Ответственность |
| --- | --- |
| main.py | Запуск backend runtime |
| app.py | Фабрика FastAPI-приложения |
| settings.py | Pydantic Settings бэкенда |
| bootstrap/ | Сборка сервисов, ресурсов и транспорта |
| infrastructure/ | Общие технические реализации |
| user/ | Профиль пользователя |
| auth/ | Credentials и сессии |
| friendship/ | Социальные отношения |
| match/ | Результаты и история |
| stats/ | Постоянная статистика и аналитика |
| game_access/ | Игровые билеты |

FastAPI app.py только подключает router каждого функционального пакета, middleware и lifecycle. Бизнес-сценарии в app.py не размещаются.

main.py и bootstrap управляют запуском HTTP и gRPC listeners. Создание отдельного listeners внутри каждого Uvicorn worker не допускается.

## 4. Подробный пример user

### 4.1. Файлы

Путь: apps/backend/src/mobachess_backend/user/.

| Файл | Содержимое |
| --- | --- |
| api.py | Стабильные публичные контракты и экспорты для других feature |
| domain.py | User, профильные value objects и инварианты |
| errors.py | Типизированные ошибки пользователя |
| commands.py | Команды приложения, если они нужны отдельно от домена |
| service.py | UserService и сценарии получения/изменения профиля |
| repository.py | Protocol UserRepository |
| schemas.py | Pydantic HTTP request/response |
| router.py | APIRouter для профильных endpoints |
| dependencies.py | Адаптация собранного UserService к FastAPI Depends |
| orm.py | SQLAlchemy UserRow |
| sqlalchemy_repository.py | Реализация UserRepository на SQLAlchemy |
| mapper.py | Преобразования ORM ↔ domain и domain → внешние DTO в подходящих функциях |

Не создавать commands.py и mapper.py, если пока нет выделяемого содержимого. Небольшие преобразования можно оставить у своего адаптера.

При росте HTTP/SQL mapper-функций их разделяют по назначению, чтобы доменный путь не импортировал HTTP только ради чтения ORM.

### 4.2. Домен User

domain.py содержит обычный Python-класс или dataclass, идентификатор и доменные операции.

Например:
- изменить допустимое имя;
- обновить поддерживаемые поля профиля;
- проверить допустимость локального состояния.

User не содержит AsyncSession, JWT, соединение WSS, hash verifier или историю текущей партии.

Уникальность имени между пользователями обеспечивается согласованной проверкой и ограничением PostgreSQL, а не только методом одного объекта User.

Парольный хеш относится к auth. Для целевой новой схемы профиль и credentials логически разделяются. Физическое разделение таблиц уточняется при миграции данных; доступ к хешу не включается в общий профильный UserResponse.

### 4.3. Контракт репозитория

repository.py определяет только операции, нужные сценариям user. Например:
- найти пользователя по ID;
- проверить или найти пользователя по имени;
- добавить нового пользователя;
- сохранить профильные изменения.

Возвращать доменный User или согласованную прикладную проекцию, а не UserRow и не Pydantic HTTP response.

Не добавлять универсальный GenericRepository с CRUD для всех моделей только ради общей иерархии.

SQLAlchemy-реализация располагается здесь же, в user/sqlalchemy_repository.py. Она знает UserRow, session и SQL, но не FastAPI.

Операции репозитория не делают независимый commit посередине составного сценария.

### 4.4. Сервис

UserService получает UserRepository через конструктор, проверяет права/условия прикладного сценария и вызывает доменные операции.

Сервис не извлекает Authorization из HTTP-заголовка и не создаёт SQLAlchemy engine.

Проверенная идентичность передаётся адаптером. Владелец операции определяется по проверенной сессии, а не по произвольному user_id из тела запроса.

### 4.5. Router

user/router.py содержит APIRouter, например с префиксом /api/v1/users.

Примеры сценариев:
- GET /me — получить собственный профиль;
- PATCH /me — изменить разрешённые поля;
- GET /{user_id} — получить публичные данные в рамках политики доступа.

Точные URL утверждаются в API-контракте. Переименование предварительного /players в /users выполняется согласованно с клиентом, а не молча.

Router:
1. Принимает HTTP DTO.
2. Получает проверенного пользователя.
3. Преобразует запрос в application-команду.
4. Вызывает UserService.
5. Формирует response и HTTP status.

SQL и сценарии регистрации в router не размещаются.

### 4.6. Публичный api.py

Другие пакеты импортируют только необходимые публичные контракты из user.api. Например: UserLookup, UserProvisioner и UserSummary.

В первой версии api.py может явно переэкспортировать уже существующие service/port-типы. Отдельный фасад-класс создаётся только при наличии полезной границы.

api.py не импортирует router, orm, FastAPI и SQLAlchemy-реализацию. Его импорт не открывает БД и не запускает сборку приложения.

### 4.7. Поток профильного запроса

HTTP adapter вызывает UserService. Сервис зависит от UserRepository. Реализация репозитория читает PostgreSQL и преобразует UserRow в User.

Это направление вызова, а не цепочка импортов: service.py импортирует контракт repository.py, но не sqlalchemy_repository.py.

Concrete implementation выбирается в bootstrap и передаётся в конструктор.

## 5. Другие функциональные пакеты бэкенда

### 5.1. auth

Отвечает за регистрацию, вход, refresh, logout, хранение credentials и правила сессий.

| Файл | Назначение |
| --- | --- |
| api.py | Публичный Authentication API / SessionPrincipal |
| domain.py | Credential и RefreshSession, инварианты |
| errors.py | Ошибки авторизации |
| schemas.py | RegisterRequest, LoginRequest, TokenResponse |
| router.py | HTTP endpoints auth |
| service.py | AuthService и базовая координация |
| registration.py | Регистрация, если сценарий требует отдельного модуля |
| repository.py | CredentialsRepository и RefreshSessionRepository |
| ports.py | PasswordHasher, TokenIssuer, RegistrationUnitOfWork и необходимые порты |
| password_hasher.py | Реализация на pwdlib / Argon2 |
| jwt_tokens.py | Подпись/проверка через PyJWT |
| principal.py | Данные проверенной идентичности, если вынесены из api.py |
| orm.py | CredentialsRow и RefreshSessionRow |
| sqlalchemy_repository.py | SQL-реализации |
| sqlalchemy_uow.py | Транзакционная сборка сценариев auth |
| dependencies.py | HTTP-адаптер получения principal и AuthService |

AuthService не превращается в универсальный сервис пользователя. Сценарий изменения профиля остаётся в user.

Регистрация создаёт профиль и credentials согласованно, в одной транзакции. Для доступа к созданию профиля auth использует публичный контракт user либо свой узкий порт, реализованный адаптером к user.

user не импортирует auth для чтения собственного домена. Проверку HTTP-сессии можно импортировать в user/router.py из auth.api/dependencies: это зависимость внешнего адаптера, а не UserService от HTTP.

### 5.2. friendship

Владеет заявками, принятием, отклонением, удалением связи и чтением списка друзей.

Файлы: api.py, domain.py, errors.py, service.py, repository.py, schemas.py, router.py, orm.py, sqlalchemy_repository.py, dependencies.py.

Проверку существования пользователей получать через user.api. Изменение профиля и чтение паролей пакету не нужны.

Если список друзей включает публичные профили, использовать публичное пакетное чтение пользователей. Не делать отдельный запрос на каждого друга.

### 5.3. match

Владеет приёмом терминального результата, постоянной историей и чтением деталей завершённого матча.

| Файл | Назначение |
| --- | --- |
| api.py | Публичные сценарии и прикладные представления match |
| domain.py | FinalMatchResult, ParticipantResult, DraftFacts |
| validation.py | Согласованность результата и нормализация сравнения |
| service.py | MatchResultService / HistoryService, пока размер позволяет |
| result_service.py | Отдельный сценарий приёма при разрастании service.py |
| repository.py | MatchRepository и нужные read/write контракты |
| ports.py | MatchResultUnitOfWork, необходимые внешние порты |
| schemas.py | HTTP-ответы истории |
| router.py | Только пользовательское чтение истории/деталей |
| grpc_handler.py | Реализация SubmitResult на grpc.aio |
| grpc_mapper.py | Protobuf ↔ application/domain |
| orm.py | MatchRow, MatchPlayerRow и постоянные факты драфта |
| sqlalchemy_repository.py | SQL-запись и чтение |
| sqlalchemy_uow.py | Общая транзакция результата и статистики |
| errors.py | Конфликт результата, недопустимый итог и ошибки сценария |
| dependencies.py | Сборка HTTP-адаптера |

HTTP router и gRPC handler располагаются в match, потому что обслуживают одну функциональную область.

Оба вызывают прикладные сервисы; grpc_handler не вызывает router и не отправляет HTTP-запрос самому себе.

Result API проверяет игровой сервис как отправителя. Обычный пользовательский access token не даёт прав на SubmitResult.

Live-комнаты и очереди поиска сюда не входят: они принадлежат игровому серверу.

### 5.4. stats

Владеет агрегатами и аналитикой.

Файлы: api.py, domain.py или projections.py, service.py, repository.py, schemas.py, router.py, orm.py, sqlalchemy_repository.py, dependencies.py.

Публичный StatsUpdater предоставляет узкую операцию применения фактов нового матча. Это не отдельный HTTP endpoint для каждого инкремента.

MatchResultService вызывает обновление статистики внутри своей общей транзакции. stats не начинает независимую транзакцию и не делает отдельный commit.

stats не вызывает MatchResultService. Для read-аналитики используются публичные read-контракты match, согласованные SQL views или специальные read-проекции; чужие приватные ORM-классы не становятся публичным API.

Разделять счётчики и вычисляемые проценты. Винрейт рассчитывается из соответствующих фактов/счётчиков.

### 5.5. game_access

Владеет выдачей допуска в игровой сервис.

Файлы: api.py, domain.py, service.py, ports.py, schemas.py, router.py, errors.py, dependencies.py. Конкретный кодек билета или репозиторий появляется после выбора механизма.

Пакет получает уже проверенную идентичность из auth. Он не хранит пароль и не проводит матч.

Способ подписи, одноразового погашения и срок жизни билета остаются открытыми решениями Architecture.md. Структура не должна незаметно выбирать конкретную технологию хранения билетов.

## 6. Общая инфраструктура бэкенда

Путь: apps/backend/src/mobachess_backend/infrastructure/.

| Путь | Назначение |
| --- | --- |
| database/base.py | Общий DeclarativeBase / MetaData |
| database/engine.py | Engine, pool и фабрика AsyncSession |
| database/model_registry.py | Явное подключение ORM-модулей для metadata |
| http/middleware.py | Общие request_id, timing и технические middleware |
| http/error_handlers.py | Преобразование ошибок в HTTP, без бизнес-сценариев |
| grpc/server.py | Создание listener и подключение feature handlers |
| grpc/interceptors.py | Сервисная аутентификация и корреляция вызовов |
| observability/logging.py | Настройка структурированных логов |
| lifecycle.py | Технические lifecycle helpers, если нужны |

Здесь находится общая механика инфраструктуры. Конкретный UserRow остаётся в user/orm.py, а обработчик SubmitResult — в match/grpc_handler.py.

Не создавать infrastructure/repositories со всеми SQL-репозиториями продукта.

### Bootstrap

Путь: apps/backend/src/mobachess_backend/bootstrap/.

| Файл | Назначение |
| --- | --- |
| resources.py | Engine, session factory, gRPC server и их lifecycle |
| services.py | Создание feature-сервисов и адаптеров |
| http.py | Подключение feature routers |
| grpc.py | Подключение match handler и interceptors |
| runtime.py | Координация запуска и остановки listeners |

Количество файлов зависит от размера сборки. Один небольшой bootstrap.py допустим в начале.

bootstrap импортирует конкретные реализации и связывает объекты. Feature service не импортирует bootstrap и не ищет зависимости через глобальный контейнер.

### Alembic

Путь: apps/backend/migrations/.

| Путь | Назначение |
| --- | --- |
| env.py | Подключение metadata и конфигурации мигратора |
| script.py.mako | Шаблон ревизии |
| versions/ | Единая последовательность ревизий |

ORM-модели остаются в своих feature. env.py подключает их через infrastructure/database/model_registry.py и передаёт общую metadata.

Реестр моделей подключает только определения ORM, без запуска HTTP/gRPC, открытия engine при импорте и создания данных.

Несколько feature не получают собственные независимые Alembic heads без отдельного архитектурного решения. Одна ревизия может затрагивать несколько пакетов, если это один атомарный переход схемы.

Наличие metadata не является разрешением на runtime create_all в production.

## 7. Взаимодействие пакетов и транзакции

### 7.1. Правила импортов

| Источник | Допустимая зависимость |
| --- | --- |
| user/domain.py | stdlib и собственные чистые типы |
| user/service.py | Собственный домен и контракт repository/ports |
| user/router.py | Собственные schemas/service и публичный HTTP-auth адаптер |
| user/sqlalchemy_repository.py | Собственный ORM/domain и общая техническая DB-инфраструктура |
| auth registration | Публичный user API или auth-owned порт создания профиля |
| friendship service | Публичный user lookup |
| match result service | Собственный домен и публичный/портовый StatsUpdater |
| bootstrap | Конкретные реализации всех собираемых пакетов |
| core package | stdlib и собственные модули |

Один feature не импортирует чужие orm.py, sqlalchemy_repository.py, router.py или bootstrap.

Исключение для входного HTTP-адаптера: общий auth dependency должен быть явно публичным. Это не разрешает импорт приватных деталей auth из любого доменного модуля.

Циклические импорты не маскируются случайными local imports. Если A требует B и B требует A, необходимо уточнить владельца сценария и выделить узкий контракт.

### 7.2. Составные сценарии

Регистрация охватывает user и auth. Сохранение результата охватывает match и stats.

Владелец сценария задаёт узкий UnitOfWork:
- RegistrationUnitOfWork принадлежит auth;
- MatchResultUnitOfWork принадлежит match.

Протоколы UoW не принимают AsyncSession в доменные операции. Они предоставляют согласованный набор репозиториев/портов в рамках одного сценария.

SQLAlchemy-реализация создаёт эти адаптеры на одной AsyncSession и выполняет общий commit/rollback. Внутренние SQL-репозитории могут получать session через конструктор — это инфраструктурная деталь.

Публичный feature API, участвующий в транзакции, должен быть собран для той же session, а не вызывать отдельный HTTP endpoint или открывать свою транзакцию.

Путь записи результата:
1. match/grpc_handler.py разбирает запрос.
2. match/grpc_mapper.py формирует FinalMatchResult.
3. MatchResultService начинает MatchResultUnitOfWork.
4. MatchRepository захватывает новый match_id и записывает факты.
5. StatsUpdater применяет изменения через stats-адаптер на той же session.
6. Общий commit завершается.
7. gRPC handler возвращает подтверждение.

Дубликат того же результата не запускает повторные инкременты. Конфликт результата не перезаписывает историю.

Не создавать один гигантский UnitOfWork с репозиториями всех будущих feature. Общий технический механизм транзакции можно переиспользовать, а бизнес-интерфейсы остаются узкими.

### 7.3. Профиль и статистика

UserResponse не обязан включать всю историю и аналитику. Для общего экрана клиент может делать несколько API-запросов либо вызывать отдельный прикладной query-сценарий, собирающий публичные проекции.

Нулевую статистику допустимо формировать при чтении отсутствующих агрегатов. Если требуется нулевая строка при регистрации, её создание включается в ту же транзакцию через явный stats-контракт. Не вводить такую зависимость только ради пустой строки.

## 8. Структура игрового сервера

Текущий реализованный срез: `connection/session.py` владеет соединением; `connection/router.py` — WSS endpoint, чтением, записью и ограничением частоты; `room/models.py` — комнатой. `room/runtime.py` сохраняет единый контур блокировки, проверки повторов, долговечной записи и публикации. Его методы не разделяются на независимые транзакции при переносе файлов.

Команды находятся в своих функциональных пакетах: `match/commands.py`, `draft/commands.py`, `matchmaking/commands.py`; общий конверт остаётся в `connection/protocol.py`. `ViewerContext` находится в `match/views.py`, построение представления — в `match/view_builder.py`. Модель итога — в `result_delivery/domain.py`; интерфейсы хранения и доставки — в `ports.py` соответствующих пакетов, конкретные локальные адаптеры — отдельно. Перечни ниже также содержат целевые компоненты, которые ещё не реализованы.

Все пути начинаются с apps/game_server/src/mobachess_server/.

| Пакет / модуль | Назначение |
| --- | --- |
| main.py, app.py, settings.py | Запуск, FastAPI factory и конфигурация |
| bootstrap/ | Создание зависимостей и lifecycle |
| connection/ | WSS-соединения, проверка допуска, привязка аккаунта |
| matchmaking/ | Очередь и подбор |
| room/ | Комната, последовательная обработка, reconnect |
| match/ | Прикладной жизненный цикл live-матча |
| result_delivery/ | Надёжная передача итога бэкенду |
| infrastructure/ | Общий listener, логи и технический lifecycle |

### 8.1. connection

| Файл | Назначение |
| --- | --- |
| api.py | Публичные контракты соединения и principal |
| domain.py | ConnectionSession и проверенная идентичность |
| ports.py | TicketVerifier и интерфейс отправки |
| service.py | Аутентификация и привязка соединения |
| schemas.py | Входные/выходные конверты WSS |
| router.py | WebSocket endpoint |
| dispatcher.py | Явное направление типизированной команды в нужный scenario |
| dependencies.py | Доступ router к собранным сервисам |
| ticket_verifier.py | Конкретная проверка билета после выбора схемы |

Общий WSS endpoint не означает, что все обработчики попадают в connection. Dispatcher направляет QueueJoin в matchmaking, игровой ход — в room/match, используя публичные application API.

Gateway не вычисляет шах, стоимость способностей и исход.

### 8.2. matchmaking

Файлы: api.py, domain.py, service.py, commands.py, schemas.py, handlers.py, repository.py, in_memory_repository.py, errors.py.

repository.py описывает хранение очереди, если такая граница действительно нужна. Это не PostgreSQL-репозиторий. in_memory_repository.py реализует локальную очередь.

handlers.py — входной адаптер команд поиска и отмены, вызываемый WSS dispatcher. Сетевой envelope принадлежит connection; payload выбора режима и заявка — matchmaking.

### 8.3. room

Файлы: api.py, domain.py, service.py, mailbox.py, commands.py, repository.py, in_memory_repository.py, errors.py, reconnect.py.

RoomSession владеет последовательной обработкой событий одной комнаты. Mailbox/queue либо согласованный lock обеспечивает порядок команд, tick и disconnect.

Живые комнаты находятся в памяти одного процесса. Пакет game_server/recovery содержит порт RoomStateStore, атомарный локальный адаптер и преобразование полного состояния комнаты. Перед публикацией сохраняется общий checkpoint, при старте восстанавливаются комнаты и привязки участников; подробности — decisions/RESTART_RECOVERY.md. Подключения к PostgreSQL здесь нет.

Сокет, сетевой principal и доменный игрок — разные объекты. Смена сокета на reconnect не создаёт новый аккаунт или новую партию.

### 8.4. match игрового сервера

Файлы: api.py, service.py, commands.py, handlers.py, views.py, view_builder.py, errors.py.

Этот пакет управляет прикладным сценарием игры, вызывает mobachess_core и формирует разрешённый PlayerView. Он не дублирует Game, правила и вычисления героя.

Backend match и game-server match имеют одинаковое функциональное имя в разных импортируемых пакетах:
- mobachess_backend.match — постоянные факты;
- mobachess_server.match — живая партия.

Сервисы не импортируют эти пакеты друг у друга.

### 8.5. result_delivery

| Файл | Назначение |
| --- | --- |
| api.py | Публичная операция постановки завершённого итога |
| domain.py | DeliveryRecord и состояние доставки |
| ports.py | ResultReporter и DurableResultStore |
| service.py | Сценарий удержания и доставки |
| worker.py | Повторы, восстановление и backoff |
| grpc_client.py | grpc.aio client к бэкенду |
| grpc_mapper.py | Итог application → Protobuf |
| durable_store.py | Конкретный локальный адаптер после выбора технологии |
| errors.py | Временные, постоянные и конфликтные ошибки |

DurableResultStore — локальный программный интерфейс, не отдельный сервис. Конкретная файловая/локальная технология выбирается по Architecture.md.

Итог сначала долговечно удерживается, затем публикуется завершение клиентам и выполняется доставка. Подтверждение удаляет или завершает запись только после commit бэкенда.

Локальное удержание результата не означает реализацию восстановления живых матчей.

## 9. Структура игрового ядра

Путь: packages/game_core/src/mobachess_core/.

| Реализованный пакет | Модули и ответственность |
| --- | --- |
| state/ | `models.py`: Position, Piece, Side, GameSnapshot, исходы, события и другие неизменяемые значения |
| core/ | `game.py`, `action_engine.py`: проверка и атомарная публикация действий |
| rules/ | `chess.py`: геометрия, правила обычных фигур и безопасность короля |
| turn/ | `state.py`: состояние составного хода и отложенные пропуски |
| hero/ | Контракты, реестр, локальные стратегии героев и отдельные реакции |
| mechanic/ | `storage.py`, `spells.py`, `summoning.py`: типизированные состояния, заимствование и призыв |
| draft/ | Каталог, выбор, квоты и размещение |
| history/ | `positions.py`: история позиций и повторений |
| economy/ | `gold.py`: ресурсы, стоимость и награды |
| creation/ | `state.py`, `lifecycle_reaction.py`: создание фигур, происхождение и новые жизни |
| persistence/ | `recovery.py`, `codec.py`: полное состояние и версионированный JSON-кодек |
| replay/ | `engine.py`: запись команд и времени, проверка и воспроизведение |

`clock/`, `visibility/` и `scenario/` могут появиться при выделении самостоятельной ответственности; пустых каталогов для них нет. Небольшие согласованные модели остаются вместе в `state/models.py`.

Идентификаторы `$type` и `$enum` в сохранениях закреплены явным закрытым реестром в `persistence/codec.py`. Они не вычисляются из Python import path: перенос файлов не меняет формат сохранений, canonical payload и хэши уже записанных replay. Старые импорты не поддерживаются через реэкспорты или дублирующие модули.

Точный состав переносится по аудиту Java. Не создавать все каталоги заранее.

В ядре нет HTTP router и SQL-репозиториев. Требование «всё относящееся к feature в одном пакете» не означает добавление сетевого API к каждому доменному классу.

### 9.1. Конкретный герой

Текущая реализация: `mobachess_core/hero/ebisu/`.

| Файл | Назначение |
| --- | --- |
| ebisu.py | Стратегия EbisuHero |
| rules.py | Неизменяемые EbisuRules |
| swallow_reaction.py | Освобождение проглоченного союзника и ответное взятие |
| definition.py | Описание, фабрика регистрации и стабильные ID героя/способностей |

В родительском `hero/` находятся `ability.py` (описание, запрос и стоимость способности), `effect.py` (подготовленный эффект и контракт реакций), `hero.py` (протокол стратегии), `definition.py` (общее описание), `registry.py` (реестр и проверки), `defaults.py` (сборка стандартного реестра).

Python распознаёт собственные каталоги как namespace-пакеты. Для новых пакетов `__init__.py` не требуется. Все классы, функции, константы и публичные API находятся в именованных модулях; импорты сущностей направляются непосредственно в эти модули. Реэкспортов через `__init__.py` нет. Активные способности каждого героя остаются в стратегии `<hero_name>.py`; реакции на события жизненного цикла находятся в `<mechanic>_reaction.py`.

Новый герой добавляется локальным пакетом и одной явной регистрацией определения. В Game и ActionEngine не добавляются ветки по его имени. Дополнительные state_policy, codec и targeting модули создаются по мере необходимости. Реализованы также `hero/lumeshard/lumeshard.py`, `hero/bountycrow/bountycrow.py` и `hero/ares/ares.py`; месть Ares находится в `hero/ares/revenge_reaction.py`.

### 9.2. Конкретная механика

Пример: mobachess_core/mechanic/summoning/.

Внутри находятся definition.py, state.py, operations.py, handlers.py, reactions.py, events.py, codec.py — только необходимые части.

Механика объединяет собственное состояние и поведение. Общие типы сессии/фаз принадлежат родительскому mechanic. Список модулей собирается из зависимостей определений героев.

Порядок реакций, стабильные ID и детерминизм проверяются тестами, а не зависят от случайного порядка импорта файлов.

## 10. Общие контракты gRPC

| Путь | Назначение |
| --- | --- |
| contracts/proto/mobachess_rpc/v1/match_results.proto | Источник RPC контракта результата |
| packages/rpc_contracts/src/mobachess_rpc/ | Импортируемый пакет |
| packages/rpc_contracts/src/mobachess_rpc/v1/ | Пакет версии |
| packages/rpc_contracts/src/mobachess_rpc/v1/match_results_pb2.py | Сгенерированные сообщения |
| packages/rpc_contracts/src/mobachess_rpc/v1/match_results_pb2_grpc.py | Сгенерированные stubs / servicer base |
| tools/generate_proto.py | Воспроизводимая генерация |

Имена исходного .proto и output-каталогов выбираются так, чтобы сгенерированные absolute imports работали после установки пакета. Не исправлять их вручную после каждой генерации.

RPC-пакет содержит сообщения и stubs, но не MatchResultService, SQLAlchemy-модели, business repository или настройки конкретного сервиса.

Сгенерированный код либо фиксируется в Git и проверяется на актуальность, либо воспроизводимо генерируется при сборке. Выбрать один основной путь и проверить CI. До этого не обещать готовую процедуру.

Generated runtime может зависеть от grpcio и protobuf. grpcio-tools является инструментом генерации, а не зависимостью чистого game_core.

## 11. Тесты и fixtures

Текущие тесты ядра разделены на `core/`, `draft/`, `hero/`, `interactions/`, `persistence/` и `replay/`. Тесты сервера — на `integration/`, `draft/`, `match/`, `match/visibility/`, `recovery/` и `replay/`. Общие помощники находятся в `apps/game_server/tests/support/` и доступны через pytest `pythonpath`; корневой `conftest.py` сохраняет изоляцию checkpoint для всех подпапок. Тесты не импортируют другие `test_*.py`.

Инструменты также сгруппированы по назначению: `tools/dev/` — запуск и TLS, `tools/checks/` — проверки структуры, `tools/replay/` — replay CLI и smoke, `tools/migration/java/` — frozen-oracle harness. Соседние Java/Python harness-файлы перемещаются вместе; frozen baseline и содержимое fixtures не изменяются.

Тесты группируются по той же функциональности, что и код.

| Путь | Назначение |
| --- | --- |
| apps/backend/tests/user/ | Домен, сервис, router и SQL-репозиторий user |
| apps/backend/tests/auth/ | Регистрация, вход, сессии и ротация |
| apps/backend/tests/friendship/ | Заявки, связи и доступ |
| apps/backend/tests/match/ | gRPC, история, транзакции, дубликаты |
| apps/backend/tests/stats/ | Счётчики и аналитика |
| apps/backend/tests/game_access/ | Выдача и проверяемые ограничения допуска |
| apps/game_server/tests/connection/ | WSS и аутентификация соединения |
| apps/game_server/tests/matchmaking/ | Очередь и гонка отмены/подбора |
| apps/game_server/tests/room/ | Последовательность, reconnect и владение |
| apps/game_server/tests/result_delivery/ | Удержание, повторы и перезапуск доставки |
| packages/game_core/tests/hero/pudge/ | Поведение героя и взаимодействия |
| packages/game_core/tests/mechanic/ | Контракты и порядок механик |
| tests/differential/ | Java/Python harness |
| tests/e2e/ | Пользовательский путь через сервисы |

Тесты относятся к feature, но располагаются вне устанавливаемого runtime-пакета в зеркальной структуре. Это не перенос бизнес-кода в общие слои.

Примеры user-тестов: test_domain.py, test_service.py, test_router.py, test_sqlalchemy_repository.py.

Общие fixtures выносить только при повторном использовании. Feature-специфичные помощники оставлять в tests/<feature>/conftest.py.

Для PostgreSQL-проверок применять актуальные Alembic-миграции. Не создавать альтернативную схему только для тестов, обходящую ограничения production.

## 12. Когда делить пакет на подкаталоги

Сначала использовать плоскую структуру функционального пакета. Разделять, когда появились несколько самостоятельных сценариев или адаптеров и это улучшает навигацию.

Пример роста user:

| Новый путь | Что переносится |
| --- | --- |
| user/domain/models.py | User и value objects |
| user/domain/errors.py | Доменные ошибки |
| user/application/profile_service.py | Профильные сценарии |
| user/application/ports.py | Нужные контракты |
| user/http/router.py | HTTP router |
| user/http/schemas.py | HTTP DTO |
| user/http/dependencies.py | FastAPI dependencies |
| user/persistence/orm.py | SQLAlchemy-модели |
| user/persistence/repository.py | SQL-реализация |

Внешняя граница остаётся user. Не появляется корневой domains или routers со всеми feature.

Перенос плоского user/domain.py в user/domain/ выполняется как согласованное изменение импортов. Одновременно файл и пакет с одним именем не оставляются.

Не применять оба шаблона к одной небольшой feature без причины.

## 13. Сборка и запуск

Каждый installable app/package имеет pyproject.toml, а общий uv workspace — один корневой uv.lock.

Все server app задают совместимость с Python 3.12. game_core сохраняет минимальный набор зависимостей. backend зависит от rpc_contracts; game_server — от game_core и rpc_contracts.

Точки запуска определяются в pyproject.toml либо документированной командой проекта:
- backend runtime запускает HTTP и gRPC по согласованному lifecycle;
- game-server runtime запускает WSS, комнаты, tick и доставку результатов;
- migrator запускает Alembic отдельно;
- generate-proto запускает генерацию контрактов отдельно от runtime.

Пример entry point может называться mobachess-backend или mobachess-game-server. Не объявлять команду рабочей, пока она не реализована и не проверена.

Settings каждого приложения находятся рядом с ним. Общий .env не является публичным API между сервисами; каждому приложению передаются только нужные секреты.

Не запускать listener, engine, фоновые worker или миграции при импорте Python-модуля.

## 14. Правила для агентов

Единица разработки обычно совпадает с feature или её законченным срезом.

Примеры:
- user: чтение и изменение профиля;
- auth: вход и обновление сессии;
- match + stats: атомарный приём результата;
- hero/pudge: перенос поведения с зависимыми механиками.

Оркестратор заранее назначает владельца общих файлов bootstrap, model_registry и Alembic-ревизий. Агент feature не меняет эти файлы одновременно с другим исполнителем.

Для подключения нового функционального пакета агент сообщает требуемые изменения сборки, а интегратор выполняет их либо назначает единственного владельца.

Внутри пакета у каждого файла один ответственный. Общие контракты и generated package согласуются до зависимых реализаций. Для Java/Kotlin-клиента назначается отдельный разработчик; HTTP/WSS-контракт согласуется с Python-исполнителем до параллельной интеграции.

Роли, модели и требования к проверкам остаются определёнными в AGENTS.md.

## 15. Критерии соблюдения структуры

Структура считается соблюдённой, если:
- пользовательский профиль реализован внутри user, а не размазан по общим routers/services/repositories;
- отдельные feature имеют чёткое владение и узкий публичный API;
- domain и application не получают transport/ORM-объекты;
- конкретные SQL-репозитории находятся рядом со своей feature;
- auth не превращён в UserService, а user не поглощает все данные с user_id;
- gRPC handler результата находится в match и вызывает MatchResultService;
- result + stats записываются общей транзакцией;
- игровое ядро не знает сети и БД;
- у игрового сервера нет доступа к PostgreSQL продукта;
- бизнес-логику не копируют между HTTP, WSS и gRPC;
- исходники .proto и generated package имеют одну воспроизводимую процедуру;
- импорты не создают побочные эффекты и циклы;
- маленькие модули не обрастают пустыми слоями.

Главный ориентир: чтобы изменить поведение пользователя, разработчик начинает с пакета user и видит его домен, сценарии и адаптеры рядом. Переход в другой пакет происходит по явному контракту, когда сценарий затрагивает другую ответственность.

## 16. Клиент Java/Kotlin и LibGDX

### 16.1. Рабочая копия и границы

Клиент остаётся Java/Kotlin-приложением с LibGDX-отрисовкой на Kotlin. Существующую структуру Gradle и пакетов сначала изучить; перенос в новые корневые пакеты не является обязательной частью подключения сети.

Приведённые пути задаются относительно существующего клиентского root package. Например, user означает <client_package>.user. Точный префикс выбирается по исходникам, а не придумывается вместо уже работающего.

Исходный Java-движок может оставаться для офлайн-сценариев. Онлайн GameSession получает подтверждённое состояние от Python-сервера. Кодек серверного snapshot не должен требовать воспроизведения всех изменений через локальные Java-правила.

Замороженный Java-эталон, используемый differential harness, не изменяется вслед за рабочим клиентом.

### 16.2. Функциональные пакеты клиента

| Пакет | Содержимое |
| --- | --- |
| auth | Вход, регистрация, refresh, собственные DTO, экран и presenter |
| user | Профиль, его HTTPS-адаптер, UI-модель и presenter |
| friendship | Список друзей, заявки и собственные UI-сценарии |
| matchmaking | Экран поиска, отмена и обработка MatchFound |
| draft | Экран выбора, команды драфта, отображение разрешённых вариантов и времени |
| match | Подтверждённое состояние матча, команды, UI, render и анимации |
| history | История и детали завершённых матчей |
| stats | Отображение статистики и размеры выборок |
| session | Пользовательская и игровая сессии, состояние подключения |
| transport | Общая механика HTTPS/WSS и сетевой lifecycle |
| bootstrap | Создание зависимостей, ресурсов, экранов и обработчиков |

Схема feature-first сохраняется: ProfileScreen, UserPresenter и UserApi находятся в user; AuthScreen и AuthApi — в auth. Общая транспортная реализация не содержит все пользовательские сценарии продукта.

### 16.3. Общий транспорт и сессия

| Путь / тип | Ответственность |
| --- | --- |
| transport/platform/PlatformClient | HTTPS transport: отправка, базовый URL, тайм-ауты и сериализация |
| transport/game/GameServerClient | WSS lifecycle, чтение/отправка сообщений и сетевые ошибки |
| transport/game/ProtocolEnvelope | Общий конверт, type, request_id, match_id и версия |
| transport/game/EventDispatcher | Направление типизированного события в соответствующий feature |
| session/AuthSession | Состояние авторизации без хранения пароля |
| session/CredentialStore | Порт защищённого хранения refresh-секрета средствами ОС |
| session/GameSession | Допуск, соединение, текущий матч, reconnect и lifecycle |
| bootstrap/RenderDispatcher | Передача согласованных обновлений в render thread |

Конкретная HTTP/WSS-библиотека и механизм JVM-сериализации выбираются по текущему клиентскому проекту. Структура не вводит их скрыто.

PlatformClient является транспортом; auth/user/history владеют собственными API-адаптерами, DTO и сценариями. GameServerClient не вычисляет ход и не выбирает спрайт героя.

Клиент не использует внутренний gRPC результата и не имеет credentials PostgreSQL.

### 16.4. Подробный пакет match

| Локальный путь | Содержимое |
| --- | --- |
| match/api | Публичный клиентский контракт команд и подписки на состояние |
| match/protocol | DTO ходов, способностей, событий и snapshot; преобразования из envelope |
| match/state | ClientGameState, PieceView, состояние часов и номера версии |
| match/application | Обработка событий, подготовка команд, синхронизация и отказ |
| match/presentation | MatchPresenter, выбор фигуры/цели, подсказки и UI-состояние |
| match/render | Kotlin LibGDX renderer, доска, фигуры и графические эффекты |
| match/animation | Очередь визуальных переходов и управление анимациями |
| match/resources | Загрузка и lifecycle конкретных графических ресурсов, если не покрыто текущей системой |

Не создавать все подкаталоги для пары классов. Это границы ответственности; небольшие части допускается оставить файлами внутри match.

### 16.5. Представление героя

Графическая реализация героя находится в локальном функциональном пакете, например match/render/hero/pudge, либо в соответствующем принятом клиентском HeroPresentation-пакете.

Внутри располагаются описание отображения, локальные renderer/effect/animation-классы и ссылки на ресурсы. Один явный PresentationRegistry связывает стабильные hero/ability ID с представлением.

Новый герой не добавляет ветки во все общие экраны и сетевой слой. Существующую систему HeroPresentation переиспользовать после аудита.

Клиентская графика не сериализует имя Java/Kotlin-класса как идентичность героя. Она использует стабильные ID из согласованного wire-контракта.

### 16.6. Два состояния: серверное и визуальное

ClientGameState содержит последнее подтверждённое и разрешённое этому игроку представление. Это не полный внутренний GameSnapshot сервера.

Отдельное presentation/animation-состояние содержит:
- выбранную клетку и текущий ввод;
- открытые панели;
- визуальные траектории и прогресс анимации;
- локальный статус ожидания ответа.

Анимация может ещё показывать движение, когда следующее подтверждённое состояние уже получено. Она не имеет права переписать серверное состояние устаревшим визуальным результатом.

На reconnect актуальный snapshot восстанавливает экран. Полный пропущенный журнал не обязан проигрываться как длинная цепочка анимаций.

### 16.7. Потоки

Сетевой I/O, декодирование и ожидание HTTPS/WSS не выполняются в render loop.

Обновление графических объектов и OpenGL выполняется в render thread. Сетевой адаптер передаёт неизменяемое сообщение/подготовленное обновление через RenderDispatcher: реализация может использовать Gdx.app.postRunnable() либо ограниченную очередь, которую читает render loop.

Порядок версий и событий сохраняется. Объединять промежуточные snapshots допустимо только по контракту; обязательные результаты команд и события нельзя терять молча. При закрытии экрана/сессии отбрасываются callbacks старого поколения соединения.

HTTP/WSS callback не изменяет Stage, Sprite, Texture и другие графические объекты из фонового потока.

### 16.8. Проверки и работа команды

- Unit-тесты: DTO mapping, ClientGameState, версии, дубликаты, отказ команды, reconnect.
- Контрактные тесты: одинаковые fixtures payload проверяются на JVM и Python.
- Интеграция: подключение к реальному Python WSS, поиск, драфт, команда и ответ.
- Графический smoke: правильность фигур, ресурсов, эффектов, состояния экрана и lifecycle.
- После disconnect/reconnect отсутствуют повторные эффекты и устаревшие callbacks.
- Сетевой сбой не замораживает render loop и не считается автоматическим logout.

Headless-тесты не заменяют визуальную проверку LibGDX. Агент отдельно сообщает, что проверено автоматически и что действительно запускалось с графикой.

Клиентский разработчик и Python-разработчик работают по одной зафиксированной версии HTTP/WSS-контракта. Эталонные сообщения и тестовый сервер позволяют развивать клиент до готовности полного сервера, но итоговый срез должен пройти реальную сквозную интеграцию.

## 17. Текущий этап, видимость и журнал драфта

### 17.1. Что создавать сейчас

Реализовать game_core, game_server и необходимые части рабочего Java/Kotlin-клиента. Пакеты backend, его PostgreSQL-репозитории, Alembic-миграции и auth/statistics API пока остаются целевой структурой следующего этапа.

Тестовый игровой допуск и локальное удержание результатов подключаются через порты. Они не требуют написания временного платформенного бэкенда.

### 17.2. Представление конкретного получателя

| Путь | Ответственность |
| --- | --- |
| mobachess_core/visibility/ | Чистые правила видимости с явной стороной/контекстом просмотра |
| mobachess_server/match/views.py | ViewerContext, PlayerView и необходимые прикладные представления |
| mobachess_server/match/view_builder.py | Построение разрешённой проекции конкретного получателя |
| mobachess_server/match/event_projector.py | Проекция событий/журнала для получателя, если нужна отдельно |
| mobachess_server/connection/ | Проверенная идентичность соединения |
| mobachess_server/room/ | Привязка идентичности к стороне и создание ViewerContext |
| client match/protocol | DTO уже отфильтрованных сервером данных |

ViewerContext не является сетевым токеном и не содержит сокет. Доменным VisibilityRules передаются только чистые необходимые значения, без ConnectionSession.

current_player и viewer_side имеют разный смысл. Проверка команды использует активную сторону и отправителя; формирование ответа использует адресата. Сторона получателя не меняется автоматически при передаче хода.

PlayerViewBuilder не мутирует Game для вызова старого Java-подобного API. Клиентский renderer не должен получать все секретные данные и скрывать их только визуально.

### 17.3. Отдельный DraftTranscript

| Путь | Ответственность |
| --- | --- |
| mobachess_core/draft/ | MatchDraft и его фактические состояния/действия после переноса |
| mobachess_server/draft/domain.py | Неизменяемый DraftTranscript / DraftTranscriptEntry для архивирования |
| mobachess_server/draft/service.py | Захват принятых действий и переход к партии |
| mobachess_server/draft/ports.py | DraftTranscriptStore и необходимые контракты |
| mobachess_server/draft/local_store.py | Локальный долговечный адаптер после выбора технологии |
| mobachess_server/draft/mapper.py | Преобразование настоящих действий MatchDraft в архивную форму |
| apps/game_server/tests/draft/ | Порядок, auto-actions, повторы, переход в Game и сохранение |

Пакет mobachess_server/draft добавляется к функциональным пакетам игрового сервера. Он является прикладной оболочкой драфта; правила и расчёт остаются в mobachess_core/draft.

Точные границы чистых типов и их размещение уточняются при аудите. Если ядро уже предоставляет полноценные неизменяемые записи действий, использовать их, а не создавать конкурирующую историю.

DraftSnapshot внутри Game и DraftTranscript — разные данные:
- snapshot описывает зафиксированный состав и другую переносимую информацию, которую действительно содержит;
- transcript хранит настоящую последовательность действий нового MatchDraft;
- технические неуспешные попытки не подменяют историю принятых действий;
- клиентский журнал является разрешённой проекцией, а не полным серверным архивом.

Общие match_id и draft_session_id связывают журнал с комнатой и итогом. При отсутствии отдельного draft_session_id в текущем контракте его введение согласуется; не генерировать новый match_id при переходе из драфта в игру.

Transcript сохраняется локально независимо от GameSnapshot и переживает передачу управления партии. Будущий gRPC-контракт отдельно определит передачу полной хронологии либо ссылки на неё; текущий итоговый snapshot не выдаётся за полную историю.

Не создавать полный список действий по финальным пикам/банам. Если исторические данные не содержат transcript, обозначать его отсутствие.

### 17.4. Владение задачами

Аналитик Java устанавливает участки зависимости видимости от активной стороны и реальный API журнала MatchDraft. Python-разработчик переносит явный viewer-контекст и сохраняет transcript. Проверяющий строит отдельные сценарии для двух получателей и перехода Draft → Game.

Java/Kotlin-разработчик получает только разрешённые PlayerView и клиентские события. Он не восстанавливает скрытую серверную историю для построения экрана.
