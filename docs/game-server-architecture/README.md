# Архитектура игрового сервера MobaChess

Состояние исходников на 11 декабря 2026 года. Описание предназначено для обсуждения устройства сервера, его гарантий и дальнейшего развития.

**Игровой сервер — один авторитетный Python-процесс с комнатами в памяти, общим последовательным контуром обработки и локальным долговечным хранением.** Внутри него работают WebSocket gateway, драфт, игровое ядро, серверные часы, восстановление и фоновая доставка результатов. Отдельный Python-бэкенд обслуживает аккаунты и постоянные данные в PostgreSQL.

На практике систему нужно читать по двум репозиториям. `ChessGameServerPy` содержит сервер и ядро, а `ChessBackendPy` содержит не только платформенный бэкенд, но и интеграционный запуск игрового процесса: проверку подписанных билетов и очереди приглашений. Клиент находится в `mcgame`.

Схемы показывают разные уровни одной системы. Стрелка к клиенту в схемах прикладных сценариев означает постановку сообщения в исходящую очередь и последующую отправку отдельным WebSocket writer.

## 1 Сервисы и владение данными

<!-- mermaid:id=services -->
```mermaid
flowchart LR
  accTitle: Сервисы и владельцы данных
  accDescr: Сервисы и владельцы данных
  client["Клиент Java Kotlin LibGDX"]
  proxy["Caddy — внешний HTTPS и WSS"]
  backend["Процесс backend — аккаунты и постоянные данные"]
  admission["Процесс game — допуск и InviteLobby"]
  runtime["Тот же процесс game — Runtime и комнаты"]
  core["Тот же процесс game — Python game_core"]
  disk["Локальный game_data — checkpoint и outbox"]
  delivery["Тот же процесс game — DeliveryWorker"]
  db["Внешняя PostgreSQL"]
  monitor["Процесс monitor — health и статусы outbox"]
  client -->|HTTPS и WSS| proxy
  proxy -->|HTTP API| backend
  proxy -->|WS /ws| admission
  admission -->|проверенный игрок и команды| runtime
  runtime -->|синхронные вызовы| core
  runtime -->|durable commit| disk
  delivery -->|чтение и статусы outbox| disk
  delivery -->|gRPC SubmitResult и TLS| backend
  backend -->|SQLAlchemy и asyncpg| db
  monitor -->|чтение статусов| disk
  monitor -->|HTTP health| runtime
  monitor -->|HTTP health| backend
```

| Компонент | Что ему принадлежит |
| --- | --- |
| Клиент Java/Kotlin/LibGDX | Ввод, экраны, разрешённое сервером состояние, отрисовка и анимации |
| Backend | Аккаунты, пользовательские сессии, друзья, приглашения, выдача игровых билетов, история и постоянная статистика |
| Game server | Поиск пары, комнаты, драфт, правила, текущее состояние, часы, reconnect и определение исхода |
| PostgreSQL | Постоянные данные под управлением backend |
| Локальное хранилище game server | Восстановление комнат, архив драфта, replay и результаты до/после подтверждения backend |
| Caddy | Приём внешнего HTTPS/WSS и маршрутизация к приложениям |

Клиент вызывает HTTP API backend по HTTPS и игровой API по WSS. Результаты отправляются из game server в backend через gRPC. **Только backend обращается к PostgreSQL.** Игровое ядро выполняется непосредственно внутри игрового процесса; сетевого вызова к отдельному движку нет.

В Compose основные сервисы — `backend`, `game`, `proxy`, `monitor`; PostgreSQL внешняя. `backend` и `game` используют один собираемый образ, но запускают разные программы в разных контейнерах. Backend слушает HTTP `8000` и gRPC `50051`; game — `8765`. Caddy направляет `/ws` и `/ws/sandbox` в game, остальные пользовательские маршруты — в backend. Хостовый HTTPS-порт по умолчанию `8443`. Публичный туннель, когда его запускает dev-скрипт, добавляет внешний вход перед Caddy.

Источник: [Compose](../../../ChessBackendPy/compose.yaml), [Caddyfile](../../../ChessBackendPy/deploy/Caddyfile), [backend runtime](../../../ChessBackendPy/src/cg_backend/bootstrap/runtime.py).

## 2 Где находится реализация

Пути в первой таблице относительны `ChessGameServerPy`.

| Пакет | Реальная ответственность |
| --- | --- |
| `apps/game_server/src/mobachess_server/app.py` | Сборка зависимостей, startup/shutdown, ticker, delivery worker и health |
| `connection/` | WebSocket endpoint, проверенный principal, DTO, reader/writer, лимиты |
| `room/models.py` | Объект `Room` и данные жизненного цикла |
| `room/runtime.py` | Центральный прикладной оркестратор: комнаты, поиск, повторы, версии, хранение и публикация |
| `matchmaking/commands.py` | Формат команд поиска |
| `draft/` | Команды драфта, `DraftService`, представления и отдельный архив transcript |
| `match/` | Игровые DTO, `ViewerContext`, персональные представления, история видимости и маски ID |
| `recovery/` | Кодирование комнат и runtime, проверки восстановления, checkpoint и WAL |
| `result_delivery/` | Финальный результат, файловый outbox, worker и gRPC client |
| `sandbox/` | Отдельный runtime песочницы |
| `infrastructure/` | Атомарные файлы и завершение конечных переходов перед отменой coroutine |
| `packages/game_core/src/mobachess_core/` | Чистое Python-ядро: правила, `Game`, `ActionEngine`, герои, механики, драфт и replay |
| `packages/rpc_contracts/`, `contracts/proto/` | Сгенерированный gRPC-клиент и исходный Protobuf-контракт |

В `ChessBackendPy/src/cg_backend/game_access/` находятся интеграционные `launcher.py`, `admission.py`, `tickets/` и `matchmaking/`. Этот код импортируется **в игровой процесс** при запуске `cg-backend-game-server`. Наличие файла в backend-репозитории не означает вызов отдельного backend-процесса на каждом ходе.

В текущей реализации нет отдельных классов `RoomSession`, `MatchService`, room actor или mailbox. Эти имена встречаются в целевых документах; фактический центр прикладного управления — `Runtime`.

## 3 Запуск и игровой допуск

Есть два режима запуска.

**Самостоятельный сервер.** Native factory `create_app()` получает настройки, порты хранения, clock, verifier и при необходимости reporter. В local mode используется `LocalTicketVerifier` с тестовыми идентичностями. Для non-local factory требует явный `TicketVerifier`. Native CLI рассчитан на локальный допуск и собственный TLS.

**Запуск в общем стенде.** Команда `cg-backend-game-server` из `ChessBackendPy` импортирует исходники `ChessGameServerPy` в read-only режиме, задаёт каталоги данных вне исходников и передаёт настоящие verifier. В Compose TLS клиентского канала заканчивается на Caddy; внутреннее соединение до game — WS. Игровой процесс запускается с `workers=1`.

