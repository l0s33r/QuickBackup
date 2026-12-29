[English](README.md) · **Русский**

# QuickBackup

![QuickBackup](assets/quickbackup.svg)

CLI для локального резервного копирования файлов и каталогов: неизменяемые снимки, дедупликация по SHA-256, проверка целостности и восстановление в новый каталог. Python 3.10+, без зависимостей во время работы.

## Быстрый старт

Загрузите wheel и SHA256SUMS из [релиза 3.0.1](https://github.com/l0s33r/QuickBackup/releases/tag/v3.0.1), проверьте SHA-256 и установите:

```sh
python -m pip install https://github.com/l0s33r/QuickBackup/releases/download/v3.0.1/quickbackup-3.0.1-py3-none-any.whl
quickbackup --version
quickbackup --repo ./vault init
quickbackup --repo ./vault backup notes ./notes --exclude '*.tmp'
quickbackup --repo ./vault list
quickbackup --repo ./vault verify notes latest
quickbackup --repo ./vault restore notes latest ./recovered
```

Восстановление выполняется в **несуществующий** каталог. Для настоящей резервной копии храните vault на другом физическом носителе. Windows, macOS и Linux поддерживаются; пакеты Python, а не нативные подписанные приложения.

## Как устроено хранение

SHA-256 файла определяет объект независимо от его имени. Повторное содержимое используется из проверенного объекта. Снимок создаётся только после сохранения всех объектов, а манифест включает набор, UTC-время, переносимые пути и размеры. Не используется база данных.

```text
vault/.quickbackup/
  format.json
  objects/<sha256>
  snapshots/<sha256>.json
```

## Команды

| Команда | Назначение |
|---|---|
| init | Создать хранилище |
| backup SET SOURCES... | Создать снимок (доступен --dry-run) |
| list [SET] | Список снимков |
| inspect SET REF | Пути/типы/размеры/объекты |
| verify SET REF | Проверить манифест и объекты |
| restore SET REF DEST | Восстановить в новый каталог |
| prune SET --keep N | Предпросмотр очистки старых снимков |
| gc | Предпросмотр удаления недостижимых объектов |

`REF` — полный ID, однозначный префикс от 8 символов или `latest`. Реальное удаление при `prune` и `gc` только с явным `--apply` после просмотра. Объекты, используемые другими снимками, сохраняются. Поддерживается `--json`.

## Безопасность и тестирование

Атомарная публикация, блокировка репозитория, проверка хешей и отказ при опасных путях, коллизиях имён и символьных ссылках. После аварийного завершения следуйте [инструкции восстановления](docs/FORMAT.md#recovering-after-interruption). Не является зашифрованным архивом; нужна отдельная защита носителя. Гарантии питания/сетевая ФС зависят от окружения. Формат 2.x не заменяется автоматически; сохраните старые копии и сначала проверьте миграцию.

```sh
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

[Формат](docs/FORMAT.md) · [CI](https://github.com/l0s33r/QuickBackup/actions/workflows/ci.yml) · [GPL-3.0](LICENSE).
