# Bosco Lviv Parking — Smart Parking PWA

Автоматизована безталонна система паркування (Free-Flow ANPR) із мобільним **PWA-застосунком** для водіїв, гостьовою оплатою за одноразовим QR-кодом (`/q/<token>`), симулятором в’їзної/виїзної стійок та панеллю диспетчера.

## Швидкий старт

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python manage.py migrate
python manage.py runserver
```

## Налаштування бази даних (SQLite / PostgreSQL)

За замовчуванням проєкт працює на локальній базі `db.sqlite3` без додаткових сервісів.
Для підключення до PostgreSQL (наприклад, спільної БД із напарником) скопіюйте `.env.example` у `.env` та змініть `DB_ENGINE=postgresql` і параметри підключення.
