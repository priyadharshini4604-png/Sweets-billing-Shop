# MithaiPro Luxury Edition

A polished Flask-based Sweet Shop management system with a premium "Modern Indian Luxury" interface for billing, dashboard analytics, inventory, expiry tracking, bulk orders, and customer credit.

## What's Improved

- Premium saffron-charcoal-cream visual refresh across the app
- Responsive CSS Grid billing tiles that work better on desktop and tablet widths
- Stronger keyboard focus states for accessibility
- Smoother micro-interactions for product tiles and bill items
- Circular freshness visuals for the wastage heatmap
- Cleaner 58mm thermal receipt styling for print output
- Billing interaction cleanup for the weight picker flow

## Project Files

- `app.py` - Flask backend API
- `index.html` - frontend application UI
- `schema.sql` - SQLite schema
- `sweetshop.db` - sample database
- `requirements.txt` - Python dependencies
- `run_server.bat` - simple Windows launcher

## Quick Start

### 1. Create and activate a virtual environment

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

### 2. Install dependencies

```powershell
pip install -r requirements.txt
```

### 3. Start the Flask server

```powershell
python app.py
```

### 4. Open the app

Open:

```text
http://localhost:5000
```

## Windows Shortcut

You can also double-click:

```text
run_server.bat
```

That starts the Flask backend in a new terminal window.

## Notes

- If the app shows an offline banner, the backend is not running.
- Sample data can be loaded from the app using the seed button.
- The included SQLite database is already bundled for quick testing.

## Suggested Next Enhancements

- Add login/authentication for staff roles
- Export bills and analytics to PDF/Excel
- Add customer search and bill history
- Add authentication and role-based staff access
