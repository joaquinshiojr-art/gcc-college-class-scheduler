# GCC College Class Scheduler

This update keeps the existing React/Vite frontend, Flask API, and Google OR-Tools scheduling engine. It does not rebuild the application or introduce SQL.

## Technology

- Frontend: React + Vite
- Backend: Python Flask
- Scheduler: Google OR-Tools CP-SAT
- Persistence: eight centralized JSON files in `backend/data/`

## Run on Windows

Open the project folder in VS Code and use two PowerShell terminals.

### Backend

```powershell
cd backend
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
py flask_route.py
```

If PowerShell blocks virtual-environment activation, run this once in that terminal, then activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.venv\Scripts\Activate.ps1
```

The API runs at `http://127.0.0.1:5000`.

### Frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite, normally `http://localhost:5173`.

## First launch and account

There is no demo account, seeded user, sample data, or role system. Select **Create a new account** on the login page. Registration requires an email, username, full name, and a password of at least 10 characters. Passwords are stored as hashes. Login accepts the username or email.

## Required workflow

1. Register or sign in.
2. Open **ClassSchedulers** and create a workspace by entering an academic year (`YYYY-YYYY`) and semester.
3. Open **Scheduler Data** and add subjects, students, faculty, and rooms for the active ClassScheduler.
4. Student entry consists only of the complete name. No student ID or split name fields are required.
5. Subject entry consists only of subject code, subject name, and hours per week.
6. Add faculty records and their assigned subject codes. The Generate Schedule faculty selectors are filtered to the assigned faculty.
7. Open **Generate Schedule**. It loads the existing Scheduler Data for the selected ClassScheduler; it does not create a new ClassScheduler.
8. Configure subject offerings using saved student names, faculty availability, and fixed schedules.
9. Review the configuration and generate the timetable.
10. Duplicate an existing ClassScheduler from the **ClassSchedulers** page to reuse Scheduler Data for another academic period. Generated timetables are not copied.

Each new ClassScheduler receives the mandatory fixed events: Chapel on Tuesday from 09:00–10:00 and Student Assembly on Tuesday from 10:00–11:00. These entries cannot be removed or moved through the configuration API.

## Centralized JSON database

The only persistent database files are:

```text
backend/data/
  users.json
  class_schedules.json
  students.json
  subjects.json                 # subjects and subjectOfferings
  faculty_availability.json     # faculty and facultyAvailability
  rooms.json
  fixed_schedules.json
  generated_schedules.json
```

The files ship with empty record arrays. All users' records coexist in these files. Every scheduler-specific record is scoped by the authenticated `userId` and its `classScheduleId`. The backend derives the user identity from the authenticated session and checks ownership before accessing a ClassScheduler.

React state is used for temporary interface interactions. Scheduler records are saved through Flask to the centralized JSON files. Generated timetable results are stored in `generated_schedules.json`; PDF, Excel, and CSV exports are generated on demand in memory rather than stored as a second timetable database.

The existing loader and OR-Tools engine use a temporary adapter directory during generation. It is removed after the generation request finishes and is not used as persistent storage.

## API routes

- `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, `POST /api/v1/auth/logout`
- `GET/POST /api/v1/master/<subjects|faculty|rooms|students>?classScheduleId=...`
- `PUT/DELETE /api/v1/master/<kind>/<recordKey>?classScheduleId=...`
- `GET/POST /api/v1/schedules`
- `GET /api/v1/schedules/<classScheduleId>`
- `POST /api/v1/schedules/<classScheduleId>/duplicate`
- `PUT /api/v1/schedules/<classScheduleId>/<subjectOfferings|facultyAvailability|fixedSchedules>`
- `POST /api/v1/schedules/<classScheduleId>/generate`
- `GET /api/v1/generated`, `GET /api/v1/generated/<classScheduleId>/<runId>`
- `DELETE /api/v1/generated/<classScheduleId>/<runId>`
- `DELETE /api/v1/schedules/<classScheduleId>`
- `GET /api/v1/generated/<classScheduleId>/<runId>/export/<pdf|xlsx|csv>`

## Operational notes

- JSON writes use atomic temporary-file replacement and an in-process lock. Run one Flask worker only; multiple worker processes require an inter-process lock.
- Session tokens are held in backend process memory and expire after 12 hours. Restarting Flask requires signing in again.
- Password recovery is not implemented.
- Schedule generation requires complete and valid subject offerings, eligible faculty assignments, faculty availability, enrolled students, and sufficient rooms for onsite classes.
- Existing OR-Tools constraints remain in place, including strict faculty availability, student/faculty/room conflict prevention, mandatory fixed events, onsite room requirements, and the one-hour onsite/online transition buffer.


## Deployment

See [`DEPLOYMENT.md`](DEPLOYMENT.md) for the Render + Vercel deployment configuration and GitHub privacy notes.
