# Схема бази даних — Bosco Lviv Parking

Цей документ описує структуру таблиць бази даних проєкту, щоб інший розробник (бекенд / ANPR / IoT-сервіс) міг легко відтворити її у своїй СКБД (**PostgreSQL** або **SQLite**) або підключитися напряму до спільної бази даних.

---

## 1. ER-діаграма зв’язків

```mermaid
erDiagram
    AUTH_USER ||--o{ PARKING_VEHICLES : "прив’язує авто"
    AUTH_USER ||--o| PARKING_NOTIFICATION_PREFS : "налаштування push"
    AUTH_USER ||--o{ PARKING_SESSIONS : "має сесії (опційно)"
    PARKING_VEHICLES ||--o{ PARKING_SESSIONS : "бере участь"
    PARKING_TARIFFS ||--o{ PARKING_SESSIONS : "тарифікує"
    PARKING_SESSIONS ||--o{ PARKING_PAYMENTS : "оплачується"
    PARKING_SESSIONS ||--o{ PARKING_QR_TOKENS : "генерує одноразові QR"
    PARKING_SESSIONS ||--o{ PARKING_GATE_EVENTS : "логує проїзди"
```

---

## 2. Правило зберігання держномерів (`plate_number`)

Усі держномери в БД зберігаються у **нормалізованому латинському форматі без пробілів і дефісів** (`VARCHAR(16)`):
- Приклад у БД: `BC1234AA`
- Візуальне форматування в UI: `BC 1234 AA`
- Кириличні літери-двійники (`А, В, Е, І, К, М, Н, О, Р, С, Т, Х`) автоматично транслітеруються у відповідні латинські символи (`A, B, E, I, K, M, H, O, P, C, T, X`). Це гарантує 100% збіг номера між OCR-модулем камери та номером, який водій ввів вручну у смартфоні.

---

## 3. Опис таблиць

### 3.1. `parking_tariffs` — Тарифні плани
| Поле | Тип | Опис | За замовчуванням |
| :--- | :--- | :--- | :--- |
| `id` | `BIGINT PK` | Первинний ключ | Auto |
| `name` | `VARCHAR(100)` | Назва тарифу | `Стандартний тариф Bosco Lviv` |
| `hourly_rate` | `DECIMAL(8,2)` | Погодинна ставка (₴/год) | `40.00` |
| `free_minutes` | `INTEGER` | Безкоштовний пільговий час (хв) | `15` |
| `daily_max` | `DECIMAL(8,2) NULL` | Максимальна сума за добу (₴) | `300.00` |
| `exit_window_minutes` | `INTEGER` | Час на виїзд після оплати (хв) | `15` |
| `qr_ttl_seconds` | `INTEGER` | Час дії одноразового QR-коду (сек) | `300` |
| `is_active` | `BOOLEAN` | Чи є тариф активним | `TRUE` |
| `updated_at` | `TIMESTAMPTZ` | Час останньої зміни | `NOW()` |

---

### 3.2. `parking_vehicles` — Прив’язані авто водіїв у PWA
| Поле | Тип | Опис |
| :--- | :--- | :--- |
| `id` | `BIGINT PK` | Первинний ключ |
| `user_id` | `INTEGER FK -> auth_user(id)` | Власник у PWA |
| `plate_number` | `VARCHAR(16) INDEX` | Нормалізований номер (`BC1234AA`) |
| `label` | `VARCHAR(80)` | Опис авто (`Škoda Octavia · Сірий`) |
| `is_default` | `BOOLEAN` | Основне авто користувача |
| `created_at` | `TIMESTAMPTZ` | Дата додавання |

*Унікальне обмеження:* `(user_id, plate_number)`.

---

### 3.3. `parking_sessions` — Паркувальні сесії (головна таблиця)
| Поле | Тип | Опис |
| :--- | :--- | :--- |
| `id` | `BIGINT PK` | Первинний ключ (`session_id`) |
| `plate_number` | `VARCHAR(16) INDEX` | Нормалізований номер авто |
| `user_id` | `INTEGER FK NULL` | Прив’язаний водій (`NULL` для гостя без PWA) |
| `vehicle_id` | `BIGINT FK NULL` | Прив’язане авто (`NULL` для гостя) |
| `tariff_id` | `BIGINT FK` | Тариф сесії (`parking_tariffs.id`) |
| `status` | `VARCHAR(24) INDEX` | Статус сесії (див. перелік нижче) |
| `location_name` | `VARCHAR(120)` | Локація (`Навчальний центр Bosco Lviv`) |
| `entry_gate` | `VARCHAR(32)` | Код в’їзної стійки (`E-01`) |
| `exit_gate` | `VARCHAR(32)` | Код виїзної стійки (`X-01` або порожньо) |
| `anpr_confidence` | `DECIMAL(5,2)` | Впевненість розпізнавання ANPR у % (`99.40`) |
| `entry_time` | `TIMESTAMPTZ INDEX` | Час фіксації в’їзду |
| `paid_at` | `TIMESTAMPTZ NULL` | Час останньої оплати |
| `paid_until` | `TIMESTAMPTZ NULL` | Кінець вікна вільного виїзду (`paid_at + 15 хв`) |
| `exit_time` | `TIMESTAMPTZ NULL` | Фактичний час виїзду |
| `gross_amount` | `DECIMAL(8,2)` | Нарахована сума до вирахування пільги |
| `discount_amount` | `DECIMAL(8,2)` | Знижка за пільгові хвилини |
| `amount_paid` | `DECIMAL(8,2)` | Сумарно сплачено за сесію |
| `is_grace_exit` | `BOOLEAN` | `TRUE`, якщо авто виїхало у пільговий період (`0 ₴`) |
| `notes` | `VARCHAR(255)` | Службова примітка (наприклад, причина ручного закриття) |

