from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def get_settings_root_keyboard(*, is_admin: bool = True) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="📇 Контакты и подписи", callback_data="settings_signatures")],
        [InlineKeyboardButton(text="📣 Каналы публикации", callback_data="settings_channels")],
        [InlineKeyboardButton(text="⏱ Публикация и интервалы", callback_data="settings_intervals")],
        [InlineKeyboardButton(text="🔐 Интеграции и токены", callback_data="settings_integrations")],
        [InlineKeyboardButton(text="📊 Оценка рынка Avito", callback_data="settings_avito_market")],
        [InlineKeyboardButton(text="🗂 Отчёты и списки", callback_data="settings_reports")],
        [InlineKeyboardButton(text="🏷️ Ценники", callback_data="settings_price_tags")],
        [InlineKeyboardButton(text="📋 Парсер 1С", callback_data="settings_1c_parser")],
        [InlineKeyboardButton(text="💾 Резервное копирование", callback_data="settings_backup")],
    ]
    if is_admin:
        buttons.append(
            [InlineKeyboardButton(text="🔄 Обновить с GitHub", callback_data="settings_update_project")],
        )
    buttons.extend([
        [InlineKeyboardButton(text="🧩 Меню новые", callback_data="mc_open")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_main")],
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_settings_channels_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="✈️ ID Telegram-канала", callback_data="settings_edit_channel_telegram_channel_id")],
        [InlineKeyboardButton(text="💬 ID канала Max", callback_data="settings_edit_channel_max_channel_id")],
        [InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_settings_reports_keyboard(
    *,
    battery_percent_enabled: bool = True,
    vk_wall_price_enabled: bool = True,
) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(
            text=("🟢" if battery_percent_enabled else "🔴") + " АКБ % в каталоге б/у",
            callback_data="settings_toggle_used_catalog_battery",
        )],
        [InlineKeyboardButton(
            text=("🟢" if vk_wall_price_enabled else "🔴") + " Автопрайс стены ВК",
            callback_data="settings_toggle_vk_wall_price",
        )],
        [InlineKeyboardButton(text="📊 VK: получатели отчёта", callback_data="settings_edit_report_vk_report_user_ids")],
        [InlineKeyboardButton(text="🆕 ID сообщений «Наличие» (прайс ТГ)", callback_data="settings_edit_report_availability_message_ids")],
        [InlineKeyboardButton(text="♻️ ID сообщений «Список б/у» (ТГ)", callback_data="settings_edit_report_used_products_list_message_ids")],
        [InlineKeyboardButton(text="💬 ID сообщений «Список б/у» (Max)", callback_data="settings_edit_report_max_used_products_list_message_ids")],
        [InlineKeyboardButton(text="💬 Создать каталог б/у в Max", callback_data="settings_max_catalog_reserve")],
        [InlineKeyboardButton(text="📣 Прайс (шаблон / маркеры ТГ)", callback_data="settings_vk_channel_price")],
        [InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_vk_channel_price_keyboard(*, links_enabled: bool = True) -> InlineKeyboardMarkup:
    link_label = "🔗 Ссылки на Market: вкл" if links_enabled else "🔗 Ссылки на Market: выкл"
    # Ручное «Обновить сейчас» не нужно: прайс сам edit'ится после смены цены/наличия.
    buttons = [
        [InlineKeyboardButton(text="●○ Маркеры прайса (ТГ)", callback_data="settings_vk_price_markers")],
        [InlineKeyboardButton(text="📋 Загрузить шаблон прайса", callback_data="settings_vk_price_template")],
        [InlineKeyboardButton(text=link_label, callback_data="settings_vk_price_toggle_links")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="settings_reports")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_settings_update_keyboard(
    *,
    running: bool = False,
    up_to_date: bool = False,
    has_update: bool = False,
    fetch_ok: bool = True,
) -> InlineKeyboardMarkup:
    buttons = []
    if running:
        buttons.append([
            InlineKeyboardButton(text="🔄 Обновить статус", callback_data="settings_update_project"),
        ])
    else:
        buttons.append([
            InlineKeyboardButton(text="🔄 Проверить снова", callback_data="settings_update_project"),
        ])
        if up_to_date:
            buttons.append([
                InlineKeyboardButton(text="🔄 Обновить всё равно", callback_data="settings_update_project_force"),
            ])
        else:
            buttons.append([
                InlineKeyboardButton(text="✅ Обновить", callback_data="settings_update_project_confirm"),
            ])
    if not running:
        buttons.append([
            InlineKeyboardButton(
                text="🧹 Освободить место",
                callback_data="settings_update_project_prune",
            ),
        ])
    buttons.append([
        InlineKeyboardButton(text="📋 Подробности / лог", callback_data="settings_update_project_status"),
    ])
    buttons.append([
        InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_settings_backup_keyboard(enabled: bool, media: bool) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(
            text=("🟢" if enabled else "🔴") + " Автобэкап (по расписанию)",
            callback_data="settings_backup_toggle_enabled",
        )],
        [InlineKeyboardButton(
            text=("🟢" if media else "🔴") + " Включать медиа в бэкап",
            callback_data="settings_backup_toggle_media",
        )],
        [InlineKeyboardButton(text="🔑 Токен бота бэкапа", callback_data="settings_backup_edit_token")],
        [InlineKeyboardButton(text="💬 Chat ID получателя", callback_data="settings_backup_edit_chat_id")],
        [InlineKeyboardButton(text="🏷 Имя проекта", callback_data="settings_backup_edit_project_name")],
        [InlineKeyboardButton(text="🕒 Время (ЧЧ:ММ)", callback_data="settings_backup_edit_schedule")],
        [InlineKeyboardButton(text="📦 Сделать бэкап сейчас", callback_data="settings_backup_run_now")],
        [InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_settings_signatures_keyboard(
    enabled: bool,
    vk_market_enabled: bool,
    catalog_enabled: bool,
    *,
    vk_stories_button_text: str = "🔴 Сторис: выкл",
) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(
            text=("🟢" if enabled else "🔴") + " Подпись",
            callback_data="settings_toggle_signature"
        )],
        [InlineKeyboardButton(
            text=("🟢" if vk_market_enabled else "🔴") + " Товары ВК",
            callback_data="settings_toggle_vk_market"
        )],
        [InlineKeyboardButton(
            text=vk_stories_button_text[:64],
            callback_data="settings_cycle_vk_stories_mode"
        )],
        [InlineKeyboardButton(
            text=("🟢" if catalog_enabled else "🔴") + " Блок «Каталог б/у» в постах",
            callback_data="settings_toggle_telegram_used_catalog"
        )],
        [InlineKeyboardButton(
            text="🔗 Ссылка каталога б/у (Telegram)",
            callback_data="settings_edit_tg_catalog_url",
        )],
        [InlineKeyboardButton(
            text="🔗 Ссылка каталога б/у (VK)",
            callback_data="settings_edit_vk_catalog_url",
        )],
        [InlineKeyboardButton(
            text="🔗 Ссылка каталога б/у (Max)",
            callback_data="settings_edit_max_catalog_url",
        )],
        [InlineKeyboardButton(text="✏️ Изменить поля подписей", callback_data="settings_edit_signatures_menu")],
        [InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_settings_contacts_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="Telegram username", callback_data="settings_edit_contact_telegram_username")],
        [InlineKeyboardButton(text="Telegram user id", callback_data="settings_edit_contact_telegram_user_id")],
        [InlineKeyboardButton(text="Телефон", callback_data="settings_edit_contact_phone")],
        [InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_settings_signatures_edit_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="📘 VK", callback_data="settings_preview_vk")],
        [InlineKeyboardButton(text="✈️ Telegram", callback_data="settings_preview_telegram")],
        [InlineKeyboardButton(text="📷 Instagram", callback_data="settings_preview_instagram")],
        [InlineKeyboardButton(text="💬 Max", callback_data="settings_preview_max")],
        [InlineKeyboardButton(text="⬅️ Назад к контактам и подписям", callback_data="settings_signatures")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_signature_platform_fields_keyboard(platform: str) -> InlineKeyboardMarkup:
    if platform == "vk":
        buttons = [
            [InlineKeyboardButton(text="Ссылка VK", callback_data="settings_edit_signature_vk")],
            [InlineKeyboardButton(text="VK short Avito", callback_data="settings_edit_signature_vk_short_avito")],
            [InlineKeyboardButton(text="VK short Telegram", callback_data="settings_edit_signature_vk_short_telegram")],
        ]
    elif platform == "telegram":
        buttons = [
            [InlineKeyboardButton(text="Telegram username", callback_data="settings_edit_contact_telegram_username")],
            [InlineKeyboardButton(text="Telegram user id", callback_data="settings_edit_contact_telegram_user_id")],
            [InlineKeyboardButton(text="Ссылка Telegram", callback_data="settings_edit_signature_telegram")],
            [InlineKeyboardButton(text="Ссылка Avito", callback_data="settings_edit_signature_avito")],
            [InlineKeyboardButton(text="Ссылка Instagram", callback_data="settings_edit_signature_instagram")],
            [InlineKeyboardButton(text="Телефон", callback_data="settings_edit_contact_phone")],
            [InlineKeyboardButton(text="Телефон подписи", callback_data="settings_edit_signature_phone")],
        ]
    elif platform == "instagram":
        buttons = [
            [InlineKeyboardButton(text="Ссылка Instagram", callback_data="settings_edit_signature_instagram")],
            [InlineKeyboardButton(text="Ссылка VK", callback_data="settings_edit_signature_vk")],
            [InlineKeyboardButton(text="Ссылка Telegram", callback_data="settings_edit_signature_telegram")],
        ]
    else:  # max
        buttons = [
            [InlineKeyboardButton(text="Telegram username", callback_data="settings_edit_contact_telegram_username")],
            [InlineKeyboardButton(text="Telegram user id", callback_data="settings_edit_contact_telegram_user_id")],
            [InlineKeyboardButton(text="Ссылка VK", callback_data="settings_edit_signature_vk")],
            [InlineKeyboardButton(text="Ссылка Avito", callback_data="settings_edit_signature_avito")],
            [InlineKeyboardButton(text="Ссылка Telegram", callback_data="settings_edit_signature_telegram")],
            [InlineKeyboardButton(text="Ссылка Instagram", callback_data="settings_edit_signature_instagram")],
            [InlineKeyboardButton(text="Телефон", callback_data="settings_edit_contact_phone")],
        ]

    buttons.append([InlineKeyboardButton(text="⬅️ Назад к платформам", callback_data="settings_edit_signatures_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_input_cancel_keyboard(return_callback: str) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="⬅️ Назад", callback_data=return_callback)],
        [InlineKeyboardButton(text="❌ Отмена ввода", callback_data="settings_cancel_input")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_max_catalog_reserve_count_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="15 (обычно)", callback_data="settings_max_catalog_count_15")],
            [
                InlineKeyboardButton(text="10", callback_data="settings_max_catalog_count_10"),
                InlineKeyboardButton(text="20", callback_data="settings_max_catalog_count_20"),
            ],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="settings_cancel_input")],
        ]
    )


def get_max_catalog_reserve_confirm_keyboard(*, has_existing: bool) -> InlineKeyboardMarkup:
    if has_existing:
        rows = [
            [InlineKeyboardButton(text="➕ Добавить к текущим", callback_data="settings_max_catalog_do_append")],
            [InlineKeyboardButton(text="🆕 Создать новые (заменить ID)", callback_data="settings_max_catalog_do_replace")],
        ]
    else:
        rows = [
            [InlineKeyboardButton(text="✅ Создать посты в канале", callback_data="settings_max_catalog_do_new")],
        ]
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="settings_cancel_input")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_settings_intervals_keyboard(data: dict) -> InlineKeyboardMarkup:
    enabled = data["publishing"]["enabled"]
    interval = data["publishing"]["interval_minutes"]
    labels = {
        "vk": "VK",
        "telegram": "Telegram",
        "instagram": "Instagram",
        "max": "Max",
        "avito": "Авито",
    }

    buttons = []
    for platform in ("vk", "telegram", "instagram", "max", "avito"):
        icon = "🟢" if enabled.get(platform, True) else "🔴"
        minutes = int(interval.get(platform, 3))
        buttons.append([
            InlineKeyboardButton(
                text=f"{icon} {labels[platform]}: {minutes} мин",
                callback_data=f"settings_platform_{platform}"
            )
        ])

    buttons.append([InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_platform_interval_keyboard(
    platform: str,
    enabled: bool,
    *,
    vk_upload_strict: bool | None = None,
    vk_wall_requires_market: bool | None = None,
) -> InlineKeyboardMarkup:
    labels = {"vk": "VK", "telegram": "Telegram", "instagram": "Instagram", "max": "Max", "avito": "Авито"}
    p_name = labels.get(platform, platform)
    buttons = [
        [InlineKeyboardButton(
            text=(f"🟢 {p_name}: включено" if enabled else f"🔴 {p_name}: выключено"),
            callback_data=f"settings_toggle_platform_{platform}"
        )],
    ]
    if platform == "vk":
        strict_on = True if vk_upload_strict is None else bool(vk_upload_strict)
        requires_on = (
            True if vk_wall_requires_market is None else bool(vk_wall_requires_market)
        )
        buttons.append(
            [
                InlineKeyboardButton(
                    text=(
                        "🟢 Полное медиа обязательно"
                        if strict_on
                        else "🟡 Частичное медиа разрешено"
                    ),
                    callback_data="settings_toggle_vk_upload_strict",
                )
            ]
        )
        buttons.append(
            [
                InlineKeyboardButton(
                    text=(
                        "🟢 Лента только с товаром"
                        if requires_on
                        else "🟡 Лента без товара OK"
                    ),
                    callback_data="settings_toggle_vk_wall_requires_market",
                )
            ]
        )
    buttons.extend(
        [
            [
                InlineKeyboardButton(text="3", callback_data=f"settings_interval_{platform}_3"),
                InlineKeyboardButton(text="5", callback_data=f"settings_interval_{platform}_5"),
                InlineKeyboardButton(text="10", callback_data=f"settings_interval_{platform}_10"),
            ],
            [
                InlineKeyboardButton(text="15", callback_data=f"settings_interval_{platform}_15"),
                InlineKeyboardButton(text="30", callback_data=f"settings_interval_{platform}_30"),
                InlineKeyboardButton(text="45", callback_data=f"settings_interval_{platform}_45"),
            ],
            [
                InlineKeyboardButton(
                    text="✏️ Свой интервал",
                    callback_data=f"settings_interval_custom_{platform}",
                )
            ],
            [InlineKeyboardButton(text="⬅️ Назад к интервалам", callback_data="settings_intervals")],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_settings_integrations_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="📘 VK", callback_data="settings_integration_platform_vk")],
        [InlineKeyboardButton(text="✈️ Telegram", callback_data="settings_integration_platform_telegram")],
        [InlineKeyboardButton(text="💬 Max", callback_data="settings_integration_platform_max")],
        [InlineKeyboardButton(text="🛒 Авито", callback_data="settings_integration_platform_avito")],
        [InlineKeyboardButton(text="📷 Instagram", callback_data="settings_integration_platform_instagram")],
        [InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_integration_platform_keyboard(platform: str) -> InlineKeyboardMarkup:
    if platform == "vk":
        buttons = [
            [InlineKeyboardButton(text="Токен VK", callback_data="settings_edit_integration_vk_access_token")],
            [InlineKeyboardButton(text="ID группы VK", callback_data="settings_edit_integration_vk_group_id")],
            [InlineKeyboardButton(text="ID приложения VK", callback_data="settings_edit_integration_vk_app_id")],
            [InlineKeyboardButton(text="Защищённый ключ VK", callback_data="settings_edit_integration_vk_app_secret")],
        ]
    elif platform == "telegram":
        buttons = [
            [InlineKeyboardButton(text="Токен Telegram бота", callback_data="settings_edit_integration_telegram_bot_token")],
            [InlineKeyboardButton(text="ID Telegram канала", callback_data="settings_edit_integration_telegram_channel_id")],
        ]
    elif platform == "max":
        buttons = [
            [InlineKeyboardButton(text="Токен Max", callback_data="settings_edit_integration_max_bot_token")],
            [InlineKeyboardButton(text="ID канала Max", callback_data="settings_edit_integration_max_channel_id")],
            [InlineKeyboardButton(text="Base URL Max API", callback_data="settings_edit_integration_max_api_base_url")],
        ]
    elif platform == "avito":
        from app.services.settings_service import get_settings_service

        svc = get_settings_service()
        discount_rub = svc.get_avito_new_iphone_price_discount_rub()
        discount_on = svc.is_avito_new_iphone_price_minus_3000_enabled()
        discount_toggle_label = (
            f"Цена Avito −{discount_rub} (новые iPhone): вкл"
            if discount_on
            else f"Цена Avito −{discount_rub} (новые iPhone): выкл"
        )
        stock_sync = svc.is_avito_new_stock_sync_enabled()
        stock_label = (
            "Остатки новых → Авито: вкл" if stock_sync else "Остатки новых → Авито: выкл"
        )
        cabinet = svc.is_avito_cabinet_enabled()
        cabinet_label = "Кабинет Авито: вкл" if cabinet else "Кабинет Авито: выкл"
        buttons = [
            [InlineKeyboardButton(text="Client ID", callback_data="settings_edit_integration_avito_client_id")],
            [InlineKeyboardButton(text="Client Secret", callback_data="settings_edit_integration_avito_client_secret")],
            [InlineKeyboardButton(text="Category ID (Авито)", callback_data="settings_edit_integration_avito_category_id")],
            [InlineKeyboardButton(text="Location ID (опц.)", callback_data="settings_edit_integration_avito_location_id")],
            [InlineKeyboardButton(text="Авто-создание из поста: вкл/выкл", callback_data="settings_avito_toggle_auto_create")],
            [InlineKeyboardButton(text="Вид объявления: own / resale", callback_data="settings_avito_toggle_listing_kind")],
            [InlineKeyboardButton(text="Мультиобъявление: вкл/выкл", callback_data="settings_avito_toggle_multi")],
            [InlineKeyboardButton(text="Доставка: следующий режим", callback_data="settings_avito_cycle_delivery")],
            [InlineKeyboardButton(text=discount_toggle_label, callback_data="settings_avito_toggle_new_iphone_minus_3000")],
            [
                InlineKeyboardButton(
                    text=f"Скидка Avito (новые iPhone): {discount_rub} ₽",
                    callback_data="settings_edit_integration_avito_new_iphone_price_discount_rub",
                )
            ],
            [InlineKeyboardButton(text=cabinet_label, callback_data="settings_avito_toggle_cabinet")],
            [InlineKeyboardButton(text=stock_label, callback_data="settings_avito_toggle_stock_sync")],
            [
                InlineKeyboardButton(
                    text="Порог баланса (₽)",
                    callback_data="settings_edit_integration_avito_low_balance_rub",
                )
            ],
        ]
    elif platform == "instagram":
        buttons = [
            [InlineKeyboardButton(text="Токен Instagram Graph", callback_data="settings_edit_integration_instagram_graph_access_token")],
            [InlineKeyboardButton(text="App ID (Meta)", callback_data="settings_edit_integration_instagram_graph_app_id")],
            [InlineKeyboardButton(text="App Secret (Meta)", callback_data="settings_edit_integration_instagram_graph_app_secret")],
            [InlineKeyboardButton(text="ID Instagram-аккаунта (Graph User ID)", callback_data="settings_edit_integration_instagram_graph_user_id")],
            [InlineKeyboardButton(text="Обменять в long-lived сейчас", callback_data="settings_instagram_exchange_long_lived")],
        ]
    else:
        buttons = [
            [InlineKeyboardButton(text="Токен Instagram Graph", callback_data="settings_edit_integration_instagram_graph_access_token")],
            [InlineKeyboardButton(text="App ID (Meta)", callback_data="settings_edit_integration_instagram_graph_app_id")],
            [InlineKeyboardButton(text="App Secret (Meta)", callback_data="settings_edit_integration_instagram_graph_app_secret")],
            [InlineKeyboardButton(text="ID Instagram-аккаунта (Graph User ID)", callback_data="settings_edit_integration_instagram_graph_user_id")],
            [InlineKeyboardButton(text="Обменять в long-lived сейчас", callback_data="settings_instagram_exchange_long_lived")],
        ]

    buttons.append([InlineKeyboardButton(text="⬅️ Назад к соцсетям", callback_data="settings_integrations")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_settings_avito_market_keyboard(
    *,
    enabled: bool = True,
    use_spfa: bool = True,
    watchlist_enabled: bool = True,
    buyback_margin_pct: int = 13,
    buyback_min_margin_rub: int = 3000,
) -> InlineKeyboardMarkup:
    enabled_label = "Оценка рынка: вкл" if enabled else "Оценка рынка: выкл"
    spfa_label = "SPFA cookies: вкл" if use_spfa else "SPFA cookies: выкл"
    watchlist_label = (
        "Автообновление списка: вкл" if watchlist_enabled else "Автообновление списка: выкл"
    )
    margin_label = f"Маржа выкупа: {int(buyback_margin_pct)}%"
    min_margin_label = (
        f"Мин. наценка: {int(buyback_min_margin_rub):,}".replace(",", " ") + " ₽"
    )
    buttons = [
        [InlineKeyboardButton(text=enabled_label, callback_data="settings_avito_market_toggle_enabled")],
        [InlineKeyboardButton(text=spfa_label, callback_data="settings_avito_market_toggle_spfa")],
        [InlineKeyboardButton(text=watchlist_label, callback_data="settings_avito_market_toggle_watchlist")],
        [
            InlineKeyboardButton(
                text=margin_label,
                callback_data="settings_edit_integration_avito_buyback_margin_pct",
            )
        ],
        [
            InlineKeyboardButton(
                text=min_margin_label,
                callback_data="settings_edit_integration_avito_buyback_min_margin_rub",
            )
        ],
        [InlineKeyboardButton(text="SPFA API ключ", callback_data="settings_edit_integration_spfa_api_key")],
        [
            InlineKeyboardButton(
                text="Прокси (login:pass@host:port)",
                callback_data="settings_edit_integration_avito_market_proxy",
            )
        ],
        [
            InlineKeyboardButton(
                text="Ссылка смены IP прокси",
                callback_data="settings_edit_integration_avito_market_proxy_change_url",
            )
        ],
        [
            InlineKeyboardButton(
                text="Токен API mobileproxy",
                callback_data="settings_edit_integration_mobileproxy_api_token",
            )
        ],
        [InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_settings_price_tags_keyboard(markup_percent: int) -> InlineKeyboardMarkup:
    from app.utils.price_tag_pricing import PRESET_STRIKE_MARKUP_PERCENTS

    preset_row = []
    for pct in PRESET_STRIKE_MARKUP_PERCENTS:
        label = f"✅ +{pct}%" if markup_percent == pct else f"+{pct}%"
        preset_row.append(
            InlineKeyboardButton(
                text=label,
                callback_data=f"settings_price_tags_pct_{pct}",
            )
        )
    if markup_percent in PRESET_STRIKE_MARKUP_PERCENTS:
        custom_label = "✏️ Свой %"
    else:
        custom_label = f"✅ +{markup_percent}% (свой)"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            preset_row,
            [
                InlineKeyboardButton(
                    text=custom_label,
                    callback_data="settings_price_tags_pct_custom",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📝 Текст по умолчанию (iPhone)",
                    callback_data="settings_price_tags_edit_iphone",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📝 Текст по умолчанию (iPad)",
                    callback_data="settings_price_tags_edit_ipad",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📝 Общий fallback-текст",
                    callback_data="settings_price_tags_edit_footer",
                )
            ],
            [InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root")],
        ]
    )


def get_settings_1c_parser_keyboard(enabled: bool) -> InlineKeyboardMarkup:
    toggle_label = "🟢 Парсер 1С: включён" if enabled else "🔴 Парсер 1С: выключен"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=toggle_label, callback_data="settings_1c_parser_toggle")],
            [
                InlineKeyboardButton(
                    text="✏️ Изменить нижний блок",
                    callback_data="settings_1c_parser_edit_footer",
                )
            ],
            [
                InlineKeyboardButton(
                    text="♻️ Сбросить нижний блок на шаблон",
                    callback_data="settings_1c_parser_reset_footer",
                )
            ],
            [InlineKeyboardButton(text="⬅️ Назад к настройкам", callback_data="settings_root")],
        ]
    )
