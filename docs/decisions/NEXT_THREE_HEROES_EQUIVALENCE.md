# Эквивалентность Zeus, Chronomlin и Kikimora

Проверено 1 декабря 2026 года. Эталон — замороженная копия Java baseline `86d2dba` в `.migration/java-baseline`, исполняемые engine classes, JDK `C:/Users/Aleksandr/.jdks/ms-21.0.13.0.2`. Исходники эталона не изменялись. Java adapter компилируется отдельно в `.migration/next_three_heroes-fixture-runner`.

## Воспроизведение

```powershell
python tools/migration/java/java_next_three_heroes_fixture_runner.py --java-home C:/Users/Aleksandr/.jdks/ms-21.0.13.0.2
.venv/Scripts/python.exe -m pytest tests/differential/test_next_three_heroes_java.py -q --tb=short
.venv/Scripts/python.exe -m ruff check tests/differential/test_next_three_heroes_java.py tools/migration/java/java_next_three_heroes_fixture_runner.py
```

Фактически выполнено: runner успешно сравнил stdout двух отдельных свежих JVM; differential **37 passed in 0.31s**; Ruff **All checks passed**. Входы и результаты настоящих Java-команд записаны в UTF-8 NDJSON. Fixture содержит **37 сценариев, 202 наблюдения состояния, 496 пар availability/targets queries**. SHA-256 `next_three_heroes_java_commands.ndjson`: `3a2d53aa08744886fd7cd1af11b33d4379e1657c8cf27811a0eb74240b312352`.

## Покрытие

- Zeus: неправильная сторона, null, союзник, король, дистанция, cooldown, ultimate threshold, NO_CHARGED_TARGETS; ближайшие цепные цели, ties по ID, seeded Thunderstorm, третье попадание/сброс всего пула/обрыв цепи на первом настоящем взятии, истечение зарядов, Ares revenge, potted target, безопасность короля. Каждый сценарий получает seed `1234567`; сравниваются signed SplitMix64 state, charges и весь pulse log.
- Chronomlin: восемь направлений Grapple, собственный король как якорь, self/null/соседняя/невыравненная/перекрытая цель, безопасность короля, cooldown и charge. Отдельная последовательность проводит одну личность через Pawn → Bishop → Knight → Rook и MAX_EVOLUTION. Проверены сохранение слепоты, cooldown, ID и расход charge при эволюции, prototype/custom/free rules.
- Kikimora: null/self/союзник/король/дальность; Yarn на одну/две цели, решётчатый луч с шагом (1,2), союзная вторая цель, король прерывает продолжение, разные сроки владельцев, истечение stun; чёрный caster; Clay Pot союзника/врага, POTTED в движении, способностях, захвате и Swallow; potted target Zeus; горшок на Pudge с уже проглоченным союзником, prototype/custom rules.

Каждое наблюдение сравнивает code/accepted, version, active/turn и бюджеты действий, права рокировки/en passant, все имеющиеся фигуры (ID, body, side, position, status, hero, cooldown, charge, stored ID, blind, starting color, stun, potted), экономику и историю выплат, часы, outcome, упорядоченные события с effect attributes, lightning и PRNG. После всех запросов проверяется неизменность snapshot; дополнительное чтение с другим временем не двигает часы.

## Существенные факты baseline

- Обычное взятие горшка возвращает **POTTED**, а не выполняет capture; Swallow горшка тоже **POTTED**. Недоступный публичным путём вызов `PieceState.hidden()` не используется как обоснование другого результата.
- Один Zeus на матч проверяется Java при создании позиции. Сценарий с двумя Zeus не выдан за допустимый golden input.
- Порядок отказов сохраняется: после успешной способности общий ABILITY_ALREADY_USED может предшествовать специфическому статусу; отдельный следующий ход доказывает POTTED исполнителя и цели.
- Charges с deadline 5 ещё наблюдаются перед соответствующей end-turn фазой; тест проводит реальную смену ходов до очистки и получает NO_CHARGED_TARGETS.

Это проверка конкретных 37 сценариев; она не утверждает исчерпывающий перебор всех сочетаний героев, сохранений, инвентаря и механик остальных героев. WSS и клиентская графика проверяются отдельными задачами. Новые `__init__.py` не создавались.
