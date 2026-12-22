# Jatayu – Fraud Intelligence Platform

### AI-Powered Financial Fraud Detection and Intelligence System

**Detect | Analyze | Monitor | Protect**

## Live Demo

[**Visit Jatayu – Fraud Intelligence Platform**](https://jatayu-fraud-intelligence.vercel.app/)

## About the Project

Jatayu is an AI-powered Fraud Intelligence Platform designed to identify, analyze, and manage suspicious financial activities. It provides an interactive environment for fraud monitoring and investigation through intelligent analysis and role-based access.

The platform aims to make fraud monitoring more efficient by bringing relevant information and insights together in a centralized dashboard.

## Key Features

- Fraud detection and suspicious transaction analysis.
- OTP-based authentication.
- Role-based access for Managers and Employees.
- Interactive fraud monitoring dashboard.
- Fraud investigation and activity review.
- Fraud-related intelligence insights.

## Technology Stack

| Component | Technologies |
|---|---|
| Frontend | React.js, Vite |
| Backend | Python, FastAPI |
| API | REST API |
| Frontend Deployment | Vercel |
| Backend Deployment | Render |
| Version Control | Git, GitHub |

## Project Structure

```text
Jatayu-Fraud-Intelligence/
│
└── jatayu/
    ├── frontend/
    │   ├── src/
    │   ├── public/
    │   └── package.json
    │
    ├── backend/
    │   ├── app/
    │   └── requirements.txt
    │
    ├── docs/
    ├── docker-compose.yml
    └── README.md
```

## Installation and Setup

### 1. Clone the Repository

```bash
git clone https://github.com/ShaluPandey-12/Jatayu-Fraud-Intelligence.git
```

### 2. Navigate to the Project Directory

```bash
cd Jatayu-Fraud-Intelligence/jatayu
```

### 3. Backend Setup

```bash
cd backend
python -m venv venv
```

Activate the virtual environment on Windows:

```bash
venv\Scripts\activate
```

Install the required dependencies:

```bash
pip install -r requirements.txt
```

Start the backend server:

```bash
uvicorn app.main:app --reload
```

Backend URL: `http://127.0.0.1:8000`

### 4. Frontend Setup

Open a new terminal:

```bash
cd Jatayu-Fraud-Intelligence/jatayu/frontend
```

Install dependencies:

```bash
npm install
```

Create a `.env` file in the frontend directory:

```env
VITE_API_URL=http://127.0.0.1:8000
```

Start the frontend:

```bash
npm run dev
```

Open the local URL displayed in the terminal.

## Demo Credentials

| Role | Mobile Number |
|---|---|
| Manager | 9000000001 |
| Employee | 9000000002 |
| Employee | 9000000003 |

**Note:** OTP availability depends on the authentication configuration. In demo mode, use the OTP displayed by the application.

## Deployment

The project is deployed using:

- **Frontend:** Vercel
- **Backend:** Render

**Live Application:** [Jatayu – Fraud Intelligence Platform](https://jatayu-fraud-intelligence.vercel.app/)

## Project Objective

To develop an intelligent fraud intelligence platform that supports the identification and monitoring of suspicious financial activities, simplifies investigation workflows, and provides a centralized interface for fraud-related insights.

## Developer

**Shalu Pandey**

- GitHub: [ShaluPandey-12](https://github.com/ShaluPandey-12)
- LinkedIn: [Shalu Pandey](https://www.linkedin.com/in/shalu-pandey-3b68b1307/)

---

*Jatayu – Building Smarter and Safer Financial Intelligence.*
