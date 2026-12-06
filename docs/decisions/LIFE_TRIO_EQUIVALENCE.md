# Эквивалентность Izba, Leshy и Phoenix

Эталон: замороженная копия Java baseline `86d2dba` в `.migration/java-baseline`, исполняемые engine classes, JDK `C:/Users/Aleksandr/.jdks/ms-21.0.13.0.2`. Копия получена ранее из согласованного снимка; собственного Git HEAD у каталога нет. Исходники эталона не изменялись. Adapter компилируется отдельно в `.migration/life_trio-fixture-runner`. Ожидаемые результаты получены выполнением Java, а не Python.

## Воспроизведение

```powershell
.venv/Scripts/python.exe -X utf8 tools/migration/java/java_life_trio_fixture_runner.py --java-home C:/Users/Aleksandr/.jdks/ms-21.0.13.0.2
.venv/Scripts/python.exe -X utf8 -m pytest tests/differential/test_life_trio_java.py -q --tb=short -p no:cacheprovider
.venv/Scripts/python.exe -X utf8 -m ruff check --no-cache tests/differential/test_life_trio_java.py tools/migration/java/java_life_trio_fixture_runner.py
.venv/Scripts/python.exe -X utf8 -m ruff format --check tests/differential/test_life_trio_java.py tools/migration/java/java_life_trio_fixture_runner.py
```

Java runner запускает две отдельные свежие JVM и требует побайтово одинаковый stdout. Fixture содержит **42 сценария, 313 наблюдений состояния, 814 пар availability/targets queries и 1503 запроса legal moves**. SHA-256 `life_trio_java_commands.ndjson`: `67335dea11436bf4a0cdb052071ccf8ec07b03a03eceb79416c807a47dcf5375`. Время начинается с нуля; SplitMix64 summons seed равен `1234567`, отдельные Supernova seed/random равны `7654321`. Случайные начальные значения Java заменены через публичный immutable snapshot до первого действия; логика baseline не заменялась.

## Покрытие

- Izba: недостаток charge, неправильная сторона, лишний destination, успешный ультимейт, обе стороны, новые ID, обычная гибель, Ares revenge после взятия, созревание Baba Yaga, prototype/custom lifetime. Заполненные две домашние линии проверяют replacement Izba/Ares/Pudge: замена не даёт денег и не запускает смерть заменённой фигуры. Проглоченная Izba при гибели Pudge участвует в настоящей цепи освобождения/контрвзятия.
- Leshy: длина и направление лозы, чёрная сторона и край доски, отсутствие клеток, атомарный KING_IMMUNE, ROOTED, разрешённая активная способность укоренённого Zeus, сроки и custom rules. FOREST использует порядок слева направо, сохраняет ID/тела/героев целей, игнорирует короля, временно превращает союзника и навсегда врага, переживает гибель источника. Tree actor Pudge/Bolotnik получает PROTECTED_OBSTACLE; входящие Laser/Yarn разрешены. Hook/Grapple пересекают лозу успешно согласно текущему Java. Faun cloud подавляет Leshy.
- Phoenix: обычная пешка, пешки Bounty Crow/Chronomlin, непешечные Ares/Izba/Faun, сохранение ID при пассивном возврате, бюджет хода, charge и деньги. Вход на вражескую мину убивает Phoenix до возврата. REBIRTH требует charge; яйцо неподвижно, не перемещается Hook, гибнет за три золота; LOST удаляет incubation. Настоящий hatch сохраняет ID, создаёт SUPERNOVA/ARCHBISHOP с нулевыми ресурсами, сохраняет shells/origins. Проверены prototype/custom eggTurns и timeout.
- Supernova: создаётся только реальным hatch Phoenix. PULL проверяет null, дальность, выбор и порядок размещений, cooldown и отсутствие расхода PRNG. Вход перемещённой союзной ладьи на вражескую мину проверяет ENTRY и награду. SHUFFLE сверяет реальную перестановку, signed SplitMix64 state, effect attributes, включает отдельный сценарий с королём. Запросы ходов после hatch проверяют обе составляющие Archbishop.

После каждого действия сравниваются accepted/code, version, сторона и номер хода, оба бюджета, castling/en-passant, все используемые поля фигур, экономика с полной историей выплат, часы, outcome, упорядоченные события со всеми effect attributes, lightning, terrain, faun, mines, summon creation records и PRNG, vines/trees, eggs/shells/origins, Supernova seed/random. Порядок событий и ID не нормализуются. Нормализация ограничена форматом координат, nullable ongoing reason и названиями полей.

В Java и Python все readiness/target/legal-move запросы проверяются на неизменность snapshot. Python snapshot дополнительно читается при другом значении времени без продвижения часов. Запросы Java используют активную сторону локального API. WSS/PlayerView с проверенным получателем остаются отдельной явной сетевой адаптацией.

## Проверки и выявленные расхождения

Два свежих Java процесса дали одинаковые результаты; в 313 наблюдениях нет baseline exceptions. Ruff и formatter новых Python-файлов проходят. Первый завершённый differential после промежуточного core-изменения: 34 passed, 9 failed. Он выявил два нарушения журнала Izba: from у birth/replacement должен равняться bornAt, а запись birth после гибели Izba от Ares должна следовать за revenge. Golden-файл не менялся по результатам Python.

После исправления core полный differential прошёл: **43 passed in 23.35s**. Fixtures не подгонялись под Python. Ruff: **All checks passed**; formatter: **2 files already formatted**. Проверено 1 декабря 2026 года.

## Границы

Это ограниченный набор сценариев, а не перебор всех сочетаний. Предметы и ещё не перенесённые герои не входят в доказанную область. Проверка не доказывает совместимость всех исторических save-файлов, PlayerView/WSS privacy или клиентскую графику. Общие проверки и интеграцию выполняет оркестратор.
