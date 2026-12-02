# Flask + OR-Tools backend

Run these commands in PowerShell on Windows:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
py flask_route.py
```

The backend uses only the eight centralized JSON files in `data/`. Scheduler records are owned by an authenticated `userId` and one `classScheduleId`. ClassScheduler metadata is stored using the lowercase `classscheduleid` key. Subjects keep their scheduling fields in a single `subjects` record; faculty availability is nested in `faculty[].availability`; fixed events use the `fixedsched` root.

The engine receives these same canonical JSON records through the loader. No Master JSONs, separate subject offerings, or temporary persistent engine files are created. Atomic file replacement and an in-process lock protect writes. Run one Flask worker; multiple worker processes require an inter-process lock.