<!-- mermaid:id=admission -->
```mermaid
sequenceDiagram
  accTitle: От аккаунта к поиску и комнате
  accDescr: От аккаунта к поиску и комнате
  participant c as Клиент
  participant b as Backend HTTP
  participant a as Game admission
  participant l as InviteLobby
  participant r as Runtime
  participant s as Room store
  c->>b: POST /v1/game-access/ticket с access token
  b-->>c: Ed25519 ticket, server_url, expires_at
  c->>a: WSS /ws и Authenticate с ticket
  a->>a: Проверить подпись, audience, mode и срок
  a->>l: Проверенный principal
  l->>r: attach — заменить прежний socket
  r-->>c: Authenticated и active_match_id
  c->>l: QueueJoin
  l->>r: Выбрать public либо invite queue
  r->>r: При наличии пары создать Room и match_id
  r->>s: Сохранить комнаты, bindings и receipts
  s-->>r: Durable commit
  r-)c: CommandResult, MatchFound, DraftSnapshot
```

Перед поиском клиент получает билет через `POST /v1/game-access/ticket`. Backend проверяет пользовательскую сессию и подписывает билет Ed25519. Билет содержит `sub`, `sid`, `jti`, `iss`, `aud`, `purpose`, `mode`, `iat`, `nbf`, `exp`; по умолчанию действует 45 секунд. Для приглашения добавляются `invite_id`, `peer_id`, `join_until`. Для песочницы выдаётся отдельный билет режима `SANDBOX`.

Первое сообщение WSS — `Authenticate` с билетом. ASGI-адаптер в игровом процессе проверяет подпись и claims, заменяет JWT случайным handle, связанным с этим соединением, а native verifier однократно получает по handle проверенный principal. Проверка билета выполняется локально открытым ключом, без HTTP-запроса к backend.

Однократность handle не делает сам JWT одноразовым: глобального погашения `jti` в этом пути нет. Новое допущенное соединение того же игрока заменяет прежнее. Срок билета относится к установлению доступа; истечение уже использованного билета не закрывает автоматически матч. Проверка `sid` при WSS не обращается к актуальному состоянию пользовательской сессии в PostgreSQL.

После допуска сервер отвечает `Authenticated` с `player_id` и `active_match_id`. Для восстановления существующего матча клиент отправляет `ResumeMatch`.

Источники: [native app](../../apps/game_server/src/mobachess_server/app.py), [native admission](../../apps/game_server/src/mobachess_server/connection/admission.py), [launcher](../../../ChessBackendPy/src/cg_backend/game_access/launcher.py), [ASGI admission](../../../ChessBackendPy/src/cg_backend/game_access/admission.py), [ticket verifier](../../../ChessBackendPy/src/cg_backend/game_access/tickets/verifier.py), [ticket endpoints](../../../ChessBackendPy/src/cg_backend/game_access/router.py).

## 4 Процессы потоки и задачи

<!-- mermaid:id=execution -->
```mermaid
flowchart LR
  accTitle: Исполнение внутри одного игрового процесса
  accDescr: Исполнение внутри одного игрового процесса
  ws["На соединение — reader task"]
  gate["InviteLobby.gate — attach detach и поиск"]
  tick["Одна task game-ticker — все обычные комнаты"]
  lock["Один Runtime.lock — все обычные комнаты"]
  rooms["Room A, Room B, Room C — объекты в памяти"]
  cpu["Game, projections, encoding — event loop"]
  io["Файловый I/O — asyncio.to_thread"]
  out["Ограниченная outgoing queue каждого соединения"]
  writer["На соединение — writer task"]
  guard["На соединение — overflow_guard task"]
  worker["Одна task result-delivery — вне Runtime.lock"]
  grpc["grpc.aio — ожидание backend"]
  ws -->|attach detach QueueJoin QueueLeave| gate
  gate -->|вызов native runtime| lock
  ws -->|остальные команды| lock
  tick -->|tick| lock
  lock -->|последовательное изменение| rooms
  rooms -->|синхронный расчёт| cpu
  lock -->|await записи под общим lock| io
  lock -->|после durable commit| out
  out -->|send_json вне lock| writer
  out -->|при переполнении закрыть socket| guard
  worker -->|отправить результат| grpc
  worker -->|callback статуса доставки| lock
```

В игровом процессе один event loop. Явные постоянные прикладные фоновые задачи — `game-ticker` и, при включённой интеграции, `result-delivery`. На каждое допущенное WSS-соединение создаются `reader`, `writer`, `overflow_guard`; кроме них существуют ASGI endpoint и внутренние задачи библиотек. Для ожидающих участников приглашений адаптер создаёт дополнительные задачи истечения срока.

Backend — другой процесс со своим event loop и SQLAlchemy engine/pool. Его bootstrap запускает HTTP через Uvicorn и отдельный `grpc.aio` listener в одном управляемом lifecycle; gRPC не является маршрутом FastAPI. Оба транспорта вызывают прикладные сервисы backend, но каждый сценарий получает собственную SQLAlchemy-сессию.

**Комната не имеет собственного процесса, рабочего потока или постоянной asyncio-задачи.** Это объект, к которому обращаются общие обработчики.

Один `Runtime.lock` защищает изменения **всех обычных комнат**, поиск, привязку соединений, disconnect и tick. `asyncio` обеспечивает совместное ожидание I/O, но текущая блокировка не позволяет одновременно применять изменения в разных матчах.

Игровые расчёты, построение PlayerView и подготовка checkpoint выполняются синхронно в event loop. Файловые операции выносятся через `asyncio.to_thread` в стандартный executor. При этом общий `Runtime.lock` остаётся удержанным до окончания записи. Медленное хранилище одной комнаты задерживает обработку остальных.

Реальный `send_json` выполняет writer вне общего lock. `enqueue()` использует ограниченную очередь и не ждёт сеть. Delivery worker также ждёт gRPC вне `Runtime.lock`; для уведомления о статусе он затем вызывает runtime callback.

Дополнительные блокировки: `InviteLobby.gate` для attach/detach/поиска, собственный lock `DraftService`, отдельный lock `SandboxRuntime`, lock итерации доставки и файловые ownership locks. Они не создают независимые контуры исполнения обычных комнат.

Конечные переходы обёрнуты в `complete_before_cancel`: при отмене coroutine сервер дожидается завершения перехода и только затем распространяет cancellation. Это сохраняет порядок записи и публикации при использовании `to_thread`.

Источники: [app.py](../../apps/game_server/src/mobachess_server/app.py), [router.py](../../apps/game_server/src/mobachess_server/connection/router.py), [Runtime](../../apps/game_server/src/mobachess_server/room/runtime.py), [async_tasks.py](../../apps/game_server/src/mobachess_server/infrastructure/async_tasks.py).

