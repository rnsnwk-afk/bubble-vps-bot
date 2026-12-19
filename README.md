<p align="center">
  <picture>
    <source media="(max-width: 576px)" srcset="docs/readme/compact.svg">
    <img src="docs/readme/cover.svg" width="100%" alt="Bubble VPS — Облачные серверы в Telegram">
  </picture>
</p>

<p align="center">
  <a href="https://t.me/BubbleVpsRentBot"><img src="docs/readme/demo-blue.svg" alt="Демо" width="105"></a> &nbsp;
  <a href="#start"><img src="docs/readme/start.svg" alt="Запуск" width="112"></a>
</p>

<p align="center"><strong>Аренда VPS прямо в Telegram через Timeweb Cloud API: заказ, управление сервером, продление.</strong></p>

<p align="center">
  <a href="https://github.com/rnsnwk-afk/bubble-vps-bot/actions/workflows/tests.yml"><img src="https://github.com/rnsnwk-afk/bubble-vps-bot/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/aiogram-3.x-2CA5E0?logo=telegram&logoColor=white" alt="aiogram 3">
  <img src="https://img.shields.io/badge/Telegram_Stars-F5B700?logo=telegram&logoColor=white" alt="Telegram Stars">
  <img src="https://img.shields.io/badge/Telegram-Mini_App-26A5E4?logo=telegram&logoColor=white" alt="Mini App">
  <img src="https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white" alt="SQLite">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-View_and_Reference-lightgrey" alt="View and Reference License"></a>
</p>

<p align="center"><b>Попробовать:</b> <a href="https://t.me/BubbleVpsRentBot">@BubbleVpsRentBot</a>. Открой Mini App кнопкой меню и «арендуй» сервер. Облако в демо-режиме: настоящие серверы не создаются, деньги не списываются.</p>

## <a><img src="docs/readme/server.svg" width="35" alt="" align="absmiddle"></a>Скриншоты

<p align="center"><img src="docs/screens.png" width="100%" alt="Mini App"></p>

## <a><img src="docs/readme/server.svg" width="35" alt="" align="absmiddle"></a>Описание

Бот с Mini App для продажи VPS: клиент выбирает тариф, локацию, ОС и срок, платит через Stars, СБП или CryptoBot, и сервер создаётся у провайдера автоматически. Управлять сервером можно прямо в приложении. Провайдер — **Timeweb Cloud** (REST API v1). Для показа есть демо-режим без настоящих серверов.

![Баннер](bot/assets/welcome.png)

## <a><img src="docs/readme/star.svg" width="35" alt="" align="absmiddle"></a>Что умеет

| Экран | Что там |
|---|---|
| Серверы | Карточки серверов: статус (работает, выключен, создаётся, выключен за неуплату), IP, тариф, ОС, локация, срок |
| Арендовать | Тарифы (vCPU / RAM / NVMe), локация (Россия, Польша, Казахстан), ОС (список от провайдера), срок 1, 3, 6 или 12 мес со скидкой до 15%. Итог закреплён над меню |
| Сервер | IP и команда SSH в один тап, пароль root по кнопке (сам скрывается через 30 с), включение и выключение, перезагрузка, сброс пароля, переустановка ОС, продление, живой статус |
| Профиль | История оплат, FAQ, поддержка |

**Чат:**
- после оплаты бот пишет «создаю сервер», затем «сервер готов» с IP и командой SSH (без пароля);
- напоминает за 3 дня и за 1 день до конца аренды;
- сообщает, когда сервер выключен за неуплату и когда удалён;
- `/admin` показывает статистику, а при сбое создания сервера админ получает кнопку «Вернуть звёзды».

## <a><img src="docs/readme/clock.svg" width="35" alt="" align="absmiddle"></a>Жизненный цикл сервера

```
оплата ─► pending ─► creating (захват) ─► installing ─► active ─► срок вышел ─► suspended (выключен)
                          │                                                  │ продлил ─► active
                          └─ сбой провайдера: повтор до 3 раз, потом failed   └─ grace-период прошёл ─► deleted
```