#### Допустимі значення `parking_sessions.status`:
- `ENTERING` — Камера на в’їзді розпізнала авто, очікується перетин фотоелемента.
- `ACTIVE` — Авто перебуває на території паркінгу.
- `PAYMENT_REQUIRED` — Авто стоїть біля виїзної стійки, виставлено рахунок (POS / одноразовий QR).
- `PAID` — Сесію оплачено, діє вікно виїзду (`paid_until`).
- `CLOSED` — Авто успішно виїхало, сесію завершено.
- `MANUAL_CLOSED` — Сесію закрито вручну диспетчером.
- `CANCELLED` — Авто не перетнуло фотоелемент на в’їзді (здало назад).

---

### 3.4. `parking_payments` — Транзакції оплат та квитанції
| Поле | Тип | Опис |
| :--- | :--- | :--- |
| `id` | `BIGINT PK` | Первинний ключ |
| `receipt_number` | `VARCHAR(24) UNIQUE` | Код квитанції (`RX-2612-44A1`) |
| `session_id` | `BIGINT FK` | Посилання на `parking_sessions(id)` |
| `amount` | `DECIMAL(8,2)` | Сплачена сума (`₴`) |
| `gross_amount` | `DECIMAL(8,2)` | Повна сума до знижки |
| `discount_amount` | `DECIMAL(8,2)` | Пільгова знижка |
| `channel` | `VARCHAR(16)` | `PWA` \| `QR_PWA` \| `POS` \| `GRACE` \| `MANUAL` |
| `provider_label` | `VARCHAR(48)` | Назва методу (`Apple Pay`, `Google Pay`, `POS NFC` тощо) |
| `status` | `VARCHAR(16)` | `PENDING` \| `SUCCESS` \| `FAILED` |
| `created_at` | `TIMESTAMPTZ` | Час проведення транзакції |

---

### 3.5. `parking_qr_tokens` — Одноразові QR-токени виїзної стійки
| Поле | Тип | Опис |
| :--- | :--- | :--- |
| `id` | `BIGINT PK` | Первинний ключ |
| `token` | `VARCHAR(32) UNIQUE` | Короткий одноразовий код (напр. `9f3a8c1b`, маршрут `/q/<token>`) |
| `session_id` | `BIGINT FK` | Сесія, за яку виставлено рахунок |
| `gate_id` | `VARCHAR(32)` | Код виїзної стійки (`X-01`) |
| `amount_snapshot` | `DECIMAL(8,2)` | Сума до сплати на момент генерації QR |
| `expires_at` | `TIMESTAMPTZ` | Час закінчення дії (`NOW() + qr_ttl_seconds`) |
| `used_at` | `TIMESTAMPTZ NULL` | Коли токен було погашено оплатою |
| `is_invalidated` | `BOOLEAN` | `TRUE`, якщо токен вже використано або замінено новим |

---

### 3.6. `parking_notification_prefs` — Налаштування сповіщень водія
| Поле | Тип | Опис |
| :--- | :--- | :--- |
| `id` | `BIGINT PK` | Первинний ключ |
| `user_id` | `INTEGER UNIQUE FK` | Користувач PWA |
| `master_enabled` | `BOOLEAN` | Головний перемикач сповіщень |
| `on_session_start` | `BOOLEAN` | Сповіщення про заїзд авто |
| `on_grace_ending` | `BOOLEAN` | Попередження про кінець пільгових хвилин |
| `on_exit_window_closing` | `BOOLEAN` | Попередження про завершення вікна на виїзд |

---

### 3.7. `parking_gate_events` — Журнал подій шлагбаумів та камер
| Поле | Тип | Опис |
| :--- | :--- | :--- |
| `id` | `BIGINT PK` | Первинний ключ |
| `gate_id` | `VARCHAR(32)` | `E-01` (в’їзд) або `X-01` (виїзд) |
| `direction` | `VARCHAR(12)` | `ENTRY` \| `EXIT` |
| `event_type` | `VARCHAR(24)` | `SCAN` \| `BARRIER_OPEN` \| `PAYMENT_PROMPT` \| `VEHICLE_PASSED` \| `MANUAL_OPEN` \| `CANCELLED` |
| `plate_number` | `VARCHAR(16)` | Розпізнаний номер |
| `session_id` | `BIGINT FK NULL` | Пов’язана сесія |
| `message` | `VARCHAR(255)` | Людиночитаний опис події |
| `created_at` | `TIMESTAMPTZ` | Час події |
