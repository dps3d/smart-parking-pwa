# Bosco Lviv Parking — Smart Parking PWA

Автоматизована безталонна система паркування (Free-Flow ANPR) із мобільним **PWA-застосунком** для водіїв, гостьовою оплатою за одноразовим QR-кодом (`/q/<token>`), симулятором в’їзної/виїзної стійок та панеллю диспетчера.

## Швидкий старт

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

### Демо-доступи після `seed_demo`
- **Демо-водій:** `oleg@bosco.lviv.ua` / `bosco-demo`
- **Адміністратор / Диспетчер:** `admin` / `bosco-admin` (Django Admin: `/admin/`)
- **Гостьовий QR-токен для тесту:** `/q/demo9f3a`

## Схема бази даних для інтеграції

Повний опис таблиць, полів, статусів життєвого циклу сесії та правил нормалізації держномерів знаходиться у файлі [DB_SCHEMA.md](DB_SCHEMA.md).

За замовчуванням проєкт працює на локальній базі `db.sqlite3`. Для підключення до спільної бази PostgreSQL скопіюйте `.env.example` у `.env` та вкажіть `DB_ENGINE=postgresql` і параметри підключення.
