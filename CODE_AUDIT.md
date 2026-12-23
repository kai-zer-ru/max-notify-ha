# Аудит качества кода MaxNotify

Дата: 13 декабря 2026. Дерево после правок безопасности к **2.4.0**.  
Это не повтор PDF Z.ai и не список дыр: **безопасность сюда не входит**. Здесь только «что в коде криво / дублируется / не покрыто», с опорой на текущие файлы.

**Статус захода 13.12 (без смены имён служб, полей YAML и шагов мастера):** Q-01 (службы/схемы), Q-03 (делегаты), Q-05 (`pass` → debug), Q-07, Q-08 (sensor + шаги мастера), Q-09–Q-12 сделаны. Q-02: гигант `notify_outbound.py` ещё не резали на модули (HTTP тот же). **Q-04 ruff и Q-13 алиасы a161 не трогали.**

Интеграция: **65** `.py` в `custom_components/max_notify/` (~19 000 строк). Тесты: **41** `.py`.  
Покрытие pytest-cov и число замечаний ruff **не мерил** (ruff в репозитории нет).

---

## Сводка

| ID | Суть | Статус | Риск сломать YAML |
| --- | --- | --- | --- |
| **Q-02** | Гиганты, в первую очередь `notify_outbound.py` | частично: медиа в `services.py`; файл outbound ещё целый | низкий, если не менять контракт сервисов |
| **Q-01** | Три почти одинаковых send_photo/document/video | сделано (службы + схемы + notify) | низкий |
| **Q-03** | `__getattr__` + пачка явных `async_step_*` | сделано: явные шаги оставлены (hassfest), тела через один делегат | средний (мастер HA) |
| **Q-07** | Имена a161 торчат в общем `config_flow` | сделано | средний |
| **Q-05** | `except Exception` / голый `pass` | сделано (debug, поведение то же) | низкий |
| **Q-09** | Мёртвые схемы и обёртка send | сделано | низкий |
| **Q-10** | Аннотация `list[Entity]`, кладутся кортежи | сделано | нет |
| **Q-11** | Неиспользуемые импорты | сделано в затронутых файлах | нет |
| **Q-12** | Магические `15` и `5` | сделано | нет |
| **Q-13** | Куча алиасов полей a161 | не трогали (риск входящих) | низкий |
| **Q-08** | Дыры в тестах мастера и sensor | частично: sensor + роутинг шагов | нет |
| **Q-04** | ruff нет ни в CI, ни в репо | не трогали | нет, если только lint |

**Q-06** (бакеты a161 в `hass.data` при выгрузке) в этом списке нет: уже сделано в заходе по безопасности.

---

## Q-01. Дубли медиа и схем

Три службы делают одно и то же с мелкими отличиями:

- `services.py`: `_send_photo` (~109 строк), `_send_document` (~130), `_send_video` (~108) — извлечение файлов, проверка `/config`, материализация URL, цикл по сущностям, `cleanup`.
- `schemas.py`: `SERVICE_SEND_PHOTO_SCHEMA` и `SERVICE_SEND_VIDEO_SCHEMA` почти копия; документ отличается обязательным одним `file`.
- `notify.py` / `base.py` / оба `integration_provider.py`: три одинаковых `async_upload_*_and_send` только прокидывают kwargs.
- `services.yaml` и переводы: три блока `disable_ssl` / `ssl_check_hostname` / `url_auth_*`.

Что не так: правка флага SSL или пути файла делается в трёх местах. Легко разъехаться (уже было с `ssl_check_hostname`).

Что делать: одна функция «отправить медиа» с `media_kind`; общая часть схемы; провайдеры — один метод или тонкие обёртки. Поведение для пользователя не менять.

---

## Q-02. Функции-гиганты

По AST сейчас **61** функция ≥ 60 строк (в PDF было «около 25»).

Крупнейшие:

| Строк | Функция | Где |
| ---: | --- | --- |
| 371 | `_upload_media_and_send` | `providers/notify_outbound.py:2111` |
| 228 | `upload_video_and_send` | `providers/notify_outbound.py:2669` |
| 203 | `async_run_websocket_loop` | `providers/notify_a161/websocket.py:225` |
| 173 | `_async_read_media_body_for_upload` | `providers/notify_outbound.py:965` |
| 160 | `async_run_polling_loop` | `providers/updates_service.py:557` |
| 160 | `async_step_init_notify` | `providers/notify_a161/options_flow.py:56` |
| 151 | `async_step_init` | `providers/official/options_flow.py:81` |
| 147 | `entity_send_plain_message` | `providers/notify_outbound.py:3030` |
| 144 | `async_delete_message_handler` | `services.py:661` |
| 138 | `_download_http_media` | `providers/notify_outbound.py:495` |

`notify_outbound.py` — **3176** строк, общий слой отправки для official и a161. Это главный долг, не websocket.

Резать по швам, которые уже есть в голове файла: SSL скачивания, digest, POST /messages, upload URL, video wait. Не смешивать с Q-03.

---

## Q-03. Двойной диспатч мастера

`MaxNotifyConfigFlow.__getattr__` (`config_flow.py:96-112`) и `MaxNotifyOptionsFlow.__getattr__` (`:549-565`): неизвестный `async_step_*` уходит в провайдера.

Параллельно в том же файле десятки явных делегатов одного вида (`async_step_webhook_secret`, `async_step_notify_user`, кнопки, команды… с `:164`). HA требует, чтобы шаги существовали как атрибуты — отсюда и `__getattr__`, и явный список «на всякий случай».

Что не так: два механизма, легко забыть шаг в одном из них; файл `config_flow.py` ~942 строки, хотя логика мастера должна жить в пакете провайдера.

Что делать: оставить один способ (явный реестр step_id → handler **или** только `__getattr__`), вынести делегаты. Ломать мастер нельзя: hassfest и UI завязаны на имена шагов.

---

## Q-04. Ruff в CI

- `.github/workflows/ci.yml` — hassfest, HACS, плюс `python-checks.yml` (ключи переводов + матрица pytest).
- **ruff / mypy / ruff.toml нет.** Счёт «142» из PDF не проверялся.

Это отдельное решение: завести ruff с узким набором правил и только потом включать в CI. Не мешать с нарезкой гигантов: иначе один PR нечитаемый.

---

## Q-05. Слепые `except`

Голый `except Exception:` без лога (или с `pass`):

| Файл | Строка | Что происходит |
| --- | --- | --- |
| `providers/official/options_flow.py` | 92–93 | не загрузились переводы — молча |
| `providers/official/options_flow.py` | 273–274 | то же на шаге секрета |
| `providers/official/config_setup.py` | 79–80 | то же в мастере |
| `providers/notify_a161/options_flow.py` | 82–83 | то же |
| `providers/notify_a161/lifecycle.py` | 156–157 | не создалось persistent_notification |
| `webhook.py` | 54–55 | любая ошибка внешнего URL → «вебхук недоступен» |
| `notify_outbound.py` | 3023–3024 | ошибка материализации URL → только cleanup |
| `translations.py` | 91, 110, 126, 136 | нет перевода → пустой dict (осознанно) |
| `flow_logging.py` | 21, 26 | с `exc_info` в debug — терпимо |
| `official/api.py` | 40, 111 | есть `_LOGGER.exception` — не слепо |

Что делать: где `pass` — хотя бы debug/warning. У `webhook.py:54` слишком широко: сейчас любая случайная ошибка выглядит как «нет HTTPS».

---

## Q-07. a161 в общем слое

Правило проекта: общий код не знает конкретный провайдер.

Нарушения:

- `config_flow.py:786-789` и `:840-841` — `options_use_compact_receive_mode_init_branch()` плюс `getattr(self, "_a161_remote_caps")`. Имя атрибута и смысл «компактный init» — про a161.
- `config_subentry_flow.py:77-84` — прямой импорт `providers.notify_a161.remote_capabilities` при добавлении чата.

Хук `options_use_compact_receive_mode_init_branch` на провайдере — нормальный контракт. Жёсткая строка `_a161_remote_caps` и импорт пакета a161 из общего subentry — нет.

---

## Q-08. Тесты мастера и sensor

Есть: схемы, сервисы (куски), вебхук (секрет, persist), SSL hostname, материализация URL, capabilities, изоляция провайдеров, `tests/test_config_flow_provider_routing.py` (роутинг одного шага, не весь мастер).