## 5 Комнаты и поиск соперника

`Runtime` хранит несколько разных индексов:

| Структура | Смысл |
| --- | --- |
| `connections[player_id]` | Единственное актуальное соединение игрока |
| `queue` | Живая FIFO-очередь поиска |
| `rooms[match_id]` | Все созданные объекты комнат |
| `player_rooms[player_id]` | Комната, с которой связан игрок |
| `Room.receipts[(player_id, request_id)]` | Fingerprint команды и точный прежний ответ |
| `draft_leavers` | Игроки с предыдущим добровольным выходом из драфта |

`Room` хранит UUID матча, белого и чёрного участников, `DraftService`, затем `Game`, replay, receipts, финальный результат, флаг локального сохранения, историю видимости и отображение ID для каждого получателя. `Connection`, `Room` и `Game` имеют разные жизненные циклы: замена сокета не создаёт новый матч.

Native поиск выполняется прямо в обработке `QueueJoin`. Режим — `MOBA`. При наличии двух заявок сервер немедленно берёт их в FIFO-порядке: первая становится WHITE, вторая BLACK. Создаются UUID, `Room`, привязки игроков; после сохранения выдаются `MatchFound` и начальное состояние. Отдельного matchmaking worker, рейтингового алгоритма и распределённой очереди здесь нет.

В интеграционном режиме `InviteLobby` сохраняет публичную очередь и выбирает отдельную очередь для каждого приглашения. В приватную пару допускаются только два взаимно указанных игрока одного `invite_id`, пока не истёк `join_until`. SQLite `invitations/claims.sqlite3` резервирует использованное приглашение и связывает его с матчем, чтобы повтор или сбой запуска не создавал повторную пару. Реестр восстанавливается после восстановления native runtime.

`QueueLeave` и подбор пары проходят через последовательный контур. При disconnect заявка удаляется из живой очереди. Сервер сохраняет данные для корректного повтора исходного поискового запроса, но после перезапуска сама очередь ожидания не восстанавливается.

<!-- mermaid:id=room_lifecycle -->
```mermaid
stateDiagram-v2
  accTitle: Жизненный цикл обычной комнаты
  accDescr: Жизненный цикл обычной комнаты
  state "Драфт SELECTION" as selection
  state "Драфт PREPARATION" as preparation
  state "Драфт COMPLETE" as complete
  state "Game — активная партия" as active
  state "Game — терминальный исход" as finished
  state "Драфт отменён" as cancelled
  state "Повторный выход — результат поражения" as penalty
  [*] --> selection
  selection --> preparation: завершены баны и пики
  preparation --> complete: истёк общий таймер подготовки
  complete --> active: оба участника присутствуют
  active --> finished: игровой исход, сдача или время
  selection --> cancelled: первый выход или reconnect timeout
  preparation --> cancelled: первый выход или reconnect timeout
  complete --> cancelled: Game ещё не создан — выход или timeout
  selection --> penalty: повторный добровольный выход
  preparation --> penalty: повторный добровольный выход
  complete --> penalty: Game ещё не создан — повторный выход
```

Это схема наблюдаемых фаз, а не перечисление одного `RoomPhase` enum. У драфта есть собственная фаза, у Game — собственный исход, у комнаты — отдельная cancellation, у результата — отдельный delivery status.

Драфт и игра используют **один и тот же `match_id`**. После создания `Game` объект драфта остаётся в комнате как источник сохранённых фактов. Demo/ordinary setup может создавать Game сразу, обходя драфт; штатная интеграция результатов настроена на полный draft setup.

Завершённая комната остаётся в `rooms`; ticker перестаёт её продвигать после публикации терминального состояния. При новом `QueueJoin` игрока его прежняя завершённая привязка освобождается. Автоматического удаления самого объекта комнаты по TTL нет.

Источники: [Room](../../apps/game_server/src/mobachess_server/room/models.py), [Runtime._lobby](../../apps/game_server/src/mobachess_server/room/runtime.py), [InviteLobby](../../../ChessBackendPy/src/cg_backend/game_access/matchmaking/lobby.py), [LobbyQueues](../../../ChessBackendPy/src/cg_backend/game_access/matchmaking/queues.py), [MatchClaims](../../../ChessBackendPy/src/cg_backend/game_access/matchmaking/claims.py).

## 6 Драфт и переход к партии

Фазы чистого `MatchDraft`: `SELECTION → PREPARATION → COMPLETE`. Текущая версия правил — `match-draft-v2`. На сторону приходится три бана и пять пиков. Базовое время действия — 20 секунд, резерв стороны — 60 секунд; подготовка и размещение имеют общий таймер 60 секунд. Сервер проверяет доступность героя и возможность собрать допустимый состав обеим сторонам. По истечении времени выполняются автоматические решения.

`DraftService` подготавливает переход на fork драфта, применяет действие, получает настоящий transcript, сохраняет его через файловый адаптер и лишь после успешной записи принимает candidate. Его версия увеличивается при структурном изменении; обновление только часов может сохранять прежнюю версию.

Во время подготовки игрок видит свои назначения; назначения соперника скрыты до `COMPLETE`. К концу таймера сервер автоматически размещает оставшихся героев. Когда драфт завершён и оба участника присутствуют, runtime создаёт `Game` с выбранными назначениями, фиксирует метаданные старта и origin replay, выдаёт `MatchStarted` и игровой `Snapshot`.

`DraftTranscript` содержит реальные последовательные BAN/PICK: сторону, героя, индекс, признак автоматического решения и `elapsed_ns`, а также версии и каталог. Перестановки во время подготовки не добавляются в этот журнал как отдельные действия. Текущие placements сохраняются в состоянии драфта, окончательные — в результате. Поэтому transcript не следует считать журналом каждого клика интерфейса.

Источник: [core draft](../../packages/game_core/src/mobachess_core/draft/session.py), [DraftService](../../apps/game_server/src/mobachess_server/draft/service.py), [draft views](../../apps/game_server/src/mobachess_server/draft/views.py), [draft domain](../../apps/game_server/src/mobachess_server/draft/domain.py).

## 7 Обработка запроса

<!-- mermaid:id=command -->
```mermaid
sequenceDiagram
  accTitle: Успешная игровая команда от WSS до ответа
  accDescr: Успешная игровая команда от WSS до ответа
  participant c as Клиент
  participant gw as WS reader
  participant rt as Runtime
  participant g as ReplayRecorder и Game
  participant ae as ActionEngine
  participant st as Room store
  participant wr as WS writer
  c->>gw: MovePiece с request_id и expected_version
  gw->>gw: Envelope, UUID, размер, rate limit
  gw->>rt: handle — захватить общий lock и включить staging
  rt->>rt: Текущее соединение, участие, dedup
  rt->>g: TICK и проверка актуальной версии
  rt->>g: Записать и выполнить ReplayCommand MOVE
  g->>ae: Подготовить действие из Context
  ae-->>g: Prepared — изменения и события
  g->>g: Проверить продолжение, опубликовать состояние
  g-->>rt: ActionResult и новая версия
  rt->>rt: Сохранить receipt и построить две проекции
  rt->>st: Сохранить общий checkpoint через to_thread
  st-->>rt: WAL fsync завершён
  rt-)wr: Перенести staged сообщения в outgoing
  wr-)c: CommandResult и персональный Snapshot
```

