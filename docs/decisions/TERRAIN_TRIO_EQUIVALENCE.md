# Эквивалентность Faun, Bolotnik и Moleminer

Проверено 1 декабря 2026 года. Эталон — замороженная копия Java baseline `86d2dba` в `.migration/java-baseline`, исполняемые engine classes, JDK `C:/Users/Aleksandr/.jdks/ms-21.0.13.0.2`. Исходники эталона не изменялись. Adapter компилируется отдельно в `.migration/terrain_trio-fixture-runner`. Ожидаемые результаты получены выполнением Java, а не Python.

## Воспроизведение

```powershell
python tools/migration/java/java_terrain_trio_fixture_runner.py --java-home C:/Users/Aleksandr/.jdks/ms-21.0.13.0.2
.venv/Scripts/python.exe -m pytest tests/differential/test_terrain_trio_java.py -q --tb=short -p no:cacheprovider
.venv/Scripts/python.exe -m ruff check --no-cache tests/differential/test_terrain_trio_java.py tools/migration/java/java_terrain_trio_fixture_runner.py
.venv/Scripts/python.exe -m ruff format --check tests/differential/test_terrain_trio_java.py tools/migration/java/java_terrain_trio_fixture_runner.py
```

Фактически выполнено: Java runner дважды запустил отдельные свежие JVM и сравнил stdout; differential **55 passed in 1.71s**; Ruff **All checks passed**; formatter **2 files already formatted**. Fixture содержит **54 сценария, 303 наблюдения состояния, 855 пар availability/targets queries**. SHA-256 `terrain_trio_java_commands.ndjson`: `a5a64cdb44279a5e6a0b0b4490aecca9cce281a09df924798105910938023b10`.

## Покрытие

- Faun: направление и дальность облака, null, неправильная сторона, общий бюджет, cooldown и charge, SILENCED до специфической проверки способности; облако подавляет Laser, Hook, Grapple, Yarn и Chain Lightning. Невидимость сохраняется при обычном ходе, снимается взятием и активной способностью, истекает по сроку; перечисленные старые способности получают TARGET_INVISIBLE. Облако переживает гибель источника. Проверены prototype/custom rules и чёрная сторона.
- Bolotnik: self/friendly/hostile/null/king/range MUD, срок грязи, обычный вход, скрытая AMBUSH, выбор левого врага, Ares revenge, откат при короле. Проглоченный Bolotnik появляется из грязи и отсоединяется от Pudge. Проверены промежуточные клетки Hook/Grapple, движение Rook Zeus, Bishop Lumeshard, двойной ход Pawn Chronomlin и две клетки ноги Knight Faun.
- Moleminer: посадка, cooldown, повторная занятая клетка, обычный вход и KING_IMMUNE при ходе короля, мины после смерти владельца, Ares revenge. DETONATE: null, направление, дальность, союзная/вражеская/собственная клетка, углы доски, запрет короля, самоуничтожение, переход в hostile mud, захват Pudge и освобождение Ares. В текущем baseline взрыв имеет размер 1 и не расходует PRNG: все сценарии начинают с seed 1234567; это проверено явно. Исторический случайный взрыв 2×2 не выдан за современное поведение.
- Вложенная цепь с грязью и миной на e4: mine_trigger → mine_capture(Pudge) → counter_capture(освобождённый Ares берёт Miner) → bog_capture(Bolotnik берёт Ares) → ares_revenge(Ares берёт Bolotnik). Порядок событий сохраняется без сортировки.
- Терминальный timeout на позиции с тремя героями проверяет часы, outcome и последующие отказы команд/queries.

После каждого действия сравниваются accepted/code, version, сторона и номер хода, оба бюджета, права рокировки/en passant, все поля фигур, экономика с историей выплат, часы, outcome, упорядоченные события со всеми effect attributes, lightning, terrain, faun, mines и PRNG. Availability и targets проверяются после каждого наблюдения. В Java и Python запросы проверяются на неизменность состояния; Python snapshot дополнительно читается при другом значении времени без продвижения часов. Начальное время каждого сценария равно нулю.

## Обнаруженные и исправленные несовпадения

Первый запуск дал 24 успешных и 20 неуспешных тестов. Независимые fixtures выявили пропущенный target_id у MUD на союзную фигуру; неполные attributes у mine_trigger/blast_area; пропущенный actor target у blast_area; включение королей в DETONATE targets; код INVISIBLE вместо TARGET_INVISIBLE. Core-исполнитель исправил эти несовпадения; итоговый расширенный прогон полностью прошёл. Golden результаты не подгонялись под Python.

## Границы проверки

Это проверка конкретных 54 сценариев, а не исчерпывающий перебор всех сочетаний. Тест сравнивает локальные Java API с активной стороной; проверенные сетевые получатели, безопасные PlayerView, WSS и клиентская графика относятся к отдельным проверкам. Исторические сохранения со взрывами 2×2, кастлинг через мины и все комбинации ещё не перенесённых героев этим набором не доказываются. Общие тесты, mypy и интеграцию выполняет оркестратор.
