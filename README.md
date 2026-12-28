# PRO TEST BOT

Aiogram 3 va SQLAlchemy 2 asosidagi ko'p tilli (o'zbek, rus, ingliz) test boti: ro'yxatdan o'tish, fanlar/kategoriyalar bo'yicha testlar, taymer, natijalar va savollar tahlili, reyting, statistika, Excel/CSV import-eksport va to'liq admin panel.

## Texnologiyalar

- Python 3.12+ (3.14 bilan ham sinovdan o'tgan)
- aiogram 3, SQLAlchemy 2 (async), asyncpg, Alembic
- PostgreSQL, Redis (ixtiyoriy — bo'lmasa xotira ichidagi cache/FSM ishlatiladi)
- openpyxl (`.xlsx` import/eksport), pydantic-settings

## Tez boshlash

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
# .env faylida BOT_TOKEN va ADMIN_IDS ni to'ldiring
alembic upgrade head
python main.py
```

`.env` asosiy o'zgaruvchilari:

| O'zgaruvchi | Tavsif |
| --- | --- |
| `BOT_TOKEN` | BotFather bergan token (majburiy) |
| `ADMIN_IDS` | Admin Telegram ID'lari, vergul bilan: `111,222` |
| `DATABASE_URL` | `postgresql+asyncpg://user:pass@host:5432/db` (Render `postgres://` URL ham avtomatik aylantiriladi) |
| `REDIS_URL` | `redis://localhost:6379/0` (bo'sh bo'lsa MemoryCache/MemoryStorage) |
| `DEFAULT_LANGUAGE` | `uz` / `ru` / `en` |
| `TIMEZONE` | Standart `Asia/Tashkent` |
| `THROTTLE_LIMIT` / `THROTTLE_WINDOW` | Rate-limit: oynada ruxsat etilgan update'lar soni |
| `AUTO_CREATE_TABLES` | `true` faqat tez lokal ishga tushirish uchun; production'da `alembic upgrade head` |

## Docker

```powershell
Copy-Item .env.example .env
# BOT_TOKEN va ADMIN_IDS ni yozing
docker compose up -d --build
docker compose logs -f bot
```

`docker-compose.yml` PostgreSQL va Redis ko'taradi, bot konteyneri avval `alembic upgrade head` bajaradi.

## Render deploy

`render.yaml` Blueprint fayli mavjud: worker + PostgreSQL + Redis. Render'da "New > Blueprint" orqali repo'ni ulang, `BOT_TOKEN` va `ADMIN_IDS` secret'larini kiriting. Start command: `alembic upgrade head && python main.py`.

## Admin panel

- Telegram ID `ADMIN_IDS` ichida bo'lgan foydalanuvchilar asosiy menyuda "Admin panel" tugmasini yoki `/admin` buyrug'ini ko'radi.
- Bo'limlar: statistika, foydalanuvchilar (qidirish/ko'rish/bloklash), fanlar, kategoriyalar, testlar, savollar, import, eksport.
- Test yaratishda fan, kategoriya, nom, vaqt (daqiqa) va ixtiyoriy boshlanish/tugash vaqti kiritiladi.
- Savol: 4 ta variant (A–D), bitta yoki bir nechta to'g'ri javob, ixtiyoriy izoh.

## Import formati

`.csv` (UTF-8 yoki cp1251; `,` `;` tab) yoki `.xlsx` fayl. Birinchi qator sarlavha:

```csv
question,option_a,option_b,option_c,option_d,correct,explanation
2 + 2 nechaga teng?,3,4,5,6,B,To'rt boshlang'ich arifmetikadagi yig'indi.
"Quyidagilardan qaysilari tub son?",2,3,4,6,"A,B",2 va 3 tub sonlar.
```

- `correct`: `A`, `B`, `C`, `D` yoki bir nechta: `A,B`, `AC` (bitta harf bo'lmasa savol ko'p javobli bo'ladi).
- `explanation` ixtiyoriy. Maksimal 500 qator, 2 MB.
- Namuna: `scripts/sample_questions.csv`.

## Testlar va tekshiruvlar

```powershell
pytest
python -m compileall -q app main.py
```

Testlar SQLite (`aiosqlite`) bilan ishlaydi; PostgreSQL talab qilinmaydi.

## Struktura

```
app/
  cache/         Redis va Memory cache
  config/        Sozlamalar
  database/      Modellar, session, Base
  filters/       AdminFilter
  handlers/      User va admin handlerlari
  keyboards/     Inline klaviaturalar
  locales/       uz/ru/en JSON tarjimalar
  middlewares/   DbSession, User, Throttling
  services/      Biznes logika (catalog, attempts, results, ratings, stats, import/export, users)
  states/        FSM state'lar
  utils/         render, i18n, time, text, ui, logging
alembic/         Migratsiyalar
scripts/         Namuna fayllar
tests/           pytest testlari
main.py          Kirish nuqtasi, expiry worker, error handler
```