Пример реального формата команды:

```json
{
  "protocol_version": 1,
  "type": "MovePiece",
  "request_id": "4e02845a-fcc4-461c-b152-c880763039c1",
  "match_id": "09083dd1-79f8-44e4-b01e-925f27c37571",
  "expected_version": 42,
  "payload": {
    "piece_id": 9,
    "destination": {"row": 2, "column": 0}
  }
}
```

Envelope и payload проверяются strict Pydantic-моделями: лишние поля запрещены, UUID проверяются, координаты ограничены `0…7`. Principal приходит из допуска, сторона — из участия principal в комнате. Произвольный `player_id` или сторона из payload не управляют авторизацией.

Порядок успешной игровой мутации:

1. Reader проверяет формат и ограничения транспорта.
2. `Runtime.handle()` захватывает общий lock, проверяет актуальность соединения и включает staging сообщений.
3. Runtime проверяет привязку к матчу и повтор `request_id`.
4. Сервер учитывает прошедшее время и сверяет `expected_version` с актуальным состоянием. На временной границе timeout может произойти раньше запрошенного действия.
5. Команда превращается в `ReplayCommand`, recorder вызывает Game и фиксирует точные чтения времени и результат.
6. Game проверяет ход и бюджет, получает `Prepared` от ActionEngine и принимает допустимое полное состояние.
7. Runtime сохраняет receipt, подготавливает персональные snapshots и сохраняет общий checkpoint.
8. Только после успешной durable-записи staged сообщения попадают в outgoing, затем writer отправляет их клиентам.

### Повторы и версии

Ключ повтора мутации — `(player_id, request_id)` внутри комнаты. Сравнивается fingerprint **всего envelope**, включая `expected_version`. Совпавший повтор возвращает прежний receipt и не выполняет действие второй раз. Иное содержимое с тем же ID получает `REQUEST_ID_CONFLICT`. Для нового действия после синхронизации нужен новый request ID.

Отклонённые бизнес-команды тоже могут иметь сохранённый receipt. Повтор старой команды может вернуть старую `applied_version`, тогда как актуальный Snapshot уже имеет более новую версию. Повтор не замораживает часы: runtime продолжает обработку времени.

Room receipts не вытесняются по LRU. При достижении `command_cache_size` новые мутации отклоняются с `COMMAND_LIMIT_REACHED`. Lobby receipts имеют отдельную политику хранения.

Версия состояния, номер хода, ID события и время — разные величины. Полный Snapshot может приходить с прежней версией и обновлёнными часами. Queries и `ResumeMatch` не используют обычный mutation cache и не требуют совпадения `expected_version`. Запрос целей может сначала выполнить TICK и привести к timeout, хотя сам расчёт целей не меняет позицию.

### Ошибка долговечного хранения

При ошибке общего checkpoint память уже может содержать применённый ход. Runtime удерживает публикацию, устанавливает `recovery_pending`, сообщает `LOCAL_STORAGE_UNAVAILABLE` и сначала пытается сохранить pending state перед дальнейшей обработкой. Это **не полный rollback состояния в памяти**.

Успешное подтверждение означает завершённую запись перед публикацией. Ошибка хранения оставляет результат запроса неопределённым до повтора и синхронизации. Если процесс погибнет до успешной записи, восстановится последняя подтверждённая диском версия.

Источники: [protocol.py](../../apps/game_server/src/mobachess_server/connection/protocol.py), [router.py](../../apps/game_server/src/mobachess_server/connection/router.py), [Runtime.handle и _handle](../../apps/game_server/src/mobachess_server/room/runtime.py), [Connection.enqueue](../../apps/game_server/src/mobachess_server/connection/session.py).

## 8 Команды ответы и ограничения канала

| Сценарий | Команды клиента |
| --- | --- |
| Допуск | `Authenticate` |
| Поиск | `QueueJoin`, `QueueLeave` |
| Драфт | `DraftBan`, `DraftPick`, `PlaceHero`, `ClearHeroPlacement` |
| Игровые действия | `MovePiece`, `CastAbility`, `EndTurn`, `Resign` |
| Предметы | `BuyItem`, `UseItem`, `DestroySight` |
| Цели и подсказки | `GetTargets`, `GetAbilityTargets`, `GetItemTargets`, `GetSightTargets` |
| Возврат в комнату | `ResumeMatch` |
| Песочница | `SandboxJoin`, `SandboxPlace`, `SandboxClear`, `SandboxResetResources` и поддерживаемые игровые команды |

Главные ответы и push-сообщения: `Authenticated`, `CommandResult`, `MatchFound`, `DraftPresence`, `DraftSnapshot`, `MatchStarted`, `Snapshot`, `MatchCancelled`, `StorageStatus`, ответы с целями и `ProtocolError`.

Серверный envelope использует `state_version`. `CommandResult.payload` содержит `accepted`, `code` и при наличии `applied_version`. После действий отправляется **полный разрешённый Snapshot**, а не дельта позиции. Отдельного общего wire-сообщения `Event` нет: игровые события вложены в `Snapshot.payload.events`.

| Параметр | Значение по умолчанию |
| --- | --- |
| Ожидание первого Authenticate | 5 секунд |
| Размер входящего сообщения | 16 384 байта |
| Частота после допуска | 30 сообщений за скользящую секунду на соединение |
| Outgoing queue | 64 сообщения на соединение |
| Room mutation receipts | До 4096 записей на комнату |
| Интервал sleep ticker | 0,2 секунды |
| Начальное игровое время | 600 секунд на сторону |

Транспорт принимает текстовые WebSocket frames. Некорректный admission закрывается кодом `4401`, ошибка формата после допуска — `4400`, замена соединения — `4409`, превышение частоты — `4429`, переполнение исходящей очереди — `1013`. При protocol error сообщение может лишь успеть попасть в очередь до закрытия; гарантированную доставку текста ошибки обещать нельзя.

Переполнение outgoing не приводит к бесконечному накоплению: overflow guard закрывает медленного клиента. При этом все snapshots и обязательные ответы делят одну очередь; автоматического объединения промежуточных snapshots в текущем коде нет.

