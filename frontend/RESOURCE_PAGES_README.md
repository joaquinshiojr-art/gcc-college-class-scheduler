# Scheduler Data resource pages

The resource pages are connected to the Flask API and the centralized JSON files in `backend/data/`. Every resource is scoped to the selected ClassScheduler.

- **Students:** full name only.
- **Subjects:** subject code and subject name only. Weekly hours, preferred sessions, student cohorts, and faculty assignment are configured later in Generate Schedule and saved on the same subject record.
- **Faculty:** faculty ID and full name. Availability is configured later in Generate Schedule and saved inside that faculty record.
- **Rooms:** room ID, room number, capacity, and room type.

Run the frontend with:

```bash
npm install
npm run dev
```
