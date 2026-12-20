# Panduan Deployment 100% Gratis (PaaS Free Tier — Mahasiswa)

Stack deployment gratis tanpa kartu kredit untuk **CV Dhana Putra Mandiri Mini-ERP**:

| Komponen | Layanan Gratis | Peran |
|---|---|---|
| **Database** | **Neon.tech** (Free Tier) | PostgreSQL terkelola (mendukung `btree_gist` & deferred triggers) |
| **Login / IdP** | **Cloud-IAM** (Little Lemur Free) | Managed Keycloak OIDC (HTTPS siap pakai) |
| **Backend API** | **Render** (Free Web Service) | Django REST Framework + Gunicorn + WhiteNoise |
| **Frontend BFF** | **Vercel** (Hobby Free) | Next.js 16 App Router |
| **AI Summary (Opsional)** | **Google AI Studio** (Gemini API Free) | Ringkasan eksekutif AI (otomatis fallback lokal jika key kosong) |

---

## Langkah 1: Deploy Database PostgreSQL (Neon.tech)

1. Daftar gratis di [neon.tech](https://neon.tech) menggunakan akun GitHub.
2. Buat project baru bernama `dhana-putra-db` (pilih region terdekat, mis. Singapore `ap-southeast-1`).
3. Buka **SQL Editor** di Neon dan jalankan satu kali:
   ```sql
   CREATE EXTENSION IF NOT EXISTS btree_gist;
   ```
4. Salin **Connection String** (`postgresql://user:pass@ep-xxxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`) untuk variabel `DATABASE_URL` di Render.

---

## Langkah 2: Deploy Login Keycloak OIDC (Cloud-IAM Free)

1. Daftar gratis di [cloud-iam.com](https://www.cloud-iam.com) dan buat deployment **Little Lemur (Free)**.
2. Setelah instance aktif (HTTPS otomatis, mis. `https://<cluster>.cloud-iam.com/auth`), masuk ke **Keycloak Admin Console**.
3. Buat Realm `dhana-putra` dengan **Import** file `keycloak/realm-dhana-putra.json` (atau buat manual):
   - Client `dhana-putra-api` (Resource Server) + client roles: `direktur`, `admin`, `gudang`, `stakeholder`.
   - Client `dhana-putra-web` (Confidential Client, PKCE S256) dengan:
     - **Valid Redirect URIs**: `https://<domain-vercel-anda>.vercel.app/api/auth/callback`
     - **Web Origins**: `https://<domain-vercel-anda>.vercel.app`
4. Buat 4 akun pengguna produksi di Keycloak (`direktur`, `admin`, `gudang`, `stakeholder`) dan assign client role masing-masing dari `dhana-putra-api`.
5. Catat **Issuer URL**: `https://<cluster>.cloud-iam.com/auth/realms/dhana-putra` (cek endpoint `/.well-known/openid-configuration` di browser harus mengembalikan JSON).

---

## Langkah 3: Deploy Backend Django (Render Free)

1. Push branch `main` (yang sudah memuat `render.yaml`, `build.sh`, dan `requirements.txt`) ke GitHub.
2. Daftar/login di [render.com](https://render.com) → **New +** → **Blueprint** (atau **Web Service**), hubungkan ke repositori `dhana-putra-backend`.
3. Isi **Environment Variables** berikut di Render Dashboard:
   - `APP_ENV` = `production`
   - `DEBUG` = `False`
   - `SECRET_KEY` = *(acak panjang 50+ karakter)*
   - `DATABASE_URL` = *(Connection String dari Neon Langkah 1)*
   - `ALLOWED_HOSTS` = `<nama-app-anda>.onrender.com`
   - `CORS_ALLOWED_ORIGINS` = `https://<domain-vercel-anda>.vercel.app`
   - `CSRF_TRUSTED_ORIGINS` = `https://<nama-app-anda>.onrender.com,https://<domain-vercel-anda>.vercel.app`
   - `OIDC_ISSUER` = `https://<cluster>.cloud-iam.com/auth/realms/dhana-putra`
   - `OIDC_API_AUDIENCE` = `dhana-putra-api`
   - `OIDC_ROLE_CLAIM_PATHS` = `resource_access.dhana-putra-api.roles`
   - `OIDC_ALLOWED_CLIENT_IDS` = `dhana-putra-web,dhana-putra-api`
   - `GEMINI_API_KEY` = *(opsional, gratis dari aistudio.google.com)*
4. Deploy! Script `build.sh` otomatis menjalankan `migrate`, `collectstatic`, dan `seed_initial_data`.
5. Cek kesehatan backend di `https://<nama-app-anda>.onrender.com/api/health/` (harus mengembalikan `{"status": "healthy"}`).
6. Untuk mengisi **data master final**, jalankan sekali melalui Render Shell (atau dari lokal dengan `DATABASE_URL` diarahkan ke Neon):
   ```bash
   python manage.py seed_final_data
   ```

> **Tips anti-sleep saat sidang/demo:** Render Free menidurkan server jika idle > 15 menit. Daftarkan URL `https://<nama-app-anda>.onrender.com/api/health/` ke **UptimeRobot** atau **cron-job.org** (gratis, ping setiap 10 menit) agar backend selalu siap instan saat presentasi.

---

## Langkah 4: Sambungkan Frontend Next.js (Vercel Free)

Di Vercel Environment Variables, arahkan:
- `BACKEND_API_URL` = `https://<nama-app-anda>.onrender.com`
- `APP_BASE_URL` = `https://<domain-vercel-anda>.vercel.app`
- `OIDC_ISSUER` = `https://<cluster>.cloud-iam.com/auth/realms/dhana-putra`
- `OIDC_CLIENT_ID` = `dhana-putra-web`
- `OIDC_CLIENT_SECRET` = *(dari tab Credentials client `dhana-putra-web` di Cloud-IAM)*