Источники: [settings.py](../../apps/game_server/src/mobachess_server/settings.py), [match commands](../../apps/game_server/src/mobachess_server/match/commands.py), [draft commands](../../apps/game_server/src/mobachess_server/draft/commands.py), [router.py](../../apps/game_server/src/mobachess_server/connection/router.py).

## 9 Как устроено игровое ядро

<!-- mermaid:id=core_layers -->
```mermaid
flowchart LR
  accTitle: Ядро и границы игровой логики
  accDescr: Ядро и границы игровой логики
  runtime["Серверный Runtime — порядок и хранение"]
  replay["ReplayRecorder — команда и точные clock reads"]
  game["Game — часы, ход, бюджет и публикация"]
  engine["ActionEngine — подготовка действия"]
  rules["rules.chess — геометрия и короли"]
  registry["HeroRegistry и HeroDefinition — поведение и hooks"]
  hero["Hero strategy — preview и HeroEffect"]
  state["Context, Piece, MechanicStates — данные партии"]
  systems["turn, items, economy, creation, history и реакции"]
  prepared["Prepared — полный кандидат и события"]
  snapshot["GameSnapshot — согласованное состояние"]
  runtime -->|доменная команда| replay
  replay -->|dispatch| game
  game -->|move или ability| engine
  engine -->|шахматные проверки| rules
  engine -->|герои и реакции| registry
  registry -->|preview| hero
  hero -->|читает| state
  engine -->|общие механики| systems
  engine -->|возвращает| prepared
  prepared -->|Game принимает допустимый результат| game
  game -->|snapshot| snapshot
```

`Game` — изменяемый агрегат партии. Он владеет доской и скрытыми фигурами, часами, текущей стороной, бюджетом составного хода, правами, механиками, историей и исходом. `GameSnapshot` — согласованный снимок, доступный для дальнейшего чтения.

`ActionEngine` готовит действие из `Context`, применяет шахматные проверки, поведение героя, стоимость, реакции и ограничения; возвращает `Prepared`. Проверки возможности продолжить/закончить ход и окончательная публикация принадлежат Game. Игровой отказ не должен оставлять частично применённые фигуры или ресурсы; течение реального времени рассматривается отдельно.

`HeroDefinition` и `HeroRegistry` связывают стабильные ID с правилами, телами, способностями, поведением и hooks: ограничениями, перехватами, реакциями, раскрытием, жизненным циклом и представлением. Каталог собирается явной регистрацией. Стратегия героя хранит правила; изменяемое состояние конкретной фигуры и длительных эффектов находится в данных партии и связано со стабильными ID.

Общие подсистемы вынесены в `rules`, `turn`, `items`, `economy`, `creation`, `history`, `mechanic`. `MechanicStates` хранит типизированные состояния через `MechanicKey`. Конкретные длительные эффекты и реакции располагаются также рядом с соответствующими героями.

Это Python-код внутри того же процесса. Ядро не зависит от FastAPI, WebSocket, gRPC, SQLAlchemy или клиентского renderer. Java служит эталоном миграционных проверок; JVM не участвует в исполнении онлайн-матча.

Источники: [Game](../../packages/game_core/src/mobachess_core/core/game.py), [ActionEngine](../../packages/game_core/src/mobachess_core/core/action_engine.py), [HeroDefinition](../../packages/game_core/src/mobachess_core/hero/definition.py), [HeroRegistry](../../packages/game_core/src/mobachess_core/hero/registry.py), [MechanicStates](../../packages/game_core/src/mobachess_core/mechanic/storage.py).

## 10 Что видят два игрока

<!-- mermaid:id=recipient_views -->
```mermaid
flowchart LR
  accTitle: Как скрытые данные превращаются в два разных Snapshot
  accDescr: Как скрытые данные превращаются в два разных Snapshot
  s["Один полный GameSnapshot"]
  w["ViewerContext WHITE из проверенного участника"]
  b["ViewerContext BLACK из проверенного участника"]
  wh["История наблюдений и ID для WHITE"]
  bh["История наблюдений и ID для BLACK"]
  vw["PlayerViewBuilder — проекция WHITE"]
  vb["PlayerViewBuilder — проекция BLACK"]
  cw["Snapshot игроку WHITE"]
  cb["Snapshot игроку BLACK"]
  s -->|общая версия состояния| vw
  s -->|общая версия состояния| vb
  w -->|сторона получателя| vw
  b -->|сторона получателя| vb
  wh -->|только разрешённая история| vw
  bh -->|только разрешённая история| vb
  vw -->|фигуры, события, ресурсы и статусы| cw
  vb -->|другой разрешённый payload| cb
```

Полный серверный `GameSnapshot` содержит приватные данные. `PlayerViewBuilder` получает snapshot и явный `ViewerContext`, построенный из проверенного участия в комнате. Для WHITE и BLACK формируются разные payload при одной версии состояния. Активная сторона не определяет сторону получателя.

Проекция фильтрует фигуры, мины и другие скрытые объекты, ресурсы, способности, события, составные атрибуты и причины отказов. Query API использует `visible_*` методы, а не полный внутренний список целей. Источник невидимой информации не отправляется клиенту с надеждой скрыть его renderer-ом.

`RecipientEventHistory` хранит события отдельно для каждого наблюдателя; клиент получает до 128 последних разрешённых событий. Раскрытие фигуры позднее не делает её прежние приватные действия публичными задним числом. `RecipientIdentities` выделяет получателю непрозрачные ID для вражеских иллюзий и маскирует связанные ссылки, чтобы ID не раскрывал источник.

Некоторые сведения о видимом противнике публичны по текущему контракту: например, инвентарь. Готовность, кулдауны и приватные данные способностей ограничены правилами проекции. Скрыты не все поля всех противников безусловно; политика задаётся на уровне конкретных данных.

Клиент хранит последнее подтверждённое представление и отдельно визуальное состояние. Анимация не меняет законность хода, очередь или серверный исход; при reconnect можно сразу восстановить актуальную доску.

Источники: [view_builder.py](../../apps/game_server/src/mobachess_server/match/view_builder.py), [visibility.py](../../apps/game_server/src/mobachess_server/match/visibility.py), [identities.py](../../apps/game_server/src/mobachess_server/match/identities.py), [ViewerContext](../../apps/game_server/src/mobachess_server/match/views.py).

## 11 Время disconnect и reconnect

