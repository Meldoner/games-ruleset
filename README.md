# games-ruleset

Правила для Mihomo по именам игровых процессов и путям к играм. Общий
`games.yaml` объединяет Windows, Linux и macOS без повторов. Если подключён
этот файл, менять адрес не нужно.

| Набор | YAML | Текст |
|---|---|---|
| Все платформы | [games.yaml](ruleset/games.yaml) | [games.txt](ruleset/games.txt) |
| Windows | [games-windows.yaml](ruleset/games-windows.yaml) | [games-windows.txt](ruleset/games-windows.txt) |
| Linux | [games-linux.yaml](ruleset/games-linux.yaml) | [games-linux.txt](ruleset/games-linux.txt) |
| macOS | [games-macos.yaml](ruleset/games-macos.yaml) | [games-macos.txt](ruleset/games-macos.txt) |

Для нативных игр достаточно файла своей ОС. Для Windows-игр через Proton
или Wine лучше выбрать общий набор, в который входят и имена `.exe`.
Результат зависит от того, какой процесс и путь видит Mihomo.

## Подключение в Mihomo

```yaml
find-process-mode: always

rule-providers:
  games:
    type: http
    behavior: classical
    format: yaml
    url: https://raw.githubusercontent.com/Meldoner/games-ruleset/main/ruleset/games.yaml
    # Альтернативный адрес через CDN
    # url: https://cdn.jsdelivr.net/gh/Meldoner/games-ruleset@main/ruleset/games.yaml
    path: ./ruleset/games.yaml
    interval: 86400

rules:
  - RULE-SET,games,PROXY
```

Замените `PROXY` на имя своей группы и поместите правило выше `MATCH`.
Для одной ОС поменяйте имя файла в `url` и `path`, например на
`games-linux.yaml`. Для файлов `.txt` укажите `format: text`.

## Что входит в сборку

| Источник | Платформы | Данные |
|---|---|---|
| [Discord](https://discord.com/api/v9/applications/detectable) | Все три | Поле `executables`, без записей с `is_launcher` |
| [Steam через Ludusavi](https://github.com/mtkennerly/ludusavi-manifest/blob/data/data/steam-game-cache.yaml) | Linux, macOS | Конфигурации запуска с явной ОС. Скрипты запуска, редакторы и серверы пропускаются |
| [NVIDIA](https://ops-gx.nvidia.com/v3/applications/ontology/ontology.json) | Windows | Ссылка и SHA-256 для `fingerprint.db` из манифеста. Программы с `IsCreativeApplication` исключены |
| Xbox Game Bar | Windows | KnownGameList с `dlassets-ssl.xboxlive.com`. Поиск версии начинается с `sources/xbox_rev.txt`, XPRESS распаковывается на Python |

Обычные имена используют `PROCESS-NAME`. [Mihomo сравнивает их без учёта регистра](https://github.com/MetaCubeX/mihomo/blob/Meta/rules/common/process.go).
Для macOS пакет `.app` сопоставляется по пути `Пакет.app/Contents/MacOS/процесс`,
поэтому имя исполняемого файла может отличаться от имени пакета. Несколько
пакетов объединяются в одно правило.

В опубликованной сборке правила по пути охватывают **все процессы** в
`steamapps/common`, а в Windows также в папках `Epic Games` и `Riot Games`.
Для Windows есть правила для античитов и сборок Unreal Engine.
Чтобы ограничиться именами и пакетами приложений, уберите `--path-rules`
при сборке. Исключения по имени не отменяют совпадение по пути.

## Сборка

Запускайте команды из корня репозитория с Python 3.10 или новее.
Основная команда — `python -m games_ruleset`. По умолчанию она создаёт
`all_games.yaml`. Список параметров доступен через `python -m games_ruleset --help`.

Для обновления кэша Steam и запуска тестов установите PyYAML командой
`python -m pip install -r requirements.txt`. Для сборки из сохранённых
снимков достаточно стандартной библиотеки.

### Из снимков без сети

```sh
python -m games_ruleset --offline --sources-dir sources --no-registry --steam --split-by-os --collapse-ue --anticheat --path-rules --no-timestamp -o ruleset/games.yaml --text-output ruleset/games.txt
```

### Обновление из сети

```sh
python -m games_ruleset --remote --no-registry --steam --os all --split-by-os --collapse-ue --anticheat --path-rules --no-timestamp --sources-dir sources -o ruleset/games.yaml --text-output ruleset/games.txt
```

[GitHub Actions](.github/workflows/build.yml) запускает эту сборку ежедневно
в 03:17 UTC, при изменениях генератора в `main` и вручную через
**Actions → Build games ruleset → Run workflow**. После тестов бот коммитит
изменившиеся файлы. Для этого нужны права `contents: write`.

Снимки `sources/*.tsv` содержат имя процесса или пакета и названия игр
через `|`, разделённые табуляцией. При сбое используется снимок того же
источника и той же ОС. Снимки Windows сохранили прежние имена. Файлы
Linux и macOS имеют суффиксы `-linux` и `-macos`. Последняя ссылка NVIDIA
хранится в `sources/nvidia_url.txt`. Условия использования данных Ludusavi
приведены в [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

### Выбор платформ и источников

- `--os` принимает `windows`, `linux`, `macos`, список через запятую или `all`
  (по умолчанию). Поддерживаются также `win32`, `darwin` и `mac`.
- `--split-by-os` записывает отдельные файлы рядом с общим. Без этого флага
  собирается один набор выбранных платформ.
- Без `--remote` генератор ищет базы NVIDIA и Xbox на этом ПК. Для Linux
  и macOS он пропускает Windows-источники. `--no-registry` исключает локальный
  GameConfigStore. Для нативных записей Steam добавьте `--steam`.
- `--extra` добавляет список имён, `--rules-in` импортирует правила YAML или TXT,
  `--deny` исключает имена. Эти файлы применяются ко всем выбранным ОС.
- `--comments` добавляет к YAML сведения об источниках и играх.
  `--only-if-changed` игнорирует изменение одной только даты генерации.

Например, для локальной сборки только macOS выполните

```sh
python -m games_ruleset --offline --sources-dir sources --os macos --steam --path-rules -o macos.yaml
```

## Разработка и проверка

Основная сборка начинается в [games_ruleset/__main__.py](games_ruleset/__main__.py).
Вспомогательные команды находятся в [scripts/](scripts/). У каждой есть `--help`.

| Команда | Назначение |
|---|---|
| `python -m scripts.discord --os all` | Собрать правила из Discord для всех трёх ОС |
| `python -m scripts.local --list-sources` | Найти локальные базы NVIDIA и Xbox на Windows |
| `python -m scripts.steam --appid 570` | Получить параметры запуска из Steam PICS с помощью `steam-next[client]` |
| `python -m scripts.diagnostics` | Проверить доступность и разбор баз NVIDIA и Xbox |
| `python -m scripts.diagnostics --selftest` | Сверить распаковку Xbox с системной библиотекой Windows |

Для запуска тестов выполните

```sh
python -m unittest discover -s tests -v
```

Тесты проверяют обработку источников и фильтров, совпадение YAML и TXT,
объединение платформ и побайтовую воспроизводимость файлов из снимков.
