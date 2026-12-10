# OnlineKurs

O'zbek tilidagi zamonaviy onlayn kurslar platformasi. Talabalar kurslarni ko'rib chiqadi, Click yoki Payme orqali sotib oladi, video darslarni tomosha qiladi, progressini kuzatadi va sharh qoldiradi; o'qituvchilar kurs, bo'lim va darslarni yaratib video yuklaydi; adminlar butun tizimni boshqaradi.

- **Backend** — FastAPI + SQLAlchemy 2.0 + Pydantic v2, JWT autentifikatsiya, SQLite (standart) yoki MySQL
- **Frontend** — React 18 + TypeScript + Vite + Tailwind CSS, React Query, dark/light rejim, mobil moslashuv
- **To'lovlar** — Click (SHOP API) va Payme (Merchant API): to'lovdan so'ng kurs avtomatik ochiladi
- **Joylash** — bitta Docker image + Caddy (avtomatik HTTPS), `docker compose up` bilan
- **Testlar** — pytest (backend), ESLint + TypeScript strict + Playwright e2e (frontend)

---

## Tez boshlash (o'z kompyuteringizda)

Talablar: **Python 3.11+** va **Node.js 20+**.

### 1. Backend

```bash
cd backend
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt    # Windows: .venv\Scripts\pip install -r requirements-dev.txt
.venv/bin/python -m app.db.seed                  # demo ma'lumotlar (bir marta)
.venv/bin/uvicorn app.main:app --reload --port 8000
```

API hujjatlari: http://localhost:8000/docs

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Sayt: http://localhost:5173

### Demo akkauntlar

Barchasining paroli: **`Parol123!`**

| Rol | Email |
|---|---|
| Admin | `admin@onlinekurs.uz` |
| O'qituvchi | `ustoz@onlinekurs.uz` |
| O'qituvchi | `ustoz2@onlinekurs.uz` |
| Talaba | `talaba@onlinekurs.uz` |

Seed 6 ta kategoriya, 10 ta kurs (108 dars), talabalar, sharhlar va oxirgi 6 oy bo'yicha to'lovlarni yaratadi. Uni qayta ishga tushirish xavfsiz — admin mavjud bo'lsa hech narsa qilmaydi.

Bu parol hammaga ma'lum, shuning uchun seed **faqat lokal ishlab chiqish uchun**: `ENVIRONMENT=production` da u ishlamaydi. Jonli saytda administrator `python -m app.db.create_admin` bilan yaratiladi (pastga qarang).

Lokal rejimda Click/Payme kalitlari kerak emas: checkout sahifasida **test to'lov** formasi chiqadi, pul yechilmaydi.

---

## Imkoniyatlar

**Mehmon**
- Bosh sahifa: mashhur kurslar, yo'nalishlar, qidiruv
- Katalog: qidiruv, kategoriya / daraja / narx filtrlari, saralash, sahifalash (URL bilan sinxron)
- Kurs sahifasi: dastur (bo'limlar va darslar), bepul ko'rish mumkin bo'lgan darslar, o'qituvchi, sharhlar

**Talaba**
- Ro'yxatdan o'tish / kirish (JWT, refresh token)
- Bepul kursga yozilish, pullik kursni Click yoki Payme orqali sotib olish (to'lovdan so'ng kurs darhol ochiladi)
- To'lovlar tarixi va har bir to'lov holati
- Dars pleyeri: video (mp4/webm yoki YouTube), qo'shimcha fayllar, "Darsni yakunlash", oldingi/keyingi dars
- Boshqaruv paneli: davom ettirish, progress, statistika
- Profil: ism, telefon, bio, avatar, parolni o'zgartirish
- Sharh va baho qoldirish (kursga kirish huquqi bo'lsa)

**O'qituvchi**
- Statistika: kurslar, talabalar, daromad, o'rtacha baho
- Kurs yaratish va tahrirlash: ma'lumot, muqova rasmi, dastur (bo'lim/dars qo'shish, tartiblash, video va fayl yuklash, bepul ko'rish belgisi), nashr qilish

**Admin**
- Statistika: foydalanuvchilar, kurslar, yozilishlar, daromad, oylik grafik, eng mashhur kurslar
- Foydalanuvchilar (rol, faollik), kurslar, to'lovlar (holatni o'zgartirish, qaytarish), kategoriyalar

---

## To'lovlar: Click va Payme

### Qanday ishlaydi

1. Talaba **Sotib olish** ni bosadi va checkout sahifasida Click yoki Payme ni tanlaydi.
2. Sayt uni to'lov tizimining himoyalangan sahifasiga yo'naltiradi. Karta ma'lumotlari OnlineKurs'ga kelmaydi.
3. To'lov tizimi serverga so'rov (callback) yuboradi: imzo/kalit, buyurtma va summa tekshiriladi, to'lov "to'langan" deb belgilanadi va kurs ochiladi.
4. Talaba `/payments/<raqam>` sahifasiga qaytadi. Sahifa tasdiqni kutib turadi va kurs ochilishi bilan "Darsni boshlash" tugmasini ko'rsatadi.