<!-- mermaid:id=reconnect -->
```mermaid
flowchart LR
  accTitle: Обрыв соединения и серверные часы
  accDescr: Обрыв соединения и серверные часы
  lost["WSS разорван"]
  queue["Игрок ещё в очереди"]
  draft["Game ещё не создан"]
  game["Game уже существует"]
  remove["Убрать из живой очереди поиска"]
  pause["Приостановить драфт для обоих — grace 45 секунд"]
  continue["Часы Game продолжаются — disconnect не задаёт исход"]
  return["Новый ticket, Authenticate и ResumeMatch"]
  cancel["Истёк grace — отменить драфт"]
  view["Та же комната — DraftSnapshot либо Snapshot"]
  lost -->|до MatchFound| queue
  queue -->|detach| remove
  lost -->|драфт или подготовка| draft
  draft -->|detach| pause
  lost -->|после MatchStarted| game
  game -->|tick| continue
  pause -->|возврат вовремя| return
  pause -->|возврата нет| cancel
  continue -->|можно вернуться к текущей партии| return
  return -->|проверить участие| view
```

Один ticker выполняет `sleep(tick_seconds) → runtime.tick()` и последовательно обходит обычные незавершённые комнаты. Поэтому 0,2 секунды — настройка ожидания между обходами; фактический интервал включает обработку, запись и ожидание lock. Часы списывают реально прошедшее монотонное время, а не фиксированные 0,2 секунды за вызов.

При обрыве во время драфта/подготовки сервер сначала учитывает время до обрыва, затем останавливает драфт для обоих. На возврат даётся 45 секунд. Пока отсутствует хотя бы один участник, команды выбора и размещения героев получают `DRAFT_PAUSED`; Game не запускается. `Resign` остаётся доступен и в приостановленном драфте. Просроченный возврат не спасает комнату даже до следующего планового tick: deadline проверяется при attach.

Первый добровольный `Resign` до Game отменяет драфт. Повторный добровольный выход, пока соответствующий признак не снят завершением обычной партии, создаёт результат поражения. Timeout reconnect и добровольный выход имеют разные причины и последствия.

После создания Game обычный disconnect часы **не останавливает**. Отдельного поражения только за факт разрыва нет: возможен обычный timeout по часам. Новое соединение заменяет старое; старый reader больше не имеет права выполнять команды. Новый `Authenticate` сообщает активный match ID, затем `ResumeMatch` возвращает актуальное состояние.

Перезапуск процесса имеет другую политику времени: downtime сервера не списывается. Восстановленная Game получает новый monotonic anchor и продолжает часы после старта. Восстановленный драфт считает обоих участников отсутствующими: ранее отсутствовавшему сохраняется остаток grace, ранее подключённому даётся новый grace.

Источники: [Runtime attach detach advance tick](../../apps/game_server/src/mobachess_server/room/runtime.py), [reconnect budget](../../apps/game_server/src/mobachess_server/room/models.py), [core clock](../../packages/game_core/src/mobachess_core/core/game.py), [recovery checkpoint](../../apps/game_server/src/mobachess_server/recovery/checkpoint.py).

## 12 Локальное хранение и восстановление

<!-- mermaid:id=recovery -->
```mermaid
flowchart LR
  accTitle: Сохранение и восстановление Runtime
  accDescr: Сохранение и восстановление Runtime
  live["Runtime — все Room, receipts и bindings"]
  draft["Отдельные drafts — transcript BAN и PICK"]
  base["rooms/runtime.json — полная base"]
  wal["rooms/runtime.wal — structural patches и hash chain"]
  boot["Startup — получить файловый ownership lock"]
  load["Загрузить base и применить WAL patches"]
  validate["Проверить комнаты, Game, replay и bindings"]
  restore["Восстановить объекты и переякорить часы"]
  tasks["Запустить ticker и delivery"]
  live -->|первый durable checkpoint| base
  live -->|последующие commits с fsync| wal
  live -->|драфт сохраняется до принятия candidate| draft
  boot -->|один владелец каталога| load
  base -->|начальное состояние| load
  wal -->|подтверждённые изменения| load
  load -->|полное состояние| validate
  draft -->|сверить архив с checkpoint| validate
  validate -->|только если данные совместимы| restore
  restore -->|после успешного восстановления| tasks
```

В самостоятельном режиме каталоги по умолчанию находятся в `.local`. Интеграционный launcher переносит их под `GAME_DATA_DIRECTORY`; Compose монтирует этот путь в volume `game_data`.

| Файл относительно каталога данных | Что сохраняется |
| --- | --- |
| `rooms/runtime.json` | Первая полная base общего runtime с версией схемы и checksum |
| `rooms/runtime.wal` | Последующие commit frames: sequence, hash chain и структурные patches |
| `rooms/runtime.lock` | Файловый lock единственного владельца каталога |
| `drafts/<match_id>.json` | Transcript BAN/PICK и его метаданные |
| `results/<match_id>.json` | Неизменяемые факты результата и изменяемые статусы outbox |
| `results/delivery.lock` | Единственный владелец доставки при включённой интеграции |
| `invitations/claims.sqlite3` | Резервации использованных приглашений в интеграционном режиме |

Общий checkpoint содержит комнаты и полное состояние продолжения Game/Draft, replay, receipts, привязки игроков, поисковые request IDs, штрафы за выход, персональные истории событий и маски ID. Это больше, чем публичный Snapshot: например, нужны скрытые фигуры, состояние случайности и правила, счётчики повторений и оставшиеся reconnect budgets.

Первая запись room store — полная base; затем добавляются structural deltas в WAL. Запись завершается `fsync`; полные JSON сохраняются через временный файл, `flush/fsync`, атомарный replace и синхронизацию каталога. Это локальная долговечность на доступном файловом хранилище, без удалённой реплики.

При startup сервер получает ownership locks, загружает base и WAL, проверяет checksum/sequence/hash chain, восстанавливает и проверяет комнаты, bindings и replay, согласует отдельные draft archives. Только затем запускаются ticker и delivery. Неполная последняя строка WAL после crash игнорируется; повреждённая полная запись или несовместимое состояние останавливают загрузку.

Отдельный draft archive может успеть записаться раньше общего checkpoint. При восстановлении checkpoint задаёт подтверждённое состояние: совместимый неподтверждённый хвост transcript отбрасывается, несовместимость вызывает ошибку. Room checkpoint, draft archive и result outbox не составляют одну файловую транзакцию; согласованность обеспечивается порядком записи, повтором и reconciliation.

Не восстанавливаются сокеты, исходящие очереди, сама живая очередь ещё не подобранных игроков и изменения после последнего durable commit. Backend не хранит полное состояние незавершённых комнат и не может заменить потерянный локальный volume.

Источники: [room store](../../apps/game_server/src/mobachess_server/recovery/store.py), [checkpoint](../../apps/game_server/src/mobachess_server/recovery/checkpoint.py), [atomic files](../../apps/game_server/src/mobachess_server/infrastructure/files.py), [core recovery](../../packages/game_core/src/mobachess_core/persistence/recovery.py), [typed codec](../../packages/game_core/src/mobachess_core/persistence/codec.py).

## 13 Завершение матча и PostgreSQL

