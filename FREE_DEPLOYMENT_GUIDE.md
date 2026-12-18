# FREE DEPLOYMENT GUIDE — AI ALGO TRADING PRO (PAPER / SANDBOX ONLY)

> **Safety Notice:** Deploying this app to a free host runs **`PAPER TRADING` / `UPSTOX SANDBOX`** ONLY. `LIVE_TRADING_ENABLED` is locked to **`false`**. Do **not** deploy with real-money execution enabled — especially before completing all 10 mandatory release gates and SEBI/broker static-IP requirements.

## Best Free Hosting Options

| Layer | Best Free Platform | Limits / Notes |
| --- | --- | --- |
| **Backend API (FastAPI)** | **Render Free Web Service** (via `render.yaml`) | Sleeps after ~15 min idle; ephemeral disk on free tier (use free PostgreSQL / Neon / Supabase for persistent ledger). |
| **Frontend Dashboard (React)** | **Vercel** or **Cloudflare Pages** | Free SSL + global CDN. Build command: `npm run build`, Output dir: `dist` (Root: `frontend`). |
| **Always-On Paper Bot (Recommended)** | **Local Windows PC** (`.\scripts\start_windows.ps1`) | Zero cold starts, persistent SQLite DB, free. Best during `09:15–15:30 IST` market hours. |
| **Free VM with Static IP** | **Oracle Cloud Always Free** (optional) | Static public IP useful later if broker requires IP whitelisting. |

## Deploy in 3 Steps (Render Backend + Vercel Frontend)

1. Push this repo to your **private** GitHub repository (make sure `.env` and `data/*.db` stay ignored by `.gitignore`!).
2. **Backend (Render):**
   - Sign in at https://render.com → **New** → **Blueprint** → select your repo (reads `render.yaml`).
   - Add `UPSTOX_SANDBOX_ACCESS_TOKEN` (optional, free from Upstox Developer Console) in Render **Environment** settings.
   - Copy your deployed backend URL (e.g., `https://ai-algo-trading-pro-api.onrender.com`).
3. **Frontend (Vercel / Cloudflare Pages):**
   - Import the same repo with **Root Directory:** `frontend`, **Build:** `npm run build`, **Output:** `dist`.
   - Configure API/WebSocket proxy rewrite or env URL to point to your Render backend URL, and add your Vercel domain to `CORS_ORIGINS` in Render.

## Connecting Free Live Market Data (Paper Testing Only)

- **Angel One SmartAPI** (free `₹0` API) or **Upstox API** (free standard tier) can provide authorized live market quotes during **`09:15–15:30 IST`**.
- **Do NOT** deploy real-money orders on free dynamic-IP hosts — exchanges/brokers enforce strict compliance (including static IP whitelisting where applicable).
