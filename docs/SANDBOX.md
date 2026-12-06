# Серверная песочница

Канал `/ws/sandbox` доступен в локальном режиме `MOBACHESS_LOCAL_MODE=true`.
В режиме аккаунтов (`local_mode=False`) он по умолчанию отсутствует и включается
только при явной передаче отдельного `sandbox_verifier` в фабрику приложения:

```python
create_app(settings, verifier=match_admission, sandbox_verifier=sandbox_admission)
```

`sandbox_verifier: TicketVerifier | None = None` — последний необязательный
аргумент `create_app`; прежние позиционные вызовы сохраняются. Обычный `/ws`
всегда использует `verifier`. Песочница использует отдельный проверяющий допуск,
который должен принимать билеты режима SANDBOX и отклонять билеты MATCH.
Для аккаунта backend выдаёт отдельный билет через
`POST /v1/game-access/sandbox/ticket`; launcher внедряет соответствующий
route-specific verifier. Сам игровой сервер не выдаёт билеты и не включает
локальные `alice-local`/`bob-local` из-за наличия account sandbox.
В локальном режиме без отдельного `sandbox_verifier` сохраняется прежний
допуск через обычный `verifier`.

Допуск, Envelope протокола 1, ограничения сообщений и отправка событий используют
общий WSS router. Обычный `/ws` работает независимо: одинаковая проверенная
личность может одновременно подключаться к игре и песочнице без замены сокетов.
Каждому игроку принадлежит личная комната. Песочницы не участвуют в очереди,
checkpoints матчей, локальных результатах или доставке результата бэкенду.
Они живут в памяти процесса: reconnect восстанавливает комнату, перезапуск
сервера создаёт новую.

## Вход и команды

1. `Authenticate` с ticket выбранного режима: SANDBOX-билет аккаунта либо локальный билет
   (`alice-local` или `bob-local`) только при стандартном local verifier.
2. `SandboxJoin` с payload `{}`, без match_id и expected_version. Сервер возвращает CommandResult,
   MatchFound с phase `MATCH`, mode `MOBA`, side текущей активной стороны и обычный Snapshot.
3. Все последующие игровые команды содержат match_id из MatchFound. Мутации требуют
   expected_version последнего Snapshot; request_id остаётся стабильным при повторной доставке.

Snapshot добавляет `sandbox: {enabled: true, unlimited: true, catalog: [...]}`.
Элемент catalog содержит `body`, nullable `hero_id`, `title`. Каталог содержит шесть обычных тел
PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING и публичных героев из registry. Внутренние фигуры
(иллюзии, яйцо, Баба Яга, Supernova) создаются собственными механиками, а не инструментом размещения.

Команды редактора:

| type | payload |
| --- | --- |
| SandboxPlace | `{body:"ROOK",hero_id:"PUDGE",side:"WHITE",position:{row:3,column:3}}` |
| SandboxClear | `{}` |
| SandboxResetResources | `{}` |

SandboxPlace принимает только пустую клетку и комбинацию из серверного каталога. Обычная фигура
имеет hero_id null. Инструмент KING переставляет существующего короля своей стороны, сохраняя ID,
поэтому второго короля создать нельзя. Редактирование атомарно: отказ не меняет позицию.
SandboxClear оставляет двух королей a1/h8, очищает механики и предметы, возвращает деньги;
активная сторона, номер хода и журнал событий сохраняют непрерывность. ID удалённых фигур не
переиспользуются. SandboxPlace и SandboxClear доступны после завершения позиции.

Обычные MovePiece, EndTurn, CastAbility, BuyItem, UseItem, DestroySight и запросы Targets работают
через тот же обработчик и настоящее ядро. viewer_side всегда равна active_side: игрок управляет
обеими сторонами; клиенту не требуется переворачивать доску. EndTurn может пропускать ход в
песочнице, но не разрешён при шахе. Все обычные правила перемещения, допустимых целей, иммунизов,
статусов, занятых клеток и инвентаря остаются в ядре.

Политика песочницы сохраняется в GameSnapshot/полном GameState через штатный codec. Она выключает
течение часов, стоимость способности и общий лимит способности за ход. Герои размещаются с
полной шкалой ультимейта и cooldown 0 через HeroRegistry.replenish. Магазин использует обычные
цены, три слота, ограничения покупок/предметов и реальные эффекты. Обе стороны начинают с 1000
золота. SandboxResetResources возвращает эти деньги, ресурсы героев и бюджет предметов текущего
хода, сохраняя размещение, инвентарь и эффекты. Snapshot.clock.running_side равна null.

## Локальный запуск

В PowerShell из корня Python-репозитория, с уже существующими TLS-файлами:

```powershell
$env:MOBACHESS_LOCAL_MODE = "true"
$env:MOBACHESS_HOST = "127.0.0.1"
$env:MOBACHESS_PORT = "8765"
$env:MOBACHESS_TLS_CERTIFICATE = ".local/tls/localhost.crt"
$env:MOBACHESS_TLS_KEY = ".local/tls/localhost.key"
$env:MOBACHESS_ROOM_DIRECTORY = ".local/sandbox-dev/rooms"
$env:MOBACHESS_DRAFT_DIRECTORY = ".local/sandbox-dev/drafts"
$env:MOBACHESS_RESULT_DIRECTORY = ".local/sandbox-dev/results"
.venv/Scripts/python -m mobachess_server.main
```

Проверки: `python -m pytest packages/game_core/tests/sandbox apps/game_server/tests/integration/test_sandbox.py -q`.
Интеграционный набор включает настоящий TCP WebSocket через uvicorn, авторизацию, повтор команды,
конфликт request_id, устаревшую версию, смену стороны, магазин, reconnect и изоляцию каналов.
