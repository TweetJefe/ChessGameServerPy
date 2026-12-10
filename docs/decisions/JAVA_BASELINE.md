# Java-эталон первого среза ядра

Дата проверки: 1 декабря 2026 года.

## Зафиксированный источник

- Исходный проект: `C:/Users/Aleksandr/IdeaProjects/Moba Chess`.
- Commit: `86d2dba` (полный идентификатор хранится в документации аудита оркестратора).
- Изолированная копия: `.migration/java-baseline`, созданная из HEAD без art.
- Исходники, зависимости и конфигурация эталона не изменялись. Gradle output находится внутри изолированной копии; внешний fixture runner и его классы — в `.migration/fixture-runner`.
- Исторический `BUILD_BASELINE` не заменяет результаты текущего запуска ниже.

## Актуальная проверка Java

JDK: `C:/Users/Aleksandr/.jdks/ms-21.0.13.0.2`, Microsoft OpenJDK `21.0.13.0.2+1-LTS`. Системный PATH указывал на Java 8; запуск выполнен с явно установленным JAVA_HOME и добавленным JAVA_HOME/bin в начало PATH.

Команда из `.migration/java-baseline`:

```powershell
.\gradlew.bat :composeApp:jvmTest :client-libgdx:jvmTest --console=plain
```

Фактический результат: `BUILD FAILED in 2m 27s`. Сводка XML:

| Модуль | Тестов | Падений | Ошибок |
| --- | ---: | ---: | ---: |
| composeApp | 884 | 30 | 0 |
| client-libgdx | 77 | 0 | 0 |

Падения composeApp по классам: ChronomlinTest 1, KikimoraTest 2, LeshyHeroTest 1, PhoenixHeroTest 9, ShivaHeroTest 4, SupernovaHeroTest 9, ZeusTest 1, PhoenixUiTest 3. Это результат неизменённого Java-эталона до интеграции Python; они не являются регрессиями переноса. Исправление игровых правил в этот срез не входит.

Полный вывод: `.migration/java-baseline-test.log`. XML и HTML: `.migration/java-baseline/{composeApp,client-libgdx}/build/test-results/jvmTest` и `build/reports/tests/jvmTest`.

## Исполняемый эталон команд

`tools/migration/java/java_fixture_runner.java` — внешний headless adapter, использующий настоящий `game.core.Game`, управляемый `AtomicLong`/`LongSupplier` и сериализацию JSON без новых библиотек. Он печатает NDJSON; `tools/migration/java/java_fixture_runner.py` компилирует его отдельно и сохраняет stdout в `tests/fixtures/java_moba_commands.ndjson`.

Для обычной стартовой MOBA-доски без героев adapter вызывает приватный конструктор `(int, GameMode, LongSupplier, HeroRules)` через Java reflection. Это настоящий конструктор эталона, без изменения его логики. Публичный `fromMobaPosition` сначала создаёт стандартную доску, затем перестраивает её и выдаёт IDs 33–64. Обычный конструктор создаёт IDs 1–32 за один проход, что соответствует Python-конструктору. Такой явный выбор начального состояния сохраняет строгое сравнение идентификаторов. Вызов `startClock(600)` даёт начальную version=1.

Повторное получение fixture (после сборки `:engine:classes`):

```powershell
.\.venv\Scripts\python.exe tools/migration/java/java_fixture_runner.py --java-home C:\Users\Aleksandr\.jdks\ms-21.0.13.0.2
.\.venv\Scripts\python.exe -m pytest tests/differential -q
```

11 последовательных наблюдений из Java: начальное состояние; отказ endTurn до движения (`MOVE_REQUIRED`); белая a2–a3; повторное движение (`MOVE_ALREADY_USED`); белый endTurn; отказ команды белых в ход чёрных (`WRONG_PLAYER`); незаконная a7–b5 (`ILLEGAL_MOVEMENT`); чёрная a7–a6; чёрный endTurn; timeout белых; отказ после конца (`GAME_OVER`).

Сравниваются exact IDs, тела/стороны/координаты всех фигур, version, active, номер хода, moveUsed, обе суммы наносекунд, runningSide, winner/reason/finished и accepted/code каждого результата. Начальные часы 600 секунд; управляемые времена 0,1,3,5,6,603 секунд. На последнем tick побеждают чёрные, белые часы равны нулю.

Единственное семантическое преобразование: Python `Outcome.reason=None` обозначает продолжающуюся партию, Java использует `IN_PROGRESS`. Оно явно записано в projection; победитель NONE соответствует Python None. Игровые значения или коды отказов не подменяются.

