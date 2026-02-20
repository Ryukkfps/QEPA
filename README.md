# Question Extractor – Python Desktop App

A native Python desktop application that extracts multiple-choice questions (MCQs) from Adobe InDesign `.idml` files using the **Mistral AI API** and stores them in a **MySQL** database.

Built with **CustomTkinter** for a modern, dark-themed UI.

---

## Features

| Feature | Details |
|---------|---------|
| 📤 **IDML Parsing** | Opens `.idml` ZIP archives and extracts text from all `Stories/*.xml` files |
| 🤖 **AI Extraction** | Sends text chunks to Mistral AI to extract MCQs in structured JSON |
| 🗄️ **MySQL Storage** | Saves extracted questions; creates the table automatically if missing |
| 🔍 **Duplicate Detection** | Two modes: fast text-similarity (difflib) or AI-powered semantic grouping |
| 🎨 **Rich GUI** | Dark-mode sidebar UI with progress logs, scrollable question table, and settings panel |

---

## Folder Structure

```
python_app/
├── app.py            ← Main GUI entry point
├── idml_parser.py    ← IDML ZIP/XML parsing
├── ai_extractor.py   ← Mistral API calls, chunking, dedup, duplicate detection
├── db_handler.py     ← MySQL connection & CRUD
├── requirements.txt  ← Python dependencies
├── .env              ← API key & DB credentials (do not commit)
└── README.md         ← This file
```

---

## Setup

### 1. Prerequisites

- Python 3.11 or newer
- MySQL server running locally (or remote)
- A Mistral AI API key → [get one here](https://console.mistral.ai/)

### 2. Install dependencies

```bash
cd python_app
pip install -r requirements.txt
```

### 3. Configure `.env`

Edit `python_app/.env`:

```env
MISTRAL_API_KEY=your_key_here

DB_HOST=localhost
DB_USER=root
DB_PASSWORD=your_password
DB_NAME=questionsdb

SIMILARITY_THRESHOLD=75
```

You can also edit all settings inside the app via the **Settings** tab.

### 4. Run

```bash
python app.py
```

---

## Usage

### Upload Tab
1. Click **Browse File** and select an `.idml` file.
2. Click **Extract & Save** — the app parses the file, calls Mistral AI for each text chunk, deduplicates the results, and saves to MySQL.
3. Watch the real-time log and progress bar.

### View Questions Tab
- All saved questions are loaded in a scrollable table.
- Use the **search bar** to filter by question text.
- **Find Duplicates** toolbar:
  - 🔤 **Text Match** — compares all pairs locally using `difflib`; highlights similar rows in amber grouped by colour.
  - 🤖 **AI Mode** — sends questions to Mistral for semantic grouping; each group gets a distinct colour.
  - **Group badge** appears on each highlighted row; click a row to jump to its duplicate partner.
  - ✕ **Clear** resets all highlights.
- **Similarity Threshold** (50–95%) is adjustable in Settings.

### Settings Tab
- Update DB host/user/password/database and Mistral API key.
- **Test Connection** verifies the DB config before saving.
- All values are written back to `.env`.

---

## Database Schema

The app auto-creates this table on first use:

```sql
CREATE TABLE IF NOT EXISTS questions (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    question   TEXT NOT NULL,
    option_a   TEXT,
    option_b   TEXT,
    option_c   TEXT,
    option_d   TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## Dependencies

| Package | Purpose |
|---------|---------|
| `customtkinter` | Modern dark-theme GUI |
| `Pillow` | Image support for CTk |
| `mysql-connector-python` | MySQL driver |
| `requests` | Mistral API HTTP calls |
| `python-dotenv` | `.env` file management |
| `thefuzz` + `python-Levenshtein` | Fast string similarity (used optionally) |
| `lxml` | Fast XML parsing backup |