<!-- mermaid:id=result -->
```mermaid
flowchart LR
  accTitle: Завершение матча и независимая доставка результата
  accDescr: Завершение матча и независимая доставка результата
  rt["Game завершён — Runtime создаёт FinalMatchResult"]
  rs["Durable room checkpoint с final_result"]
  o["Durable result JSON — доступен worker"]
  cp["Runtime — locally_saved и общий checkpoint"]
  c["Финальный Snapshot — LOCAL_ONLY либо BACKEND_CONFIRMED"]
  w["Worker — durable SENDING и attempts плюс один"]
  b["gRPC SubmitResult с тем же match_id"]
  db["Backend — транзакция PostgreSQL либо совпавший дубликат"]
  ack["ACK — match_id и STORED либо ALREADY_STORED"]
  confirm["Worker — durable CONFIRMED"]
  status["Runtime callback — StorageStatus клиентам"]
  rt -->|сохранить терминальное состояние| rs
  rs -->|записать неизменяемые факты| o
  o -->|ветвь runtime| cp
  cp -->|после durable commit| c
  o -->|независимая ветвь доставки| w
  w -->|TLS и service token| b
  b -->|матч, драфт и статистика| db
  db -->|успех после commit| ack
  ack -->|проверить ACK и сохранить| confirm
  confirm -->|callback после local confirm| status
```

Game определяет исход; клиент не присылает доверенный результат. Runtime формирует `FinalMatchResult` со стабильным match ID, участниками, исходом и причиной, timestamps, настройкой часов, версиями правил/каталога/баланса, драфтом и окончательными размещениями.

Перед публикацией финала runtime сохраняет checkpoint с `final_result`, затем result file, затем общий переход с `locally_saved=True`. Падение между этими шагами разрешается повторной записью тех же фактов. Сразу после сохранения result file worker уже может независимо начать доставку, пока runtime завершает checkpoint и публикацию. До подтверждения backend клиент видит `LOCAL_ONLY`; после долговечного `CONFIRMED` — `BACKEND_CONFIRMED`. Доставка может завершиться ещё до первого финального Snapshot.

`DeliveryWorker` последовательно читает готовые записи outbox, отмечает попытку и вызывает unary gRPC `SubmitResult` по TLS с сервисным Bearer token. Deadline по умолчанию 5 секунд. На временных ошибках применяется exponential backoff с jitter, по умолчанию примерно от 1 до 60 секунд.

Backend проверяет сервисную авторизацию и факты результата. `MatchResultRecorder` одной транзакцией сохраняет матч, участников, драфт, размещения и обновляет статистику. PostgreSQL-уникальность `match_id` защищает от конкурентных повторов. Идентичные семантические факты дают `ALREADY_STORED` без повторного начисления; отличающийся результат с тем же ID даёт конфликт. ACK отправляется после выхода из транзакции с успешным commit.

Game worker принимает только `STORED` или `ALREADY_STORED` с тем же match ID. После локального durable `CONFIRMED` отправляется callback `StorageStatus`. Клиент может читать постоянную историю через HTTPS API backend.

Доставка — **at least once**: если ответ потерялся после backend commit, результат отправляется повторно. Однократный эффект в статистике обеспечивается идемпотентной транзакцией backend. Между локальными файлами game server и PostgreSQL нет общей распределённой транзакции.

<!-- mermaid:id=outbox -->
```mermaid
stateDiagram-v2
  accTitle: Независимый жизненный цикл доставки результата
  accDescr: Независимый жизненный цикл доставки результата
  state "PENDING — ожидает отправки" as pending
  state "SENDING — попытка отмечена на диске" as sending
  state "CONFIRMED — подходящий ACK сохранён на диске" as confirmed
  state "BLOCKED — требуется разбор причины" as blocked
  [*] --> pending
  pending --> sending: подошло время попытки
  sending --> confirmed: match_id и STORED либо ALREADY_STORED и durable confirm
  sending --> pending: временная ошибка и backoff
  sending --> pending: перезапуск до durable confirm
  sending --> blocked: конфликт, плохие данные или постоянный отказ
```

После перезапуска `SENDING` возвращается в `PENDING`: неизвестно, успел ли backend сохранить результат. Конфликт, плохие данные или постоянный отказ переводят запись в `BLOCKED`. Для `INTERNAL` worker прекращает автоматические повторы при общем attempts не меньше трёх. Публичного API автоматического разблокирования записи в изученном коде нет.

Worker хранит итог и драфт, **полный игровой replay по этому gRPC не передаётся**. Доступность replay в локальном архиве и наличие матча в постоянной истории — разные возможности.

Источники: [final result](../../apps/game_server/src/mobachess_server/result_delivery/domain.py), [LocalResultStore](../../apps/game_server/src/mobachess_server/result_delivery/local_store.py), [worker](../../apps/game_server/src/mobachess_server/result_delivery/worker.py), [gRPC reporter](../../apps/game_server/src/mobachess_server/result_delivery/grpc_reporter.py), [backend gRPC](../../../ChessBackendPy/src/cg_backend/matches/grpc.py), [backend transaction](../../../ChessBackendPy/src/cg_backend/matches/recording.py).

## 14 Replay и восстановление решают разные задачи

`ReplayRecorder` сохраняет исходное состояние, команды `TICK`, `MOVE`, `CAST`, `END_TURN`, `RESIGN`, операции с предметами, точные чтения clock, результат и before/after hashes и versions. Неизменяющие версию последовательные ticks объединяются.

При restart runtime восстанавливает сохранённое полное состояние, проверяет цепочку replay и совпадение конечного hash/version. **Все игровые команды заново при startup не исполняются.** Offline `replay()` создаёт отдельную Game, повторяет команды с записанным временем и проверяет каждый шаг. CLI находится в `tools/replay/replay_match.py`; он умеет выбирать матч и шаг, экспортировать replay и snapshot.

Старый checkpoint без записанной истории начинает origin `RECOVERED_CHECKPOINT`. До этого origin прошлое не выдумывается. Replay содержит приватное серверное состояние; он не является публичным журналом обычного клиента.

Источник: [replay engine](../../packages/game_core/src/mobachess_core/replay/engine.py), [replay CLI](../../tools/replay/replay_match.py).

## 15 Песочница

<!-- mermaid:id=sandbox -->
```mermaid
flowchart LR
  accTitle: Песочница в том же игровом процессе
  accDescr: Песочница в том же игровом процессе
  c["Клиент — отдельный SANDBOX ticket"]
  ws["WSS /ws/sandbox"]
  rt["SandboxRuntime — отдельные dict и lock"]
  room["SandboxRoom — один principal управляет сторонами"]
  editor["SandboxEditor и Game с SandboxPolicy"]
  view["Персональный Snapshot — часы остановлены"]
  c -->|Authenticate| ws
  ws -->|SandboxJoin и команды| rt
  rt -->|создание и версия| room
  room -->|редактирование и действия| editor
  editor -->|проекция| view
  view -->|WSS| c
```

