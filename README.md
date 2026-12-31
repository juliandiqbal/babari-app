# babari

Aplikasi untuk UMKM yang menjaga margin dan arus kas toko: memantau harga modal, menandai menu yang untungnya tipis atau stoknya mandek, lalu mengusulkan harga baru dan promo bundling. Perubahan harga baru dijalankan setelah pemilik toko menyetujuinya.

- **Frontend:** React, Vite, Tailwind (`frontend/`)
- **Backend:** FastAPI, SQLAlchemy (`backend/`)
- **AI:** Gemini. Tanpa kunci Gemini, aplikasi memakai perhitungan biasa.
- **Notifikasi:** Telegram Bot (opsional)

Akun demo: `demo@babari.id` / `demo123`

## Menjalankan di komputer sendiri

**Windows:** klik dua kali `jalankan-windows.bat`. File ini memasang yang dibutuhkan, lalu membuka http://localhost:5173.

**Cara manual** (butuh Python 3.12 dan Node.js 22):

```bash
# Terminal 1: backend
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env
uvicorn main:app --reload

# Terminal 2: frontend
cd frontend
npm install
npm run dev
```

Buka http://localhost:5173.

## Memasang online (gratis)

Aplikasi berjalan di [Render](https://render.com) dan datanya disimpan di [Neon](https://neon.com). Frontend dan backend memakai satu alamat yang sama.

1. Daftar di [Neon](https://neon.com), buat project baru, lalu salin *connection string*-nya (diawali `postgresql://`). Ini berisi password database, jadi jangan dibagikan.
2. Daftar di [Render](https://render.com) memakai akun GitHub yang memiliki repo ini.
3. Di Render, pilih **New > Blueprint**, lalu pilih repo `babari-app`.
4. Saat diminta `DATABASE_URL`, tempel connection string dari Neon, lalu jalankan.
5. Tunggu sampai statusnya **Live**, lalu buka alamat `onrender.com` yang muncul.

Untuk menyalakan AI dan Telegram, tambahkan `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN`, dan `TELEGRAM_CHAT_ID` di menu **Environment** pada Render. Jangan menulis kunci di dalam kode.

Batasan paket gratis:

- Server Render tidur setelah 15 menit tanpa pengunjung dan butuh sekitar 1 menit untuk bangun. Buka alamatnya beberapa menit sebelum presentasi.
- Tanpa `DATABASE_URL`, data hilang setiap kali server tidur atau dimulai ulang.

Reset password lewat email belum tersedia di versi online.

## Pengujian

```bash
pip install -r backend/requirements-dev.txt
pytest backend/tests
```

`scripts/smoke_check.py` menguji alur utama pada backend yang sedang berjalan.
