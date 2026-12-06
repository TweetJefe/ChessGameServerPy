# Независимая эквивалентность последних пяти героев

Эталон: неизменяемый Java snapshot `.migration/java-baseline`, commit `86d2dba`. Источники находятся в `composeApp/src/jvmMain/java`; исполняемые engine classes — в `engine/build/classes/java/main`. Adapter компилируется отдельно в `.migration/final_five-fixture-runner`. Исходники эталона не изменяются.

## Воспроизведение Java

```powershell
.venv/Scripts/python.exe -X utf8 tools/migration/java/java_final_five_fixture_runner.py --java-home C:/Users/Aleksandr/.jdks/ms-21.0.13.0.2
```

Generator запускает две свежие JVM и требует полного байтового равенства NDJSON до записи fixtures. Время подменено `AtomicLong`, seed summons `1234567`, Supernova `7654321`, Wukong `314159`, Shiva `271828`. Все начальные ID получены реальным Java engine; ресурсы ограничены настоящим native capture cap. Выбор доступной команды перебирает упорядоченные native requests на независимой копии Java snapshot. В fixture записана уже конкретная команда, а Python исполняет её без повторного выбора.

## Независимое сравнение Python

```powershell
.venv/Scripts/python.exe -X utf8 -m pytest -p no:cacheprovider tests/differential/test_final_five_java.py -q
```

После каждого действия сравниваются accepted/code, точные ID и тела фигур, статусы, cooldown/ultimate, коробка/оглушение/горшок, бюджет и очередь, версия, часы, экономика и её capture history, упорядоченные события с borrowed/copied metadata, права/EP, исход, terrain/mines/summons/lightning/Faun/Leshy/Phoenix/Supernova и полные immutable состояния spells/positionHistory/turnFlow/creation/clown/Wukong/Shiva.

Отдельно проверяются active-side baseline availability, legal moves, targets, borrowed targets и второй шаг выбора destination. Каждый пакет query обязан оставить snapshot неизменным; чтение snapshot при изменённом внешнем времени также не продвигает часы. Для Lotus сравнивается матрица reveal по обоим цветам, всем 64 клеткам и всем трём source concealment kinds, включая явный запрет reveal ILLUSION.

Нормализация ограничена представлением: координаты, имена полей датаклассов, NONE/null, SquareColor и порядок unordered maps/sets. Порядок событий, суммы, сроки, RNG cursor, source ID, hero ID, названия способностей и коды отказов не меняются. Side skip-event читается из его explicit side attribute: actor при этом принадлежит источнику пропуска, а event — пропущенной стороне.

## Сценарии

Основные ветви: приоритет wrong player/resource/target/budget; DISPLACE self/enemy с отдельной destination; BOX/ILLUSION и их истечение; composite ILLUSION с атомарным follow-up move/end-turn; shared movement group и третье запрещённое перемещение; fake hit и смерть original; Wukong форма/возврат/клонирование; Strix история двух завершённых ходов, skip sequence и новые бюджеты; Shiva Lotus/expiry/detection, реальные смерти и native/borrowed revival с сохранёнными corpse IDs и новым creation ledger; timeout.

Для всех основных исходных героев перебираются native active abilities с реальным исполнением, затем COPY_SPELL, немедленный отказ после использованного бюджета и mature borrowed execution. Отдельно проверяются derived Supernova и пустая копия иллюзии. Это ограниченный набор наблюдений: невозможность native cast в конкретной расстановке фиксируется точным source rejection, а не выдаётся за проверенное успешное borrowed execution. Полное комбинаторное покрытие всех пар эффектов и всех очередностей не заявляется.

## Граница сетевой адаптации

Этот harness проверяет baseline active-side локальные запросы и само игровое ядро. Он не подтверждает равенство Java сетевому протоколу и не подменяет отдельные recipient-based PlayerView, authorization, privacy и HTTP/WSS проверки. Новые серверные recipient queries являются явно отдельной адаптацией.

## Наблюдаемые ограничения bounded набора

Успешные borrowed ветви охватывают 26 различных способностей. В общей расстановке native Strix rewind не имеет достаточной истории, Chronomlin grapple — подходящей геометрии, Zeus thunderstorm — заряженных целей, Crow steal — золота, а COPY_SPELL другого Ginseng — последнего чужого cast. Native Strix rewind и native/borrowed Shiva rebirth покрыты отдельными сценариями. Для mature borrowed Leshy forest, Clay Pot и Swallow общая расстановка оставляет только source rejections; успешное borrowed применение этих трёх действий здесь не заявляется. Нативная детонация может удалить самого источника, поэтому её successful native cast не означает возможность последующего COPY_SPELL. Окончательный перечень приведён ниже.

Копирование стратегий проверяется с prototype rules каждого source owner. Произвольные пользовательские комбинации rules и полное множество перекрывающихся длительных эффектов не покрыты этим bounded oracle.

## Финальный Java artifact

Две свежие JVM: stdout и stderr побайтово совпадают. Исключений среди исполняемых команд и среди probe candidates нет.

- Сценариев: **61**; наблюдений: **892**.
- SHA-256 `tests/fixtures/final_five_java_commands.ndjson`: `54f123431a14306b64af0917cc192fbdb85287d3fbfafd00838759ff4daa1bb6`.
- Успешные mature borrowed способности: `AMBUSH`, `BOUNTY`, `BOX`, `CHAIN_LIGHTNING`, `CLOUD`, `DISPLACE`, `EVOLVE`, `HOOK`, `ILLUSION`, `INVISIBILITY`, `LASER`, `MUD`, `PLANT_MINE`, `SPEAR`, `SUMMON_YAGA`, `TELEPORT`, `YARN`, `leshy.vine`, `phoenix.rebirth`, `shiva.lotus`, `shiva.rebirth`, `strix.timeSkip`, `sunwukong.clone`, `sunwukong.shapeshift`, `supernova.pull`, `supernova.shuffle`.

Derived Supernova получен настоящим Phoenix hatching; native shuffle заряжен реальным capture. Bounded выбор проверяет отсутствие terminal outcome также после настоящего конца хода, а белые при необходимости снимают check обычным ходом перед COPY_SPELL. Это выбор воспроизводимого сценария, а не изменение правил или результата команды.

## Результаты Python проверок

Окончательный artifact проверен полным общим прогоном: **469 passed за 245.32 s**, включая все **62** проверки этого differential batch (61 replay-сценарий и coverage guard). SHA-256 выше относится к этому artifact. Ruff проходит. Новых механических расхождений в проверенных сценариях не осталось.

Oracle выявил и помог устранить реальные расхождения в destination event coordinates, исходных телах Strix/Shiva, composite ordering/auto-end, fake illusion threats, knight passage через vines, Ares request generation, boxed victim capture и приоритете borrowed rejection. Ожидания по Python не переписывались; исправления ядра выполнены владельцами соответствующих модулей.

Поля `ClownView.displayed` и фильтрация `ClownView.concealed` отдельным Java projection здесь не записываются: сравниваются underlying Clown state и реальные команды. Проверки отображения маскировки и получателя PlayerView требуют отдельного source-contract/recipient теста.