Checkout sahifasida faqat sozlangan to'lov tizimlari ko'rinadi. Hech biri sozlanmagan bo'lsa, "Onlayn to'lov hali ulanmagan" ogohlantirishi chiqadi.

Click va Payme serverga internet orqali murojaat qiladi, shuning uchun haqiqiy to'lovlar sayt domen va HTTPS bilan serverga joylangandan keyin ishlaydi.

### Test to'lov (`PAYMENTS_TEST_MODE`)

Pulsiz sinov checkout'i: istalgan karta raqami qabul qilinadi va kurs ochiladi. Standart holatda **development'da yoqiq, production'da o'chiq**. Jonli saytda yoqmang — aks holda har kim kursni bepul "sotib oladi".

### Click ulash

1. Click bilan shartnoma tuzing va merchant kabinetida servis yarating.
2. Servis sozlamalarida manzillarni kiriting:
   - **Prepare URL:** `https://<domen>/api/payments/click/prepare`
   - **Complete URL:** `https://<domen>/api/payments/click/complete`
3. `.env` ga yozing: `CLICK_SERVICE_ID`, `CLICK_MERCHANT_ID`, `CLICK_SECRET_KEY` (ixtiyoriy: `CLICK_MERCHANT_USER_ID`).

### Payme ulash

1. Payme Business kabinetida (business.paycom.uz) kassa yarating.
2. Kassa sozlamalarida:
   - **Endpoint URL:** `https://<domen>/api/payments/payme`
   - **Hisob (rekvizit) maydoni:** `order_id`
3. `.env` ga yozing: `PAYME_MERCHANT_ID` (kassa ID) va `PAYME_KEY` (kassa kaliti).
4. Avval sinov muhitida tekshiring: `PAYME_CHECKOUT_URL=https://test.paycom.uz` va `PAYME_KEY` ga test kalitni qo'ying, so'ng test.paycom.uz dagi tekshiruvlardan o'ting. Hammasi o'tgach, haqiqiy kalit va `https://checkout.paycom.uz` ga qayting.
5. Fiskal chek talab qilinsa: `PAYME_IKPU_CODE` (IKPU/MXIK kodi), `PAYME_PACKAGE_CODE` (qadoq kodi), `PAYME_VAT_PERCENT` (QQS foizi).

### Pulni qaytarish

Pul to'lov tizimi kabinetida qaytariladi.

- **Payme** bekor qilishni serverga o'zi xabar qiladi: to'lov "Qaytarilgan" bo'ladi va kursga kirish yopiladi.
- **Click** bu haqda xabar yubormaydi: pulni qaytargach, admin panelning **To'lovlar** bo'limida to'lovni "Qaytarilgan" holatiga o'tkazing — kursga kirish ham yopiladi.

---

## Sozlamalar (`.env`)

Namunalar: lokal ishlash uchun ildizdagi `.env.example` (backend uchun `backend/.env`, frontend uchun `frontend/.env`), server uchun `deploy/.env.example`.

| O'zgaruvchi | Standart | Izoh |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./onlinekurs.db` | MySQL: `mysql+pymysql://user:parol@localhost:3306/onlinekurs` |
| `SECRET_KEY` | (dev kalit) | **Production'da albatta o'zgartiring** — aks holda server ishga tushmaydi |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `30` | |
| `CORS_ORIGINS` | `http://localhost:5173` | vergul bilan bir nechta |
| `BACKEND_URL` | `http://localhost:8000` | yuklangan fayllar URL'i uchun |
| `FRONTEND_URL` | `CORS_ORIGINS` dagi birinchisi | sayt manzili: to'lovdan so'ng xaridor shu yerga qaytadi |
| `FRONTEND_DIST` | — | qurilgan frontend (`frontend/dist`) ni backend o'zi beradi (Docker'da yoqiq) |
| `UPLOAD_DIR` | `backend/uploads` | |
| `MAX_UPLOAD_MB` | `500` | video uchun maksimal hajm |
| `ENVIRONMENT` | `development` | `production` — `/docs` yopiladi, test to'lov o'chadi, seed ishlamaydi |
| `PAYMENTS_TEST_MODE` | dev'da `true`, prod'da `false` | pulsiz test to'lov |
| `CLICK_SERVICE_ID`, `CLICK_MERCHANT_ID`, `CLICK_SECRET_KEY` | — | Click: uchalasi to'ldirilsa yoqiladi |
| `CLICK_MERCHANT_USER_ID` | — | Click, ixtiyoriy |
| `PAYME_MERCHANT_ID`, `PAYME_KEY` | — | Payme: ikkalasi to'ldirilsa yoqiladi |
| `PAYME_CHECKOUT_URL` | `https://checkout.paycom.uz` | sinov muhiti: `https://test.paycom.uz` |
| `PAYME_IKPU_CODE`, `PAYME_PACKAGE_CODE`, `PAYME_VAT_PERCENT` | —, —, `0` | fiskal chek ma'lumotlari |
| `VITE_API_URL` | `http://localhost:8000` | frontend → backend manzili (bitta domenda: `/`) |

