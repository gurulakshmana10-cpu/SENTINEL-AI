# SENTINEL AI

**AI-Powered Website Monitoring and Self-Healing System with Voice Assistant**

SENTINEL AI is a full-stack website monitoring, incident diagnosis, developer-approved self-healing, and voice-assisted operations platform built with Python, Flask, SQLite, Bootstrap 5, Chart.js, Browser Web Speech API, and **Adaption Labs** (`qwen3.5-397b`).

---

## Features

- **Continuous Background Monitoring**: Periodic HTTP health checks per website with response-time tracking, HTTP 500/502/503 detection, connection/DNS/timeout failure detection, and SSRF protection.
- **Automatic Incident Management & Deduplication**: Creates incidents automatically on failures, prevents duplicate incidents for continuous downtime, and opens new incidents if a recovered site fails again.
- **Adaption Labs AI Diagnosis (`qwen3.5-397b`)**: Sends incident diagnostics to the official `adaption` Python SDK (`client.responses.create`) for structured root cause, explanation, recommended recovery, reason, severity, and verification steps.
- **Sentinel Assistant (Voice & Text)**: Interactive chat and voice assistant using Browser Speech Recognition (STT), Browser Speech Synthesis (TTS), and Adaption AI backed by live SQLite telemetry.
- **Automatic Spoken Alerts**: Announces meaningful failure and recovery state transitions using Web Speech Synthesis with mute, stop speaking, and duplicate-suppression controls.
- **Mandatory Developer Approval & Controlled Self-Healing**: No recovery action executes without explicit UI approval (`APPROVE RECOVERY`). Automated recovery is strictly restricted to the authorized local demo service, followed by automatic fresh HTTP verification.
- **Real-Time SaaS Dashboard & Audit History**: 6 live KPI cards, 4 Chart.js visualizations, notification dropdown with unread badge, full searchable/filterable incident history, and system settings.

---

## Technology Stack

- **Backend**: Python 3.10+, Flask 3.1, Requests, SQLite, python-dotenv
- **AI**: Adaption Labs Python SDK (`adaption>=0.16.0`), Model `qwen3.5-397b`
- **Frontend**: HTML5, CSS3, JavaScript, Bootstrap 5, Bootstrap Icons, Chart.js, Browser SpeechRecognition & SpeechSynthesis
- **Testing**: Pytest

---

## Project Structure

```text
SENTINEL-AI/
├── app/
│   ├── __init__.py
│   ├── ai_analyzer.py
│   ├── config.py
│   ├── database.py
│   ├── monitoring.py
│   ├── notifications.py
│   ├── recovery.py
│   ├── routes.py
│   └── voice_assistant.py
├── demo_app/
│   ├── __init__.py
│   └── server.py
├── instance/
├── static/
│   ├── css/style.css
│   ├── images/
│   └── js/
│       ├── dashboard.js
│       ├── incidents.js
│       ├── monitoring.js
│       ├── notifications.js
│       └── voice.js
├── templates/
│   ├── ai_analysis.html
│   ├── assistant.html
│   ├── base.html
│   ├── dashboard.html
│   ├── history.html
│   ├── incidents.html
│   ├── monitoring.html
│   ├── recovery.html
│   └── settings.html
├── tests/
│   ├── conftest.py
│   ├── test_ai.py
│   ├── test_incidents.py
│   ├── test_monitoring.py
│   └── test_recovery.py
├── .env.example
├── .gitignore
├── config.py
├── README.md
├── requirements.txt
└── run.py
```

---

## Windows Installation & Setup

### 1. Verify Python Installation
Open PowerShell inside the `SENTINEL-AI` directory:
```powershell
python --version
```
*(Python 3.10 or newer is recommended.)*

### 2. Create and Activate a Virtual Environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
If PowerShell blocks script execution, run:
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

### 3. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 4. Configure Environment Variables & Adaption API Key
Copy `.env.example` to `.env`:
```powershell
Copy-Item .env.example .env
```
Open `.env` and set your **Adaption Labs** API key (from Adaption platform **Settings > API keys**) and a strong `FLASK_SECRET_KEY`:
```env
ADAPTION_API_KEY=pt_live_your_actual_adaption_key_here
FLASK_SECRET_KEY=replace_with_a_long_random_secret
ADAPTION_MODEL=qwen3.5-397b
DEMO_SERVICE_URL=http://127.0.0.1:5050
DEMO_RECOVERY_TOKEN=sentinel_demo_recovery_token
```
Never commit `.env` or share your `ADAPTION_API_KEY`.

### 5. Database Initialization
The SQLite database (`instance/sentinel.db`) and all 10 tables are created automatically on first startup.

---

## Running SENTINEL AI & Local Demo Service

Use **two PowerShell terminals** (with `.venv` activated in each):

### Terminal 1 — Start the Local Demo Application
```powershell
.\.venv\Scripts\python.exe demo_app\server.py
```
The demo service runs on `http://127.0.0.1:5050`.

### Terminal 2 — Start SENTINEL AI
```powershell
.\.venv\Scripts\python.exe run.py
```
Open your browser and go to:
`http://127.0.0.1:5000`

---

## End-to-End Failure & Self-Healing Demonstration

1. Start both `demo_app\server.py` and `run.py`.
2. Open `http://127.0.0.1:5000` in Google Chrome or Microsoft Edge (recommended for Web Speech API voice input/output).
3. On the **Overview** dashboard, click **Register Demo Site** (or add `http://127.0.0.1:5050` on **Website Monitoring**). Confirm its status is **Healthy** (HTTP 200).
4. Click **Trigger HTTP 503 Failure** on the Overview demo bar.
5. Sentinel AI detects the outage, creates an incident, sends diagnostics to Adaption AI (`qwen3.5-397b`), adds dashboard notifications, and announces the failure via spoken alert (if voice alerts are enabled).
6. Open **Voice Assistant**, click the microphone button (or type) and ask: *"Why is my website down?"* — Adaption AI responds using live incident data.
7. Open **Recovery Management**, review the incident details and AI root cause, then click **APPROVE RECOVERY**.
8. Sentinel AI executes the authorized local demo recovery endpoint, performs a fresh HTTP verification check, updates the website back to **Healthy**, displays **Recovery Successful**, and announces the result.

---

## Running Automated Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Common Errors & Solutions

- **`ADAPTION_API_KEY is not configured`**: Ensure `.env` exists in the project root with a valid `ADAPTION_API_KEY`, then restart `run.py`. Use **Settings > Test Connectivity** to verify.
- **Voice input microphone disabled**: Browser `SpeechRecognition` is supported in Chrome and Edge over `http://127.0.0.1` or `https://`. Grant microphone permission when clicking the microphone button. Text chat works in all browsers.
- **Demo service unreachable**: Ensure `demo_app\server.py` is running in a separate terminal on port `5050`.
- **Private/internal URL rejected**: SSRF protection blocks private, loopback, and metadata IPs except the explicitly configured `DEMO_SERVICE_URL`.
