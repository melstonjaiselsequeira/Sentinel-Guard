# 🛡️ Sentinel Guard

[CYBER SECURITY ] Project by Societe Generele Hackathon

**Sentinel Guard** is a full-stack Insider Threat & Data Access Monitoring platform. It ingests user access logs, applies rule-based and ML-powered anomaly detection (Isolation Forest), computes per-user behavioral baselines, and surfaces actionable security alerts through a modern React dashboard.

---

## 🎯 Why This Project Is Needed

Traditional security tools (firewalls, IDS/IPS, and perimeter defenses) focus on keeping **external attackers** out—but some of the most damaging data breaches come from **inside the organization**:

- **Authorized access abuse**: Employees, contractors, or compromised internal accounts already have valid credentials, so standard login checks don't flag them.
- **Silent data exfiltration**: Bulk exports of sensitive customer, HR, or financial records to USB drives or personal email accounts often blend into thousands of normal daily queries.
- **Alert fatigue in SOC teams**: Raw audit logs lack behavioral context (what is normal for *this* specific employee?), leaving analysts overwhelmed with false positives and slow manual investigations.

Sentinel Guard bridges this gap by combining **deterministic security rules** with **per-user behavioral analytics and machine learning** so SOC teams can spot genuine insider threats in seconds.

---

## 💡 What It Is Useful For

- **Banking & Financial Services Security**: Monitoring access to high-sensitivity assets like customer vaults, general ledger/ERP databases, and HR systems.
- **Data Loss Prevention (DLP) & Exfiltration Detection**: Catching unusual bulk exports (`>10k` rows), off-hours database queries, USB transfers, and external email destinations.
- **Privilege & Cross-Department Abuse Monitoring**: Detecting when a user accesses data assets outside their approved systems or belonging to another department.
- **SOC Triage & Forensic Reporting**: Giving analysts a centralized Alert Center, per-incident behavioral comparison, auto-generated investigation narratives, status workflows (`Open`, `Under Investigation`, `Escalated`, `Resolved`, `False Positive`), and one-click **PDF Incident Reports** for compliance and auditing.

---

## ⚙️ How It Works

Sentinel Guard runs a 5-stage threat detection pipeline on every ingested access log:

1. **Data Ingestion & Normalization**
   - Ingests employee directory profiles (`user_profiles.csv`) and access audit logs (`data_access_logs.csv`) via CSV upload or the built-in sample dataset.
   - Normalizes timestamps to ISO-8601 and maps raw system/resource names to standardized enterprise data assets.
2. **Per-User Behavioral Baseline Profiling**
   - Learns each employee's normal operating pattern from historical logs: typical access hours, average daily query frequency, average/standard-deviation row counts, common data assets, and usual destinations.