## <a><img src="docs/readme/shield.svg" width="35" alt="" align="absmiddle"></a>Надёжность и безопасность

- **Сервер не создастся дважды.** Перед вызовом API заказ «захватывается» условным `UPDATE` (pending → creating). Если бот упал посреди создания и неизвестно, создал ли сервер провайдер, заказ уходит на ручную проверку админу, а повторного создания нет.
- **Оплата применяется ровно один раз:** статус заказа и создание или продление сервера идут в одной транзакции. На pre-checkout Stars сверяются владелец, токен, валюта и сумма.
- **Пароли root** зашифрованы в базе (AES-256-GCM, ключ из `SECRET_KEY`, id сервера как связанные данные). В чат пароль не отправляется, только в Mini App по запросу владельца.
- **Удаляются только свои серверы.** Бот выключает и удаляет только серверы из своей базы, у которых истекли аренда и льготный период. Серверы, которые он не создавал, на аккаунте провайдера не трогает никогда.
- **initData.** Каждый запрос API подписан Telegram, все обращения к серверам и заказам ограничены владельцем (покрыто тестами).
- **Ограничения:**
  - пауза между действиями с сервером;
  - 40 действий в минуту;
  - не больше 5 серверов на аккаунт;
  - подтверждение перед выключением, сбросом пароля и переустановкой.
- **Timeweb API.** Используются только задокументированные эндпоинты: `presets`, `os/servers`, `POST /servers`, `GET /servers/{id}`, `start`, `shutdown`, `reboot`, `reset-password`, `DELETE`. На ответы 429 и 5xx бот повторяет запрос. Переустановки ОС в публичном API нет, поэтому с Timeweb она отключена и делается в панели провайдера (в демо-режиме работает).

## <a><img src="docs/readme/plug.svg" width="35" alt="" align="absmiddle"></a>Подключение Timeweb Cloud

1. В панели Timeweb Cloud: «API и Terraform» → создать токен с правом удаления серверов. Впиши его в `TIMEWEB_TOKEN`.
2. Возьми id тарифов из `GET /api/v1/presets/servers` и пропиши их в `PLANS_JSON` (`presets` по локациям).
3. Поставь `PROVIDER=timeweb`, задай `SECRET_KEY` и `DEMO_PAYMENTS=0`.

<a id="start"></a>

## <a><img src="docs/readme/terminal.svg" width="35" alt="" align="absmiddle"></a>Запуск

```bash
pip install -r requirements.txt
cp .env.example .env
./run.sh            # сторож: туннель Cloudflare + бот, кнопка «VPS» в меню
```

`run.sh` раз в минуту проверяет публичный адрес и при обрыве поднимает новый туннель. Если задан свой домен в `WEBAPP_URL`, бот просто запускается.

## <a><img src="docs/readme/check.svg" width="35" alt="" align="absmiddle"></a>Тесты

```bash
python -m unittest -v tests.test_vps    # 18 тестов
python -m tests.preview preview/        # скриншоты Mini App (демо-облако, без Telegram)
```

Покрыто:
- цены и скидки, проверка заказа, однократное применение оплаты, проверки Stars, лимит серверов;
- создание сервера с зашифрованным паролем;
- повтор при временном сбое провайдера;
- окончательный сбой с уведомлением админу и возвратом Stars (только админом и только один раз);
- падение посреди создания: заказ уходит на проверку, повторного создания нет;
- выключение по окончании срока, продление и включение, удаление только после льготного периода;
- действия с сервером и права на них;
- адаптер Timeweb на фейковом сервере;
- изоляция API между пользователями.

<details>
<summary>Баннер проекта</summary>

<p align="center"><img src="docs/banner.png" width="720" alt="Bubble VPS"></p>

</details>

---

<p align="center">
  <a href="https://t.me/cunemu"><img src="docs/readme/dm-blue.svg" alt="Написать в Telegram" width="222"></a>
</p>

[Портфолио severom](https://github.com/rnsnwk-afk) · [Лицензия](LICENSE)