`/ws/sandbox` работает в том же процессе, но использует отдельный `SandboxRuntime`, свои комнаты, connections и lock. В интеграционном запуске ему передаётся verifier режима `SANDBOX`.

Один principal управляет сторонами текущей Game. Доступны размещение, удаление фигур, сброс ресурсов и поддерживаемые игровые действия. `SandboxPolicy` меняет соответствующие игровые ограничения; часы не идут. Это отдельный режим редактора, а не обычная двухпользовательская комната.

Для sandbox `_persist()` не сохраняет authoritative checkpoint, обычный ticker его не обходит, результаты не доставляются backend. Reconnect возможен к живой комнате в текущем процессе; после его перезапуска долговечного восстановления sandbox нет.

Источники: [SandboxRuntime](../../apps/game_server/src/mobachess_server/sandbox/runtime.py), [SandboxEditor](../../packages/game_core/src/mobachess_core/sandbox/editor.py), [SandboxPolicy](../../packages/game_core/src/mobachess_core/sandbox/policy.py).

## 16 Health остановка и отказоустойчивость

`/health/live` сообщает, что процесс отвечает. `/health/ready` проверяет здоровье локального хранения и работающий ticker; при включённой доставке — также состояние delivery worker. Это не проверка успешного commit каждого результата и не синхронная проверка PostgreSQL из игрового процесса.

Неожиданная ошибка ticker или delivery worker завершает соответствующую task и приводит к неготовности. Автоматического перезапуска этих задач внутри приложения нет. Повреждённый result JSON может остановить delivery loop всех результатов. Отдельный monitor опрашивает health и подсчитывает состояния файлов outbox с периодом 15 секунд.

Штатный shutdown отменяет и дожидается ticker, выполняет завершающий runtime tick, останавливает delivery, закрывает reporter и сокеты, освобождает locks. Универсального ограниченного drain для зависшего файлового I/O в этом контуре нет. Readiness сама по себе не является middleware, автоматически запрещающим любые команды уже допущенных клиентов.

Источники: [app lifecycle](../../apps/game_server/src/mobachess_server/app.py), [delivery loop](../../apps/game_server/src/mobachess_server/result_delivery/worker.py), [monitor](../../../ChessBackendPy/deploy/monitor.py).

## 17 Ограничения текущей архитектуры для обсуждения

| Подтверждённое устройство | Практическое следствие | Вопрос дальнейшего проектирования |
| --- | --- | --- |
| Один общий Runtime.lock и ожидание диска под ним | Медленная комната или запись задерживает остальные | Нужны ли независимые последовательные контуры комнат и отдельная граница lobby |
| Core, projections и encoding работают в event loop | Дорогой расчёт задерживает чтение, таймеры и другие матчи | Какие операции дороги по измерениям и где их исполнять |
| Один процесс и локальные индексы | Дополнительные Uvicorn workers не разделят комнаты | Как маршрутизировать reconnect к владельцу комнаты и распределять поиск |
| Файловый ownership lock | Один каталог данных может иметь только одного владельца | Как обеспечить takeover и репликацию при нескольких узлах |
| Завершённые комнаты остаются в памяти/checkpoint | Объём состояния и работа с ним растут с историей | Когда архивировать и удалять terminal rooms |
| Нет автоматической WAL compaction/rotation | WAL и время загрузки могут расти | Когда создавать новую base и как хранить архив |
| Полные snapshots и частые ticks | Работа и исходящий трафик растут с числом комнат | Нужны ли clock-only сообщения, объединение snapshots или дельты |
| Room receipts имеют жёсткий предел | После лимита новые мутации отклоняются | Как ограничить dedup по времени и сохранить корректность повторов |
| Outbox последовательно сканирует result files | Стоимость обхода растёт; долгий RPC задерживает следующие записи | Нужны ли индекс готовых записей, параллелизм и retention |
| Нет автоматического выхода из BLOCKED | Исправление внешней причины само не возобновляет отправку | Как оператор проверяет и повторно запускает конкретный результат |
| Полный replay хранится локально | Потеря volume лишает replay и незавершённых состояний | Где резервные копии, срок хранения и API получения replay |
| WSS проверяет автономный краткоживущий билет | Logout не отзывает уже открытый игровой канал | Нужна ли политика отзыва активного игрового доступа |

Ёмкость по числу одновременных комнат из этой структуры не следует. Для неё нужны замеры задержек команд и tick, стоимости projections/encoding, объёма состояния и поведения диска на реальной нагрузке.

Сначала имеет смысл согласовать три продуктовых требования: целевое число одновременных матчей, допустимую потерю времени/состояния при падении и правила хранения replay/истории. Они определяют необходимость нескольких владельцев комнат, репликации, нового формата доставки состояния и архивирования.

## 18 Основание описания и проверка схем

Исходная база `ChessGameServerPy`: commit `98c63f2027db0ca44c8e3a1c93ec748b5188ae19`. `ChessBackendPy`: commit `8522493addbe313ce91468f5a5b5ada926fb1963`. Это описание исходников и конфигурации запуска, а не измерение работающего стенда. Код приложений и данные не изменялись.

Общие `docs/ARCHITECTURE.md`, `docs/STRUCTURE.md` и часть README совмещают целевые планы и описание раннего этапа. Например, в них ещё встречается отложенная регистрация, тогда как отдельный backend уже содержит аккаунты и выдачу подписанных билетов. Выше реализация отделена от таких планов; отсутствующие абстракции не нарисованы как работающие компоненты.

В исходниках есть проверки соответствующих сценариев: `apps/game_server/tests/integration/`, `draft/`, `recovery/`, `result_delivery/`, `match/visibility/`, `replay/`. Для этого описания тесты не запускались: факты сверены статическим чтением реализации и связанных проверок.

Схемы созданы навыком Mermaid Diagrams как canonical v2, проверены JSON Schema и статическим lint. Синтаксис структурированных builders рассчитан на профиль Mermaid `11.16.1`. Локального `mmdc` нет, поэтому принятие схем конкретным Mermaid renderer здесь не проверено. `structural-preview.html` показывает структурное превью инструмента и не является рендером Mermaid.

Файлы рядом с этим документом:

- [diagrams.md](diagrams.md) — все 12 схем без поясняющего текста;
- [diagrams.json](diagrams.json) — редактируемый canonical v2;
- отдельные `.mmd` — по одной схеме для Mermaid-редакторов;
- [structural-preview.html](structural-preview.html) — автономное структурное превью без внешних ресурсов.

Для переноса в другое обсуждение достаточно этого `README.md`: полный текст и весь Mermaid-код находятся внутри одного файла. Ссылки на исходники относительные и рассчитаны на соседние checkout проектов; названия модулей и commit IDs сохраняют смысл вне этой рабочей копии.