---

## Serverga joylash (Docker)

Kerak bo'ladi:

- VPS server (Ubuntu 22.04+, kamida 1 GB RAM), 80 va 443 portlari ochiq
- Domen: DNS'da `A` yozuvi server IP manziliga qaratilgan
- Serverda Docker va Docker Compose plagini

```bash
git clone https://github.com/Qibraysadosi/OnlineKurs.git
cd OnlineKurs/deploy
cp .env.example .env
nano .env                      # DOMAIN, SITE_URL, SECRET_KEY, Click/Payme kalitlari
docker compose up -d --build
docker compose exec app python -m app.db.create_admin --email admin@domen.uz --name "Ism Familiya"
```

Sayt `https://<domen>` da ochiladi: Caddy HTTPS sertifikatini o'zi oladi va yangilab turadi. `create_admin` parolni ikki marta so'raydi va standart kategoriyalarni qo'shadi. O'qituvchilar saytda oddiy ro'yxatdan o'tadi, so'ng admin ularning rolini "O'qituvchi" ga o'zgartiradi (Admin → Foydalanuvchilar).

- **Yangilash:** `git pull && docker compose up -d --build`
- **Loglar:** `docker compose logs -f app`
- **Ma'lumotlar** `onlinekurs_data` (baza) va `onlinekurs_uploads` (fayllar) volume'larida — konteyner qayta yaratilsa ham saqlanadi.
- **Zaxira nusxa:**
  ```bash
  docker compose exec app python -c "import sqlite3; d = sqlite3.connect('/app/data/backup.db'); sqlite3.connect('/app/data/onlinekurs.db').backup(d); d.close()"
  docker compose cp app:/app/data/backup.db ./backup-$(date +%F).db
  docker compose cp app:/app/uploads ./uploads-$(date +%F)
  ```
- **Domensiz sinov:** `.env` da `DOMAIN=:80` va `SITE_URL=http://SERVER_IP` (faqat sinov uchun: to'lovlar uchun domen va HTTPS kerak).
- **MySQL:** `.env` ga `DATABASE_URL=mysql+pymysql://...` qo'shing (standart — volume ichidagi SQLite).

Production rejimida server:

- `SECRET_KEY` namunaviy yoki 32 belgidan qisqa bo'lsa ishga tushmaydi;
- test to'lovni va `/docs` ni yopadi;
- demo seed'ni rad etadi (`python -m app.db.seed --force` faqat sinov serveri uchun), bazada demo akkauntlar bo'lsa logda ogohlantiradi.

### Docker'siz

1. Frontend: `cd frontend && VITE_API_URL=/ npm run build`
2. `backend/.env`: `ENVIRONMENT=production`, yangi `SECRET_KEY`, `FRONTEND_DIST=../frontend/dist`, `BACKEND_URL` / `FRONTEND_URL` / `CORS_ORIGINS` — sayt manzili, Click/Payme kalitlari
3. `.venv/bin/pip install -r requirements.txt`, so'ng `.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers` ni nginx yoki Caddy orqasida HTTPS bilan ishga tushiring
4. Bazani va `uploads/` papkasini doimiy diskda saqlang; katta videolar uchun `MAX_UPLOAD_MB` va veb-server limitini (nginx `client_max_body_size`) moslang

---

## Loyiha tuzilishi

```
backend/
  app/
    main.py            # FastAPI ilova, middleware, /uploads, qurilgan frontend
    core/              # sozlamalar, xavfsizlik (bcrypt, JWT), dependency'lar
    db/                # engine, sessiya, seed, create_admin
    models/            # SQLAlchemy jadvallar
    schemas/           # Pydantic so'rov/javob modellari
    services/          # biznes mantiq: kirish huquqi, progress, to'lovlar, slug, fayllar
      gateways/        # Click (click.py) va Payme (payme.py) protokollari
    api/routes/        # auth, users, categories, courses, sections, lessons, enrollments,
                       # payments, payment_gateways, reviews, teacher, admin, uploads
  tests/               # pytest
  uploads/             # yuklangan fayllar (seed/ dan tashqari git'da yo'q)
frontend/
  src/
    api/               # axios klient (token refresh) + har bir domen uchun modul
    types/             # API bilan bir xil TypeScript tiplar
    context/           # Auth, Theme, Toast
    components/        # ui/ layout/ course/ guards/
    pages/             # public/ student/ teacher/ admin/
    router.tsx         # lazy yuklanadigan sahifa guruhlari, guardlar
    DESIGN.md          # komponentlar va dizayn tizimi haqida ma'lumotnoma
deploy/                # docker-compose.yml, Caddyfile, .env.example (server uchun)
Dockerfile             # bitta image: React build + FastAPI
```

---

## Testlar va sifat tekshiruvi

```bash
# Backend (requirements-dev.txt o'rnatilgan bo'lsin)
cd backend && .venv/bin/python -m pytest -q

# Frontend
cd frontend
npm run lint
npm run typecheck
npm run build
```