Python snapshot по согласованному сетевому контракту чистый; отдельная проверка увеличивает управляемое время на наносекунду между чтениями и требует неизменности snapshot. В Java getSnapshot сам обновляет часы; для сравнения вызов Java snapshot и Python tick/команда выполняются на одинаковой временной отметке. Это осознанная адаптация API чтения, а не утверждение об идентичности побочных эффектов Java getSnapshot.

Результат первой проверки: `1 passed in 0.02s` (11 сравнений последовательных состояний). Герои, abilities, экономика, драфт, видимость и графика этим harness не покрыты. Полная эквивалентность ядра не заявляется.

## Независимая эквивалентность нового MatchDraft

Дополнительная проверка 1 декабря 2026 года выполнена отдельным внешним adapter `tools/migration/java/java_draft_fixture_runner.java`. Он создаёт настоящий `game.draft.MatchDraft(HeroRules.defaults(), LongSupplier)` из уже собранного замороженного Java-эталона. Полный Java baseline повторно не запускался. JSON печатается без сторонних библиотек; runner использует только классы baseline и JDK 21. Команда регенерации:

```powershell
.\.venv\Scripts\python.exe tools/migration/java/java_draft_fixture_runner.py --java-home C:\Users\Aleksandr\.jdks\ms-21.0.13.0.2
.\.venv\Scripts\python.exe -m pytest tests/differential/test_java_draft_commands.py -q
```

Fixture: `tests/fixtures/java_draft_commands.ndjson`; Python comparison: `tests/differential/test_java_draft_commands.py`. Фактический результат: `4 passed in 0.06s`, 56 последовательных наблюдений из Java:

- `mixed_manual_preparation`: 31 наблюдение. Все 16 действий в историческом порядке ban/pick (`match-draft-v1`); elapsed первого действия 30 секунд, пятого 25 секунд, остальных 1 секунда. Это проверяет расход общего резерва, сохранение его между собственными действиями и сброс базовых 20 секунд. Также проверены WRONG_SIDE, WRONG_PHASE, UNAVAILABLE_HERO, INVALID_SQUARE, NOT_SELECTED; ручная расстановка, её очистка и перенос; границы подготовки 15 секунд минус 1 нс и ровно 15 секунд; авторасстановка оставшихся героев, сохранение ручной позиции, отказ изменений после COMPLETE.
- `boundaries_expired_consecutive`: 12 наблюдений. После трёх ручных действий проверяются базовая граница 20 секунд, истечение первого собственного выбора в 80 секунд и следующего собственного выбора в 100 секунд; состояния непосредственно перед границами отличаются на 1 нс. Просроченная команда возвращает ACTION_EXPIRED и не превращается в выбор следующего последовательного шага. Поздний tick затем догоняет оставшиеся действия и подготовку.
- `delayed_tick_full_catchup`: 5 наблюдений. Единственный tick на 1000 секундах выполняет все 16 автоматических действий и завершает подготовку без перезапуска дедлайнов. Первые два elapsed равны 80 секундам, остальные 14 — 20 секундам. Повторный tick и более поздний tick сохраняют состояние и журнал.
- `role_feasibility`: 8 наблюдений. После шести ручных действий отклоняется ban необходимой ладьи (`ROSTER_WOULD_BE_IMPOSSIBLE`) без изменения журнала.

Сравниваются phase, step, expected side/kind, оба резерва и таймеры, весь каталог и доступные герои, bans/rosters, assignments и placementTargets для каждого героя и каждой стороны. Журнал сравнивается полностью и в исходном порядке: index, side, kind, hero, automatic, elapsed_ns. Сохранённые snapshots проверяются на неизменность записанного журнала; snapshot при увеличении источника времени без команды остаётся чистым.

Java getSnapshot читает время для countdown, не выполняя auto-actions; Python по согласованному контракту имеет pure snapshot. Поэтому наблюдения времени выполняются после явного tick или команды в обеих реализациях, на одинаковой временной отметке. Перед просроченной командой Python tick не добавляется: именно сама команда должна вернуть ACTION_EXPIRED.

Отдельно проверяется конечный `completedDraft`: составы и позиции сравниваются в точном порядке/координатах. Только список bans в конечном совместимом Java-представлении нормализуется сортировкой: Java экспортирует его через старый Draft по раундам WHITE/BLACK, а новый MatchDraft хранит настоящий смешанный порядок. Семантика конечного состава — множество исключённых героев. Хронология не восстанавливается из этого экспорта и не нормализуется: реальные MatchDraft bans и actions сравниваются точно. Такая проверка подтверждает необходимость отдельного DraftTranscript.

В этих сценариях различий поведения Python и Java не обнаружено. Они не подтверждают реализацию abilities самих героев или эквивалентность произвольных пользовательских каталогов.
