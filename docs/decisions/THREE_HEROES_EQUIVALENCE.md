# Исполняемая проверка Lumeshard, BountyCrow и Ares

## Источник ожидаемого поведения

Замороженный Java baseline `.migration/java-baseline`, commit `86d2dba`. Источники baseline не редактируются. `tools/migration/java/java_three_heroes_fixture_runner.java` вызывает настоящие `Game.fromMobaPosition`, `Game.fromSnapshot`, `useAbility`, `moveFigure`, `endTurn`, `getAbilityAvailability`, `getAbilityTargets`. Ожидания записывает Java, Python только воспроизводит действия. Компиляция адаптера выполняется JDK 21 в `.migration/three_heroes-fixture-runner`; существующие engine classes baseline используются как classpath.

Команда воспроизведения oracle:

```powershell
.venv/Scripts/python tools/migration/java/java_three_heroes_fixture_runner.py --java-home C:/Users/Aleksandr/.jdks/ms-21.0.13.0.2
.venv/Scripts/python -m pytest tests/differential/test_three_heroes_java.py -q
```

## Сравниваемые наблюдения

После каждого действия и отказа сравниваются версия, активная сторона, номер хода, оба бюджета действий, часы с управляемым временем, права рокировки, en passant, outcome; все фигуры с исходными Java ID, типом, позицией, status, hero ID, cooldown, ultimate charge, stored ID, blind, stun и startingColor; оба кошелька, порядок bounty marks и полного финансового журнала; полная последовательность GameEvent с canonical kind и явными effect ID/attributes. После каждого наблюдения сравниваются доступность и отсортированные клетки целей всех действующих героев. Запросы целей и чтение snapshot проверяются на отсутствие мутаций и продвижения часов.

Явные различия представлений: Java Position преобразуется в `[row,column]`; Java DARK/LIGHT соответствует Python 0/1; текущий outcome reason Python null соответствует Java IN_PROGRESS; поля событий имеют разные имена. Не нормализуются ID, порядок, причины отказа, параметры правил и категории событий. `MECHANIC_EFFECT` остаётся категорией, например `legacy.ares_revenge` — отдельный ID эффекта. Устаревший `legacyKind()` в новом oracle не используется. Python экспортирует явное `canonical_kind`; внутреннее `kind` сохраняет старое имя для совместимости существующих consumers. Новый replay сравнивает `canonical_kind` с Java `kind`, без подмены ожидаемого значения.

## Покрытие

42 сценария включают LASER без обязательного движения, ослепление/невозможность захвата/возврат атак после окончания хода, king safety и отказы; TELEPORT с бюджетом ultimate, проверкой пустоты, исходного цвета после SPEAR и шаха; глобальную BOUNTY, overwrite/expiry, выплаты за захваты обеих сторон, passive и STEAL из нулевого/частичного/большого кошелька с порядком отказов; восемь направлений SPEAR с полной дальностью, пустые направления, friendly block, collision и срок stun; REVENGE, захват Ares другим Ares, взаимодействие с нагруженным Ebisu и атомарный отказ захвата королём; en passant и сохранение прав рокировки. Отдельно проверяются снятие blind/stun при захвате и захват превращающегося Crow с ответным REVENGE: финансовая оценка использует тело после promotion. Проверяются нестандартные параметры трёх героев. Общий демонстрационный сценарий проходит реальный Java engine и заканчивается кошельками 6/15 half-gold.

Общий demo требует белому королю a2→a3: a2→b2 незаконен, поскольку Ares g7 атакует b2. Это установлено исполняемым oracle.

Границы: сравнение не утверждает перенос остальных героев, terrain, предметов или графических анимаций. Большой Java suite с известными исходными сбоями здесь не запускается. Ранее существующий oracle Ebisu сохраняется и должен проходить отдельно.

## Результат проверки

Новый replay: 42 сценария, 192 наблюдения. Вместе с существующим Ebisu differential — 68 проверок пройдено. Весь каталог differential — 73 проверки пройдены. Повторная генерация отдельными JVM дала одинаковые байты fixture: SHA-256 `48798E1EB1E4D436EBB22FC1360E01B63B34D51CB2A680D9B8154F769BE1E830`. Ruff для нового Python runner и replay проходит.

Oracle обнаружил исправленные при переносе расхождения: доступность STEAL при пустом кошельке; восемь endpoint targets SPEAR вместо всех клеток лучей; target ID события SPEAR должен быть null; событие STEAL хранит actor square в `to`; SELF для SPEAR отклоняется как INVALID_ABILITY_TARGET до геометрии; удалённые фигуры сбрасывают blind/stun. Ожидаемые Java значения при исправлении Python не менялись.

## Nullable target после поддержки STEAL

Четыре дополнительных сценария вызывают настоящие `Game.useAbility(player, AbilityRequest)` для Ebisu HOOK, Lumeshard LASER, BountyCrow BOUNTY и Ares SPEAR. Готовая способность с null target возвращает OUT_OF_BOUNDS. При дополнительной destination Java возвращает INVALID_ABILITY_TARGET раньше проверки target. Для обеих форм actor с cooldown=1 получает ABILITY_COOLDOWN раньше target validation. Заряженный Lumeshard TELEPORT с null target также возвращает OUT_OF_BOUNDS. Все отказы сохраняют полное состояние; replay сравнивает его с Java после каждой попытки.
