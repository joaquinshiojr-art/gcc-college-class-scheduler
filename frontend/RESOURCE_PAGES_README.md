# Scheduler Presets – Resource Management

The Scheduler Presets section contains the system's reusable master records:
- Subjects
- Students
- Faculty
- Rooms

These records are intended to be maintained independently of a specific academic year or semester. The Schedule Generator will later collect period-specific inputs (such as offerings, sections, faculty assignments/availability, room availability, fixed events, and constraints) and reference these master records.

## Subject fields
- Subject ID: generated automatically (SUB-001, SUB-002, ...)
- Subject Code: entered by the user
- Subject Name
- Major / Course: General, BSIT, BSCS, BSIS, or Other
- Hours per Week: total weekly subject hours

All four resource pages currently use browser localStorage for this frontend prototype. They are not yet connected to Flask or a database. Data is stored separately by resource type in the browser.

## Run
Open a terminal in this `frontend` folder and run:

```bash
npm install
npm run dev
```
