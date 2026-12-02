# Flask + OR-Tools backend

Run these commands in PowerShell on Windows:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
py flask_route.py
```

If PowerShell blocks activation:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.venv\Scripts\Activate.ps1
```

The eight centralized JSON files in `data/` are the complete persistent database. Their initial records are empty. The backend does not seed demo users or import sample scheduler data. Scheduler records are scoped to the authenticated user and the selected ClassScheduler. A temporary engine adapter directory is cleaned up after each generation request.

Run a single Flask worker. Atomic file replacement and an in-process lock protect JSON writes within that process; multi-process deployments require an inter-process lock.