Нет:

- прогона шагов config/options до `create_entry` / сохранения опций;
- тестов `sensor.py` (сенсоры last in/out на чат);
- полного мастера official и a161.

Покрытие % не считал. Имеет смысл писать тесты **вместе** с нарезкой Q-01/Q-02/Q-03, а не отдельным «нагнать 80%».

---

## Q-09. Мёртвый код

Проверено по ссылкам:

1. `MaxNotifyConfigFlow._schema_token` (`config_flow.py:395`) — **ни одного вызова**. Official ходит в `_schema_token_async`, a161 — в свой `_schema_token` в `config_setup.py`.
2. `MaxNotifyOptionsFlow._schema` (`config_flow.py:906`) — **ни одного вызова**. Формы init — `_schema_init_async`.
3. `notify.send_message_with_buttons` (`notify.py:138-157`) — **никто не импортирует**. Тест с похожим именем вызывает `send_message`. Живые методы — `async_send_message_with_buttons` у провайдеров и функция в `notify_outbound.py`.
4. Двойной `@staticmethod` (`notify_a161/integration_provider.py:61-62`) у `_sanitize_inactivity_days` — мёртвый дубль декоратора, второй не нужен.

Удаление безопасное, если не держаться за «синхронный fallback на старый HA» без вызовов.

---

## Q-10. Ложная аннотация в `notify.py`

```344:361:custom_components/max_notify/notify.py
    entities: list[MaxNotifyEntity] = []
    ...
        entities.append((entity, subentry_id))
    ...
    for entity, subentry_id in entities:
```

Тип говорит «список сущностей», кладутся кортежи `(entity, subentry_id)`. На рантайм не падает. Починить: `list[tuple[MaxNotifyEntity, str]]`.

---

## Q-11. Неиспользуемые импорты

В `services.py:6-7` импортированы `asyncio` и `logging` — в файле не используются (`get_logger` уже есть). `time` и `re` используются.

Полный проход ruff по пакету не делался (Q-04). Имеет смысл вычистить заодно с правкой файла, не отдельным «удалить импорты по всей интеграции».

---

## Q-12. Магические числа

- `wait + 15.0` — таймаут HTTP long poll a161 (`notify_a161/integration_provider.py:410`): к ожиданию long poll с сервера плюс 15 секунд на сеть.
- `max(5, heartbeat)` — минимальный heartbeat WebSocket (`websocket.py:294`).

Оба осмысленные. Вынести в именованные константы рядом с остальными лимитами a161, без смены значения.

---

## Q-13. Алиасы разбора a161

`normalize_reply_update` (`providers/notify_a161/updates.py:11`, ~100 строк): `user_id` / `userId` / `from_user_id`, то же для chat/message. Кадр WS (`websocket_frames.py`) сначала ищет `update`, потом отдаёт в ту же нормализацию.

Это плата за нестабильный JSON сервиса, не дубль official API. Ужимать список ключей можно, но это контракт с a161: сломать разбор входящих проще, чем кажется. Только пакет `notify_a161`, тесты `test_updates_normalize.py` / `test_websocket_frames.py` уже есть.

---

## Что ещё не сделано

1. **Остаток Q-02** — нарезать `notify_outbound.py` (~3200 строк) на модули по швам (скачивание, POST /messages, upload, video wait), **без смены HTTP**. Не делали: слишком большой вынос с риском разъехаться импортам и телу `/messages`; медиа в `services.py` уже свели, сам outbound оставили целым.
2. **Остаток Q-08** — полный прогон мастера official и a161 до `create_entry` / сохранения опций. Не делали: добавили только сенсоры last in/out и роутинг отдельных шагов; полный UI-мастер без HassTest — отдельный объём.
3. **Q-04** — завести ruff (узкий набор правил) и потом CI. Не делали: отдельное решение, не смешивать с нарезкой кода; в репозитории ruff сейчас нет.
4. **Q-13** — ужимать алиасы полей a161 (`user_id` / `userId` / …). Не делали: это контракт с нестабильным JSON сервиса, проще сломать входящие, чем кажется.

Пользовательские автоматизации и YAML от этих пунктов не зависят, если не трогать имена полей служб и шагов мастера.
