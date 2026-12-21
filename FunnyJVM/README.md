# Funny → JVM

Компилятор читает модуль Funny, строит типизированное дерево и трёхадресный код, оптимизирует его и записывает JVM-класс. Каждый метод можно вызвать из командной строки или из другой программы на Java. [Отчёт](REPORT.md) · [Условие проекта](../TVDSL/project/project_spec.md) · [Язык Funny](../TVDSL/funny.ru.md)

## Быстрый запуск

Нужны Python 3.10+, компилятор C99 (GCC или Clang) и JDK 11+ с `java`, `javac` и `javap`. Сторонних библиотек Python и JAR-файлов нет. Сохраните рядом каталоги `FunnyJVM` и `HW1_FunnyLexer_C`, `HW2_FunnyParser_C`, `HW3_FunnyTypes`, `HW4_FunnyIR`. Все пути ниже даны от корня репозитория или распакованного архива.

```powershell
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --dump
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --run main
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --run fact --args '[6]'
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --run minmax --args '[[7,-2,10,1]]'
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --run normalize --args '[[7,-2,10,1]]'
```

Первая команда создаёт `FunnyJVM/build/jvm/classes/demo.class` и печатает сигнатуры. Следующие четыре команды выводят соответственно `120`, `720`, `[-2, 10]` и `[-2, 10, 10, 1]`. Внешний JSON-список содержит аргументы функции. Для одного массива нужны две пары квадратных скобок.

При первой сборке скрипт компилирует парсер в `FunnyJVM/build/jvm` и два общих класса среды выполнения в каталог результата. При изменении исходников скрипт пересобирает их. Для выбора инструментов можно задать `CC` и `JAVA_HOME`. На Windows скрипт также ищет JDK в каталогах `Program Files/Java` на дисках C и D. Для работы Clang на Windows нужны системные заголовки и компоновщик.

## Интерфейс

| Параметр | Действие |
| --- | --- |
| `-d DIR`, `--output DIR` | Выбрать каталог для классов и диагностических файлов |
| `--class-name NAME` | Задать имя класса. По умолчанию используется имя файла без расширения с заменой специальных символов на `_` и префиксом `_` перед цифрой |
| `--run FUNCTION` | Выполнить метод на JVM с проверкой байт-кода `-Xverify:all` |
| `--args JSON` | Передать аргументы типа `int` или `int[]`. По умолчанию список пуст |
| `--dump` | Сохранить `*.tokens.txt`, `*.ast.json` и `*.ir.json` рядом с классом |
| `--no-opt` | Отключить распространение и свёртку констант, упрощения и DCE |
| `--runtime-asserts` | Включить исполняемые проверки `assert` и `assume` |

Успех даёт код выхода `0`. Ошибки компиляции и некорректные аргументы дают `1`. Исключение вызванного метода даёт `2`. При запуске результат печатается в stdout, сообщения об ошибках идут в stderr.

## Демонстрация проверок

```powershell
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --run divide --args '[7,2]'
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --run divide --args '[7,2]' --runtime-asserts
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --run divide --args '[7,0]' --runtime-asserts
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --run divide --args '[7,0]'
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --run normalize --args '[[1]]'
python FunnyJVM/funny.py TVDSL/project/examples/step06/bad_modify_param_array.funny
```

| Вызов | Что видно в терминале |
| --- | --- |
| `divide(7,2)` | Целочисленное деление даёт `3` |
| Тот же вызов с проверками | `AssertionError` на `assert r * y == x`, поскольку `3 * 2 = 6` |
| `divide(7,0)` с проверками | `AssertionError` на `assume y != 0` до деления |
| `divide(7,0)` без проверок | `ArithmeticException` из инструкции `idiv` |
| `normalize([1])` | `ArrayIndexOutOfBoundsException` при обновлении второго элемента |
| Запись в параметр-массив | `2:5 [AssignmentError]` с именем параметра |

## Проверка байт-кода и тесты

Если утилиты JDK доступны через `PATH`, класс можно исследовать и вызвать отдельно. Пример с явным именем класса использует `FunnyDemo`.

```powershell
python FunnyJVM/funny.py FunnyJVM/examples/demo.funny --class-name FunnyDemo
javap -classpath FunnyJVM/build/jvm/classes -public -s -c FunnyDemo
java -Xverify:all -cp FunnyJVM/build/jvm/classes FunnyRunner FunnyDemo minmax '[7,-2,10,1]'
```

Полный прогон запускается одной командой.

```powershell
python FunnyJVM/tests/run_tests.py
```

Тесты используют временный каталог для модулей, сравнивают результаты JVM с эталонами, проверяют дескрипторы, диагностику и исключения. Для проверки всех 14 этапов требуется каталог `TVDSL/project/examples` из материалов курса. При его отсутствии тесты явно указывают пропуск этой группы. В архив включены все 42 файла. Особый случай `good_while_nested.funny` разобран в [отчёте](REPORT.md).
