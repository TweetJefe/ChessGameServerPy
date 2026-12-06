# Эквивалентность Ebisu с Java

Дата: 1 декабря 2026 года. Эталон: Java `86d2dba1933e3f1154ec704387659a52a8c613e7`, замороженная копия `.migration/java-baseline` (см. [JAVA_BASELINE.md](JAVA_BASELINE.md)). Отображаемое имя Python — Ebisu; идентичности героя `PUDGE` и способностей `HOOK`, `SWALLOW` сохранены.

## Исполняемый эталон

`tools/migration/java/java_ebisu_fixture_runner.java` — внешний headless adapter настоящего `game.core.Game`. Он компилируется отдельно в `.migration/ebisu-fixture-runner`, вызывает публичные `Game.fromMobaPosition`, `Game.fromSnapshot`, `useAbility`, `moveFigure`, `endTurn`, `getAbilityAvailability`, `getAbilityTargets` и экспортирует результаты команд вместе с полными наблюдаемыми состояниями. Исходники Java не изменяются. Предустановленные charge/cooldown создаются через публичные immutable `PieceState.withAbilityState` и `Game.fromSnapshot`, а дальнейшие изменения выполняет Java engine.

Регенерация из корня Python-проекта:

```powershell
python tools/migration/java/java_ebisu_fixture_runner.py --java-home C:/Users/Aleksandr/.jdks/ms-21.0.13.0.2
```

Требуется заранее собранный baseline `engine/build/classes/java/main`. Adapter использует только JDK и engine classes. Python-реализация не импортируется при создании эталона и не вычисляет ожидаемые результаты. Результат — `tests/fixtures/ebisu_java_commands.ndjson`: 115 наблюдений, 26 независимых сценариев. Полный Java test suite повторно не запускался; известные исходные падения не скрываются этим срезом.

## Что сравнивается

`tests/differential/test_ebisu_java.py` параметризован по сценариям. Каждая Python-партия создаётся из экспортированного начального Java состояния через `Game.from_pieces`. Начальные castling_rights и en_passant_target также передаются явно из Java; все исходные 22 сценария имеют пустой набор прав рокировки. Сохраняются настоящие Java ID (начинаются с 33); они не заменяются ID по позиции или безымянным отсортированным набором фигур.

После каждого действия сравниваются принятие и точная причина отказа, version, сторона и номер хода, оба бюджета действий, права рокировки и en passant, все фигуры включая swallowed/captured, ID пассажира, charge/cooldown, gold в половинах, часы, outcome и весь журнал событий в исходном порядке. Отдельно сопоставляются availability и множество допустимых целей каждого находящегося на доске Ebisu. Проверяется чистота queries и snapshot при продвижении инъецированных часов.

Допустимые адаптации представления: объект Position ↔ пара row/column, Java `NONE` hero ↔ Python `None`, Java `IN_PROGRESS` ↔ Python `None`, имена полей событий. Сторона события восстанавливается из actor ID; для END_TURN — из начальной стороны и номера хода. Сообщения отображения не сравниваются, поэтому переименование «Пудж» → Ebisu не меняет семантический контракт. Порядок событий и реакций не сортируется. Цели запросов сравниваются как позиции, без требования порядка обхода.

## Сценарии

- HOOK во всех восьми направлениях до трёх клеток, соседняя цель без перемещения, союзная цель, повторное применение, расход cooldown и единственного ability budget.
- Отказы: чужой игрок, отсутствие ultimate charge до проверки цели, собственная фигура как цель, иммунитет короля до range, блокирование луча, превышение range и не лежащая на луче цель, пустая цель/источник, обычный актор без героя, актор противника.
- SWALLOW по диагонали, вражеская цель, расход charge, независимость от HOOK cooldown и сохранение cooldown, приоритет ALREADY_SWALLOWED перед нехваткой charge.
- Обычные взятия начисляют charge с верхней границей и gold; последующее SWALLOW списывает charge.
- Смерть загруженного Ebisu возвращает того же союзника, который захватывает нападающего; два загруженных Ebisu дают цепочку двух ответных взятий с точным порядком ID, событий и начислений.
- Взятие загруженного Ebisu королём и ответное взятие, оставляющее атакующего короля под шахом, отклоняются с rollback полного состояния.
- HOOK cooldown уменьшается только в начале собственного хода, включая swallowed Ebisu.
- Способность до обязательного хода отклоняется с NO_MOVE_AFTER_ABILITY, когда продолжение невозможно; SWALLOW собственного щита короля отклоняется без мутации.

Основание сценариев: `composeApp/src/jvmTest/java/game/core/MobaGameTest.java`, `game/heroes/pudge/PudgeHeroTest.java`; приоритеты и реакции дополнительно сверены с `PudgeHero`, `AbstractHero`, `ActionEngine`, `CaptureReactions`, `SwallowMechanic`, `TurnFlowEngine` и `GoldEngine` в baseline.

## Рокировка и en passant

Дополнительно реально исполнены четыре независимых сценария; для всех 115 состояний теперь сравниваются сами `castling_rights` и `en_passant_target`:

- `loaded_castling`: Ebisu a1 проглатывает союзника a2; король e1 выполняет c1. Ebisu переносится на d1 с тем же ID и stored_piece_id, а право рокировки исчезает.
- `hook_opponent_rook_rights`: Ebisu a5 подтягивает чёрную ладью a8 на a6. Чёрное право длинной рокировки удаляется.
- `hook_vulnerable_pawn_ep`: чёрная пешка d7→d5 создаёт цель d6, которая сохраняется после end_turn; белый HOOK с b5 подтягивает пешку на c5 и очищает EP.
- `swallow_vulnerable_pawn_ep`: после d7→d5 собственный Ebisu c5 проглатывает уязвимую пешку d5. EP очищается.

## Выполненные проверки

Java adapter реально скомпилирован и выполнен JDK 21. Первый differential прогон: 21 passed / 1 failed. Обнаружено несовпадение точной причины в сценарии `no_move_after_ability`: Java NO_MOVE_AFTER_ABILITY, Python KING_IN_CHECK. Оно исправлено в ядре; ожидание не изменено. После исправления выполнено `.venv/Scripts/python.exe -m pytest tests/differential/test_ebisu_java.py -q --tb=short`: **26 passed**, 115 наблюдений с полным состоянием и запросами. Семантический `event.kind` сравнивается напрямую, без преобразования HOOK/SWALLOW в ABILITY_USED. Повторная компиляция/регенерация Java дала побайтово тот же fixture: SHA256 `566D4DAE61987B9D57871B4B1012A7C3AD67647AB950BE3E8C158C1ADFBBFA4F`.

Ruff новых Python adapter/test: passed (`--no-cache`, поскольку sandbox чтения не позволяет создавать cache в целевом проекте без эскалации).

Этот набор доказывает совпадение перечисленных сценариев с исполняемым эталоном. Он не заявляет полной эквивалентности всех героев, предметов, terrain и иных Java механик.
