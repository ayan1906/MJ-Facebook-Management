# AI Page Manager

AI-powered Facebook Page Management SaaS platform where business owners can connect their Facebook pages, automate comments and messages, manage orders, and subscribe to paid plans with usage limits.

## Project Structure

```text
ai-page-manager/
├── frontend/    # React + Vite + JavaScript + Tailwind CSS
├── backend/     # Python + FastAPI + SQLAlchemy + Pydantic
├── docs/        # Architecture and setup documentation
├── .gitignore
└── README.md
```

## Prerequisites

- Node.js (v18+ recommended; tested on v24.19.0)
- npm
- Python (3.11+ recommended; tested on 3.14.7)

## Backend Setup

```bash
cd backend
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
# Or macOS/Linux: source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Health check: `GET http://localhost:8000/health`
API docs: `http://localhost:8000/docs`

## Frontend Setup

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Frontend dev server: `http://localhost:5173`

## Architecture Principles

- React handles frontend UI only.
- Python FastAPI handles all business logic.
- Supabase provides PostgreSQL and managed services.
- Database credentials are never exposed to the frontend.
- Workspace-based multi-tenant architecture.