3. **Hybrid Threat Detection Engine**
   - **Rule-Based Engine (40% weight)**: Checks 8 weighted security rules—*Off-hours Access*, *Restricted Data Access*, *Bulk Export (>10k rows)*, *External Email Destination*, *USB Destination*, *Non-Approved Asset Access*, *Cross-Department Access*, and *First-Time Sensitive Access*.
   - **Statistical & ML Anomaly Engine (40% weight)**: Computes per-user Z-scores, extreme volume spikes (`>5×` baseline), access-time offset deviations, and runs a **Pure-Python Isolation Forest** across multi-dimensional features (`hour`, `rowcount`, `sensitivity`, `query_type`).
   - **Data Sensitivity Factor (20% weight)**: Weights events by target asset classification (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`).
4. **Risk Scoring & Severity Classification**
   - Combines all signals into a **0–100 Risk Score** mapped to `LOW` (0–25), `MEDIUM` (26–50), `HIGH` (51–75), and `CRITICAL` (76–100).
5. **Explainable Investigation & Remediation**
   - Generates a plain-English **AI Investigation Narrative** explaining *why* the event is suspicious relative to the user's baseline, surfaces it on the **Executive Dashboard** and **Alert Center**, lets analysts take containment actions, and exports formatted **PDF Incident Reports**.

---

## 🏗️ System Architecture

```mermaid
flowchart TD
    A["CSV Upload / Sample Dataset<br/>(Access Logs + User Profiles)"] --> B["Flask REST API<br/>(backend/app.py)"]

    subgraph Engine["Detection & Analytics Pipeline (backend/detection_engine.py)"]
        C["Timestamp Normalization &<br/>Asset Mapping"]
        D["Per-User Behavioral<br/>Baseline Profiler"]
        E["Rule-Based Engine<br/>(8 Weighted Security Rules - 40%)"]
        F["Statistical & ML Engine<br/>(Z-Score + Isolation Forest - 40%)"]
        G["Data Sensitivity Weighting<br/>(LOW / MED / HIGH / CRIT - 20%)"]
        H["Risk Scoring (0-100) &<br/>AI Narrative Generator"]

        C --> D
        D --> E
        D --> F
        D --> G
        E --> H
        F --> H
        G --> H
    end

    B --> C
    H --> I[("SQLite Database<br/>(users, access_logs, user_baselines)")]

    I --> B
    B --> J["PDF Incident Report Generator<br/>(ReportLab -> In-Memory Stream)"]
    B --> K["React + Vite + Tailwind UI<br/>(Dashboard, Alert Center, Investigation)"]
```

---

## 📁 Project Structure

```
sentinel-guard/
├── api/
│   └── index.py              # Vercel Python serverless entry point
├── backend/                  # Python Flask API
│   ├── app.py                # Main Flask application, API routes & static serving
│   ├── database.py           # SQLite database setup & queries
│   ├── detection_engine.py   # Rule engine + Pure-Python Isolation Forest ML model
│   ├── import_dataset.py     # Sample data import logic
│   ├── report_generator.py   # PDF incident report generator (ReportLab)
│   ├── requirements.txt      # Python dependencies
│   └── sentinel_guard.db     # SQLite database (auto-created)
├── frontend/                 # React + Vite frontend
│   ├── src/
│   │   ├── views/
│   │   │   ├── Dashboard.jsx       # Main analytics dashboard
│   │   │   ├── Alerts.jsx          # Alert list & filtering
│   │   │   └── Investigation.jsx   # Per-alert deep-dive view
│   │   ├── components/             # Reusable UI components
│   │   └── config.js               # Environment-aware API base URL
│   ├── package.json
│   └── vite.config.js
├── sample_data/              # Sample CSV files for quick demo
│   ├── data_access_logs.csv  # Sample access log events
│   └── user_profiles.csv     # Sample user profiles
├── Dockerfile                # Multi-stage Docker build (Node + Python) for Render
├── render.yaml               # Render single-service Blueprint config
└── vercel.json               # Vercel full-stack routing config
```

---

## ✅ Prerequisites

| Requirement | Version |
|---|---|
| **Python** | 3.9 or higher |
| **Node.js** | 18 or higher |
| **npm** | 8 or higher |

---

## 🚀 Running the Application

The application has two parts that must run simultaneously: the **Backend API** and the **Frontend Dev Server**.

### Step 1 — Set Up & Start the Backend

Open a terminal and run the following commands:

```powershell
# Navigate to the backend directory
cd e:\Project\sentinel-guard\backend

# Create a virtual environment (only needed once)
python -m venv venv

# Activate the virtual environment
.\venv\Scripts\Activate

# Install dependencies (only needed once)
pip install -r requirements.txt

# Start the Flask API server
python app.py
```

The backend will start at **http://localhost:5000**

> 💡 The SQLite database (`sentinel_guard.db`) is created automatically on first run. No separate database setup is needed.

---

### Step 2 — Set Up & Start the Frontend

Open a **second** terminal and run:

```powershell
# Navigate to the frontend directory
cd e:\Project\sentinel-guard\frontend

# Install Node dependencies (only needed once)
npm install

# Start the Vite development server
npm run dev
```

The frontend will start at **http://localhost:5173**

Open **http://localhost:5173** in your browser to use the application.

---

## 🗄️ Loading Sample Data

The application ships with sample data to get you started immediately.

**Option A — Via the UI (Recommended)**

1. Open the dashboard at **http://localhost:5173**
2. Click the **"Dataset Management"** button in the top-right corner
3. Click **"Import Sample Dataset"** — this loads all sample CSVs automatically

**Option B — Via the API directly**

```powershell
curl -X POST http://localhost:5000/api/import-dataset
```

---

## 📊 Features

| Feature | Description |
|---|---|
| **Dashboard** | Real-time risk trend charts, severity distribution, top risky users, department heatmap |
| **Alerts View** | Filterable alert list by severity, department, user, and date range |
| **Investigation** | Per-alert deep-dive with user profile, behavioral baseline, rules violated, and AI narrative |
| **PDF Reports** | Download per-incident PDF reports directly from the Investigation view |
| **Log Ingestion** | Upload custom CSV access logs via the Dataset Management modal |
| **Profile Ingestion** | Upload user profile CSVs to register known users and their baselines |
| **Refresh Analysis** | Re-run the full ML pipeline (retrain Isolation Forest + recompute all risk scores) |

---

## 📡 Backend API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/ingest/logs` | Upload a CSV of access logs |
| `POST` | `/api/ingest/profiles` | Upload a CSV of user profiles |
| `POST` | `/api/import-dataset` | Import the built-in sample dataset |
| `POST` | `/api/refresh-analysis` | Recompute all baselines and risk scores |
| `GET` | `/api/dashboard/summary` | Get headline KPI counts |
| `GET` | `/api/dashboard/charts` | Get all chart data for the dashboard |
| `GET` | `/api/alerts` | List alerts (supports filtering via query params) |
| `GET` | `/api/alerts/:id` | Get full detail for a single alert |
| `POST` | `/api/alerts/:id/action` | Update alert status (escalate, investigate, close) |
| `GET` | `/api/alerts/:id/pdf` | Download PDF incident report |

---

## 📋 CSV Format Reference

### Access Logs (`data_access_logs.csv`)

| Column | Type | Example |
|---|---|---|
| `timestamp` | string | `2024-01-15 09:32:00` |
| `user_id` | string | `U001` |
| `username` | string | `john.doe` |
| `department` | string | `Finance` |
| `data_asset` | string | `customer_records` |
| `data_sensitivity` | string | `HIGH` |
| `query_type` | string | `SELECT` |
| `rowcount` | integer | `1500` |
| `access_method` | string | `direct_db` |
| `destination` | string | `internal` |

### User Profiles (`user_profiles.csv`)

| Column | Type | Example |
|---|---|---|
| `user_id` | string | `U001` |
| `username` | string | `john.doe` |
| `department` | string | `Finance` |
| `role` | string | `Analyst` |
| `tenure_months` | integer | `24` |
| `approved_data_assets` | JSON array | `["customer_records","sales_data"]` |
| `typical_access_hours` | JSON array | `[9,10,11,14,15,16]` |
| `avg_queries_per_day` | float | `12.5` |
| `avg_rowcount_per_query` | float | `200.0` |

---

## 🔧 Tech Stack

**Backend**
- [Flask](https://flask.palletsprojects.com/) — Python web framework
- [Flask-CORS](https://flask-cors.readthedocs.io/) — Cross-origin resource sharing
- Pure-Python Isolation Forest & Statistical Engine — Lightweight anomaly detection (serverless-ready, zero heavy ML binary bloat)
- [ReportLab](https://www.reportlab.com/) — PDF incident report generation
- SQLite — Embedded database (auto-copied to `/tmp` on Vercel serverless)

**Frontend**
- [React 19](https://react.dev/) — UI framework
- [Vite](https://vite.dev/) — Build tool & dev server
- [Tailwind CSS v4](https://tailwindcss.com/) — Utility-first CSS
- [Recharts](https://recharts.org/) — Chart library
- [Lucide React](https://lucide.dev/) — Icon library

---

## ☁️ Deploying to Render (Recommended — Frontend + Backend in One Service)

Sentinel Guard includes a 2-stage `Dockerfile` and `render.yaml` that build the React frontend and serve both the UI and Flask API from a **single Render Web Service** on one URL.

1. **Push your repository to GitHub:**
   ```powershell
   git add .
   git commit -m "Add single-service Render Docker deployment"
   git push origin main
   ```
2. **Deploy on Render:**
   - Go to [dashboard.render.com](https://dashboard.render.com) and sign in with GitHub.
   - Click **New + → Web Service** (or **New + → Blueprint** to auto-read `render.yaml`).
   - Select your `Sentinel-Guard` repository.
   - Set **Runtime / Language** to **Docker** (auto-detected from `Dockerfile`).
   - Leave **Root Directory** blank and **Instance Type** on **Free**.
   - Click **Create Web Service**.
3. **Verify:**
   - Open `https://<your-service>.onrender.com/api/health` → `{"status": "ok"}`.
   - Open `https://<your-service>.onrender.com` → dashboard loads with sample data automatically.

> [!NOTE]
> Render's free tier spins down after 15 minutes of inactivity, so the first request after idle takes ~30–50 seconds to wake up.

---

## ☁️ Deploying to Vercel (Frontend + Backend Together)

Sentinel Guard is pre-configured to deploy **both the React frontend and the Python Flask API** in a single Vercel project using `vercel.json` and `api/index.py`.

### Option 1 — Create a New Deployment via Vercel Dashboard (GitHub)

1. **Push your repository to GitHub:**
   ```powershell
   git add .
   git commit -m "Configure full-stack Vercel deployment"
   git push origin main
   ```
2. **Create a new Vercel project:**
   - Go to [vercel.com/new](https://vercel.com/new) and sign in with GitHub.
   - Click **Import** next to your `Sentinel-Guard` repository.
3. **Configure the project settings (on the Configure Project screen):**
   - **Project Name**: Choose any name you like (e.g., `sentinel-guard`).
   - **Framework Preset**: Select **Other** (so `vercel.json` controls both the Vite frontend build and the Python Flask API).
   - **Root Directory**: Keep as **`./`** (the repository root — do **not** change it to `frontend`).
   - **Build and Output Settings**: Leave untouched — `vercel.json` automatically sets:
     - Build Command: `cd frontend && npm install && npm run build`
     - Output Directory: `frontend/dist`
     - API Rewrite: `/api/*` → `/api/index.py` (Flask)
   - **Environment Variables**: None required (the frontend automatically uses same-origin `/api/...` in production).
4. **Click `Deploy`:**
   - Vercel will build the React frontend and deploy the Python Flask serverless API together.

### Option 2 — Create a New Deployment via Vercel CLI

```powershell
# From the repository root
npx vercel login
npx vercel --prod
```
When prompted:
- **Set up and deploy?** → `Y`
- **Link to existing project?** → `N` (creates a brand-new project)
- **In which directory is your code located?** → `./`
- **Want to modify these settings?** → `N` (uses `vercel.json`)

### Verify Your Deployment

1. Open `https://<your-app>.vercel.app/api/health` — it should return:
   ```json
   {"status": "ok"}
   ```
2. Open `https://<your-app>.vercel.app` — the top bar should display **`STATUS: SYSTEM ONLINE`** with all dashboard charts, alerts, investigation details, and PDF exports working.

> [!NOTE]
> On Vercel's serverless runtime, the SQLite database is automatically copied to `/tmp/sentinel_guard.db` (or auto-seeded from `sample_data/` on cold start). Changes made via CSV upload or alert status updates persist while the serverless instance is warm and reset on a cold start. For permanent cloud persistence across cold starts, swap SQLite for a hosted database (e.g., PostgreSQL / Neon / Supabase / Turso).

---

## 🛠️ Troubleshooting

**`ModuleNotFoundError` when starting the backend**
> Make sure your virtual environment is activated: `.\venv\Scripts\Activate`

**Backend starts but frontend shows no data**
> Confirm the Flask server is running on port 5000 and CORS is not being blocked. Check the browser console for network errors.

**`npm install` fails**
> Ensure you are using Node.js 18+. Run `node -v` to check.

**Database appears empty on startup**
> Use the **"Import Sample Dataset"** button in the UI or call `POST /api/import-dataset` to seed the database.
