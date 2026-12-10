from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Any

from bot.ui import LINE, e

METHOD = {"stars": "Telegram Stars", "sbp": "СБП", "crypto": "CryptoBot"}
OS_NAMES = {"ubuntu": "Ubuntu", "debian": "Debian", "centos": "CentOS", "almalinux": "AlmaLinux", "fedora": "Fedora",
            "freebsd": "FreeBSD", "rockylinux": "Rocky Linux", "gentoo": "Gentoo", "arch": "Arch Linux"}


def h(t: Any) -> str:
    return escape(str(t or ""), quote=False)


def d(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y")


def os_title(o: dict) -> str:
    return f"{OS_NAMES.get(str(o.get('name', '')).lower(), str(o.get('name', '')).capitalize())} {o.get('version', '')}".strip()


def months(n: int) -> str:
    return {1: "1 месяц", 3: "3 месяца", 6: "6 месяцев", 12: "12 месяцев"}.get(n, f"{n} мес.")


def spec(plan: dict) -> str:
    return f"{plan['cpu']} vCPU · {plan['ram_gb']} ГБ RAM · {plan['disk_gb']} ГБ NVMe"


def money(o) -> str:
    return f"{o['amount']} ⭐" if o["method"] == "stars" else f"{o['amount']} ₽"


def welcome(cfg: Any, name: str) -> str:
    return (f"{e('🚀')} <b>{h(cfg.brand)}</b>\n<i>VPS за пару минут прямо в Telegram</i>\n{LINE}\n"
            f"Привет, <b>{h(name)}</b>! {e('👋')}\n\n"
            f"{e('⚡')} NVMe-диски, root-доступ, Ubuntu, Debian и другие ОС\n"
            f"{e('📍')} Локации: Россия, Польша, Казахстан\n"
            f"{e('🔄')} Включить, выключить, перезагрузить, сбросить пароль прямо в приложении\n"
            f"{e('💎')} Скидка до 15% при оплате на год\n\n"
            f"Выбирай сервер в приложении {e('👇')}")


NO_WEBAPP = f"{e('⚠️')} Приложение временно недоступно. Попробуй через пару минут."


def paid_new(o, srv) -> str:
    return (f"{e('🎉')} <b>Оплата прошла!</b>\n{LINE}\n"
            f"Создаю сервер: {h(srv['os_name'])}, {months(o['months'])}.\n"
            f"Обычно это занимает 1–3 минуты, я напишу, когда всё будет готово {e('⏳')}")


def ready(srv, ip: str) -> str:
    return (f"{e('✅')} <b>Сервер готов</b>\n{LINE}\n"
            f"IP: <code>{h(ip)}</code>\nОС: {h(srv['os_name'])}\n"
            f"Подключение: <code>ssh root@{h(ip)}</code>\n\n"
            f"{e('🔒')} Пароль root лежит в приложении: здесь его нет, чтобы он не остался в истории чата.")


def renewed(o, srv) -> str:
    return (f"{e('✅')} <b>Сервер продлён</b> на {months(o['months'])}\n"
            f"Работает до <b>{d(srv['expires_at'])}</b> · {money(o)}")


def expiring(srv, tag: str, grace: int) -> str:
    left = "завтра" if tag == "1" else "через 3 дня"
    return (f"{e('⏳')} <b>Аренда сервера {h(srv['name'])} заканчивается {left}</b> ({d(srv['expires_at'])})\n"
            f"Продли заранее: оставшиеся дни сохранятся. После окончания сервер выключится, "
            f"а через {grace} дн. будет удалён вместе с данными.")


def suspended(srv, grace: int) -> str:
    return (f"{e('🛑')} <b>Сервер {h(srv['name'])} выключен</b>: аренда закончилась.\n"
            f"Данные сохранены ещё {grace} дн. Продли, и он сразу включится.")


def deleted(srv) -> str:
    return f"{e('🗑')} Сервер {h(srv['name'])} удалён: аренду не продлили. Можно арендовать новый в приложении."


def create_failed(srv) -> str:
    return (f"{e('⚠️')} <b>Не получилось создать сервер</b>\n"
            f"Провайдер не ответил. Деньги не пропадут: администратор уже получил уведомление и вернёт оплату "
            f"или создаст сервер вручную.")


def refunded(o) -> str:
    return f"{e('💸')} Оплата по заказу #{o['id']} возвращена: {money(o)}."


def admin_sale(o, user) -> str:
    who = f"@{h(user['username'])}" if user and user["username"] else f"<code>{o['user_id']}</code>"
    what = "новый сервер" if o["kind"] == "new" else f"продление #{o['server_id']}"
    return f"{e('💰')} <b>Заказ #{o['id']}</b>: {who} · {what} · {o['plan_id']} · {months(o['months'])} · {money(o)}"


def admin_failed(srv, reason: str, o) -> str:
    return (f"{e('⚠️')} <b>Сервер #{srv['id']} не создан</b>\nПользователь <code>{srv['user_id']}</code>, "
            f"заказ #{o['id'] if o else '?'}\nПричина: <code>{h(reason)[:300]}</code>")


def admin_review(srv) -> str:
    return (f"{e('🔍')} <b>Сервер #{srv['id']} на проверку</b>\nБот упал во время создания: неизвестно, создал ли его "
            f"провайдер. Проверь панель провайдера, чтобы не создать сервер дважды.")


def admin(st: dict, cfg: Any, provider: str) -> str:
    return (f"{e('⚙️')} <b>{h(cfg.brand)} · админ</b>\n{LINE}\n"
            f"Провайдер: <b>{'Timeweb Cloud' if provider == 'timeweb' else '🧪 демо'}</b>\n"
            f"{e('👥')} Пользователей: <b>{st['users']}</b>\n"
            f"{e('✅')} Работает серверов: <b>{st['active']}</b> · выключено за неуплату: {st['suspended']}\n"
            f"{e('⚠️')} Требуют внимания: <b>{st['problems']}</b>\n"
            f"{e('💰')} За 30 дней: {st['stars']} ⭐ · {st['rub']} ₽")


def unmatched(user_id: int, total: int, charge: str) -> str:
    return (f"{e('⚠️')} <b>Платёж Stars без заказа</b>\nОт <code>{user_id}</code>, {total} ⭐\n"
            f"charge: <code>{h(charge)}</code>. Проверь и при необходимости верни.")
