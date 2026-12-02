import { useEffect, useMemo, useState } from 'react';
import { BookOpen, CalendarPlus, CheckCircle2, Clock3, GraduationCap, Info, Plus, Save, Search, Trash2, Users, WandSparkles, X } from 'lucide-react';
import './GenerateSchedule.css';
import { api } from '../../api';
import TimetableGrid from '../TimetableGrid';

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const ONSITE_DAYS = DAYS.slice(0, 5);
const ONLINE_DAYS = DAYS;
function availabilityRuleError({ day, start, end, modality }) {
  const mode = String(modality || '').toLowerCase();
  const allowedDays = mode === 'online' ? ONLINE_DAYS : ONSITE_DAYS;
  const latest = mode === 'onsite' ? 18 * 60 : 21 * 60;
  const startMinute = toMinutes(start), endMinute = toMinutes(end);
  if (!allowedDays.includes(day)) return `${modality} availability is not allowed on ${day}. ${mode === 'online' ? 'Online availability may be entered Monday–Saturday.' : 'Onsite and Hybrid availability may be entered Monday–Friday.'}`;
  if (startMinute < 7 * 60 || endMinute > latest) return `${modality} availability must be within 07:00–${latest === 18 * 60 ? '18:00' : '21:00'} under the scheduling engine rules.`;
  return '';
}
const EMPTY_DATA = { subjects: [], students: [], faculty: [], rooms: [], fixedsched: [] };

function toMinutes(value) {
  const match = String(value || '').trim().match(/^(\d{1,2}):(\d{2})$/);
  return match ? Number(match[1]) * 60 + Number(match[2]) : NaN;
}

function format12Hour(value) {
  const [hour, minute] = String(value || '').split(':').map(Number);
  if (!Number.isFinite(hour) || !Number.isFinite(minute)) return value;
  const suffix = hour >= 12 ? 'PM' : 'AM';
  const displayHour = hour % 12 || 12;
  return `${displayHour}:${String(minute).padStart(2, '0')}${suffix}`;
}

function splitRange(value) {
  const match = String(value || '').trim().match(/(.+?)\s*[-–—]\s*(.+)/);
  if (!match) return ['', ''];
  const to24 = part => {
    const token = part.trim().match(/^(\d{1,2}):(\d{2})\s*(AM|PM)?$/i);
    if (!token) return part.trim();
    let hour = Number(token[1]);
    const minute = token[2];
    const meridiem = token[3]?.toUpperCase();
    if (meridiem === 'AM' && hour === 12) hour = 0;
    if (meridiem === 'PM' && hour !== 12) hour += 12;
    return `${String(hour).padStart(2, '0')}:${minute}`;
  };
  return [to24(match[1]), to24(match[2])];
}

function periodLabel(item) {
  return `${item.semester || 'Semester'} · AY ${item.academicYear || '—'} · ${item.classScheduleId}`;
}

function GenerateSchedule({ onNavigate }) {
  const [classSchedules, setClassSchedules] = useState([]);
  const [selectedId, setSelectedId] = useState('');
  const [data, setData] = useState(EMPTY_DATA);
  const [tab, setTab] = useState('subjects');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saveState, setSaveState] = useState('Saved');
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [reviewOpen, setReviewOpen] = useState({ subjects: false, faculty: false, fixed: false });

  const [activeSubjectCode, setActiveSubjectCode] = useState('');
  const [subjectDraft, setSubjectDraft] = useState({ weeklyHours: '', preferredSessions: '', facultyId: '', cohorts: [] });
  const [studentQuery, setStudentQuery] = useState('');

  const [availabilityFacultyId, setAvailabilityFacultyId] = useState('');
  const [availabilityDraft, setAvailabilityDraft] = useState({ day: 'Monday', start: '07:00', end: '12:00', modality: 'Onsite' });
  const [availabilityEditIndex, setAvailabilityEditIndex] = useState(null);

  const [fixedDraft, setFixedDraft] = useState({ subjectName: '', day: 'Monday', start: '09:00', end: '10:00', roomNumber: '' });
  const [fixedEditIndex, setFixedEditIndex] = useState(null);

  const activeSchedule = classSchedules.find(item => item.classScheduleId === selectedId);
  const activeSubject = data.subjects.find(item => item.subjectCode === activeSubjectCode);
  const activeFaculty = data.faculty.find(item => item.facultyId === availabilityFacultyId);
  const allowedAvailabilityDays = String(availabilityDraft.modality).toLowerCase() === 'online' ? ONLINE_DAYS : ONSITE_DAYS;
  const availabilityDraftError = toMinutes(availabilityDraft.end) <= toMinutes(availabilityDraft.start)
    ? 'End time must be later than start time.' : availabilityRuleError(availabilityDraft);
  const filteredStudents = useMemo(() => data.students.filter(student =>
    String(student.name || '').toLowerCase().includes(studentQuery.toLowerCase())
  ), [data.students, studentQuery]);

  async function refreshClassSchedules(preferredId = selectedId) {
    const response = await api('/schedules');
    const rows = response.classSchedules || [];
    setClassSchedules(rows);
    if (preferredId && rows.some(item => item.classScheduleId === preferredId)) {
      setSelectedId(preferredId);
    } else {
      const saved = localStorage.getItem('gcc-active-class-schedule');
      setSelectedId(rows.some(item => item.classScheduleId === saved) ? saved : rows[0]?.classScheduleId || '');
    }
  }

  useEffect(() => {
    let active = true;
    api('/schedules').then(response => {
      if (!active) return;
      const rows = response.classSchedules || [];
      setClassSchedules(rows);
      const saved = localStorage.getItem('gcc-active-class-schedule');
      setSelectedId(rows.some(item => item.classScheduleId === saved) ? saved : rows[0]?.classScheduleId || '');
    }).catch(err => { if (active) setError(err.message); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  async function loadSchedulerData(sid) {
    if (!sid) {
      setData(EMPTY_DATA);
      setActiveSubjectCode('');
      setAvailabilityFacultyId('');
      setResult(null);
      return;
    }
    setLoading(true);
    setError('');
    setResult(null);
    try {
      const response = await api(`/schedules/${encodeURIComponent(sid)}`);
      const next = {
        subjects: response.subjects || [],
        students: response.students || [],
        faculty: response.faculty || [],
        rooms: response.rooms || [],
        fixedsched: response.fixedsched || [],
      };
      setData(next);
      setActiveSubjectCode(next.subjects[0]?.subjectCode || '');
      setAvailabilityFacultyId(next.faculty[0]?.facultyId || '');
      setAvailabilityEditIndex(null);
      setFixedEditIndex(null);
      setSaveState('Saved');
      localStorage.setItem('gcc-active-class-schedule', sid);
    } catch (err) {
      setError(err.message);
      setData(EMPTY_DATA);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { loadSchedulerData(selectedId); }, [selectedId]);

  useEffect(() => {
    if (!activeSubject) {
      setSubjectDraft({ weeklyHours: '', preferredSessions: '', facultyId: '', cohorts: [] });
      return;
    }
    setSubjectDraft({
      weeklyHours: Number(activeSubject.weeklyHours || 0) > 0 ? String(activeSubject.weeklyHours) : '',
      preferredSessions: activeSubject.preferredSessions ? String(activeSubject.preferredSessions) : '',
      facultyId: activeSubject.faculty?.facultyId || '',
      cohorts: [...(activeSubject.cohorts || [])],
    });
  }, [activeSubjectCode, data.subjects]);

  async function saveSubjectConfiguration(event) {
    event.preventDefault();
    if (!activeSubject) {
      setError('Select a saved subject first.');
      return;
    }
    if (!Number(subjectDraft.weeklyHours) || Number(subjectDraft.weeklyHours) <= 0) {
      setError('Enter positive weekly hours for this subject.');
      return;
    }
    if (!subjectDraft.facultyId) {
      setError('Assign a faculty member to this subject.');
      return;
    }
    if (!subjectDraft.cohorts.length) {
      setError('Select at least one enrolled student.');
      return;
    }
    const faculty = data.faculty.find(item => item.facultyId === subjectDraft.facultyId);
    if (!faculty) {
      setError('The selected faculty member is not saved in this ClassScheduler.');
      return;
    }
    const savedNames = new Set(data.students.map(student => student.name));
    const missing = subjectDraft.cohorts.filter(name => !savedNames.has(name));
    if (missing.length) {
      setError(`These students are not saved in Scheduler Data: ${missing.join(', ')}`);
      return;
    }
    const updated = {
      ...activeSubject,
      weeklyHours: Number(subjectDraft.weeklyHours),
      preferredSessions: subjectDraft.preferredSessions ? Number(subjectDraft.preferredSessions) : null,
      cohorts: [...subjectDraft.cohorts],
      faculty: { facultyId: faculty.facultyId, name: faculty.name },
    };
    setSaving(true);
    setSaveState('Saving...');
    setError('');
    try {
      await api(`/scheduler-data/subjects/${encodeURIComponent(activeSubject.subjectCode)}?classScheduleId=${encodeURIComponent(selectedId)}`, {
        method: 'PUT', body: JSON.stringify({ record: updated }),
      });
      setData(current => ({ ...current, subjects: current.subjects.map(item => item.subjectCode === updated.subjectCode ? updated : item) }));
      setSaveState('Saved');
    } catch (err) {
      setSaveState('Save failed');
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  function toggleStudent(name) {
    setSubjectDraft(current => ({
      ...current,
      cohorts: current.cohorts.includes(name) ? current.cohorts.filter(item => item !== name) : [...current.cohorts, name],
    }));
  }

  function selectSubject(code) {
    setActiveSubjectCode(code);
    setStudentQuery('');
    setError('');
  }

  async function saveFacultyAvailability(nextAvailability) {
    if (!activeFaculty) return;
    setSaving(true);
    setSaveState('Saving...');
    setError('');
    const updated = { ...activeFaculty, availability: nextAvailability };
    try {
      await api(`/scheduler-data/faculty/${encodeURIComponent(activeFaculty.facultyId)}?classScheduleId=${encodeURIComponent(selectedId)}`, {
        method: 'PUT', body: JSON.stringify({ record: updated }),
      });
      setData(current => ({ ...current, faculty: current.faculty.map(item => item.facultyId === updated.facultyId ? updated : item) }));
      setSaveState('Saved');
      setAvailabilityEditIndex(null);
    } catch (err) {
      setSaveState('Save failed');
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  function addAvailability(event) {
    event.preventDefault();
    if (!activeFaculty) {
      setError('Select a saved faculty member first.');
      return;
    }
    if (toMinutes(availabilityDraft.end) <= toMinutes(availabilityDraft.start)) {
      setError('End time must be later than start time.');
      return;
    }
    const ruleError = availabilityRuleError(availabilityDraft);
    if (ruleError) { setError(ruleError); return; }
    const nextEntry = { day: availabilityDraft.day, time: [`${availabilityDraft.start}-${availabilityDraft.end}`], modality: availabilityDraft.modality };
    const current = [...(activeFaculty.availability || [])];
    if (availabilityEditIndex === null) current.push(nextEntry);
    else current[availabilityEditIndex] = nextEntry;
    saveFacultyAvailability(current);
    setAvailabilityDraft({ day: 'Monday', start: '07:00', end: '12:00', modality: 'Onsite' });
  }

  function editAvailability(index) {
    const entry = activeFaculty?.availability?.[index];
    if (!entry) return;
    const [start, end] = splitRange(entry.time?.[0] || '07:00-12:00');
    setAvailabilityDraft({ day: entry.day, start, end, modality: entry.modality || 'Onsite' });
    setAvailabilityEditIndex(index);
    setError('');
  }

  function deleteAvailability(index) {
    if (!activeFaculty) return;
    const next = (activeFaculty.availability || []).filter((_, itemIndex) => itemIndex !== index);
    saveFacultyAvailability(next);
  }

  async function saveFixedSchedules(rows) {
    setSaving(true);
    setSaveState('Saving...');
    setError('');
    try {
      const response = await api(`/schedules/${encodeURIComponent(selectedId)}/fixedsched`, {
        method: 'PUT', body: JSON.stringify({ fixedsched: rows }),
      });
      setData(current => ({ ...current, fixedsched: response.fixedsched || rows }));
      setSaveState('Saved');
      setFixedEditIndex(null);
    } catch (err) {
      setSaveState('Save failed');
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  function addFixedSchedule(event) {
    event.preventDefault();
    if (!fixedDraft.subjectName.trim()) {
      setError('Enter a name for the fixed schedule.');
      return;
    }
    if (toMinutes(fixedDraft.end) <= toMinutes(fixedDraft.start)) {
      setError('End time must be later than start time.');
      return;
    }
    const newRow = {
      subjectName: fixedDraft.subjectName.trim(),
      day: fixedDraft.day,
      time: `${format12Hour(fixedDraft.start)}-${format12Hour(fixedDraft.end)}`,
      roomNumber: fixedDraft.roomNumber.trim(),
    };
    const current = [...data.fixedsched];
    if (fixedEditIndex === null) current.push(newRow);
    else current[fixedEditIndex] = newRow;
    saveFixedSchedules(current);
    setFixedDraft({ subjectName: '', day: 'Monday', start: '09:00', end: '10:00', roomNumber: '' });
  }

  function editFixedSchedule(index) {
    const row = data.fixedsched[index];
    if (!row) return;
    const [start, end] = splitRange(row.time);
    setFixedDraft({ subjectName: row.subjectName, day: row.day, start, end, roomNumber: row.roomNumber || '' });
    setFixedEditIndex(index);
    setError('');
  }

  function deleteFixedSchedule(index) {
    const row = data.fixedsched[index];
    if (!row) return;
    saveFixedSchedules(data.fixedsched.filter((_, itemIndex) => itemIndex !== index));
  }

  const validationIssues = useMemo(() => {
    const issues = [];
    if (!data.subjects.length) issues.push('Add at least one subject under Scheduler Data.');
    for (const subject of data.subjects) {
      const code = subject.subjectCode || 'Subject';
      if (Number(subject.weeklyHours || 0) <= 0) issues.push(`${code}: configure weekly hours.`);
      if (!subject.cohorts?.length) issues.push(`${code}: select enrolled students.`);
      if (!subject.faculty?.facultyId || !data.faculty.some(item => item.facultyId === subject.faculty.facultyId)) issues.push(`${code}: assign a saved faculty member.`);
      else {
        const faculty = data.faculty.find(item => item.facultyId === subject.faculty.facultyId);
        if (!faculty?.availability?.length) issues.push(`${faculty?.name || subject.faculty.facultyId}: add faculty availability.`);
      }
      const savedNames = new Set(data.students.map(student => student.name));
      for (const name of subject.cohorts || []) if (!savedNames.has(name)) issues.push(`${code}: ${name} is not in this ClassScheduler's student records.`);
    }
    const assignedFacultyIds = new Set(data.subjects.map(subject => subject.faculty?.facultyId).filter(Boolean));
    const requiresRoom = data.faculty.some(faculty => assignedFacultyIds.has(faculty.facultyId) && (faculty.availability || []).some(entry => ['onsite', 'hybrid'].includes(String(entry.modality).toLowerCase())));
    if (requiresRoom && !data.rooms.some(room => ['411', '412', '413', '414'].includes(String(room.roomNumber)))) {
      issues.push('Add at least one supported onsite room (room numbers 411, 412, 413, or 414).');
    }
    return [...new Set(issues)];
  }, [data]);

  async function generate() {
    if (!selectedId) return;
    setBusy(true);
    setError('');
    setResult(null);
    try {
      const response = await api(`/schedules/${encodeURIComponent(selectedId)}/generate`, { method: 'POST', body: '{}' });
      setResult(response);
      await refreshClassSchedules(selectedId);
    } catch (err) {
      const details = err.details;
      setError(Array.isArray(details) ? `${err.message}\n${details.join('\n')}` : err.message);
    } finally {
      setBusy(false);
    }
  }

  const tabs = [
    { id: 'subjects', label: 'Subject Configuration', icon: BookOpen },
    { id: 'availability', label: 'Faculty Availability', icon: CalendarPlus },
    { id: 'fixed', label: 'Fixed Schedules', icon: Clock3 },
    { id: 'review', label: 'Review & Generate', icon: CheckCircle2 },
  ];

  return (
    <main className="dashboard-main generator-main">
      <section className="generator-heading">
        <div><div className="resource-eyebrow"><CalendarPlus size={13} /> CLASS SCHEDULING</div><h2>Generate Schedule</h2><p>Select an existing ClassScheduler and configure its saved subject records. This workflow never creates another ClassScheduler.</p></div>
      </section>

      <section className="generator-panel" style={{ marginBottom: 4 }}>
        <div className="saved-classes-heading"><div><h3><BookOpen size={15} /> Select Scheduler Data</h3><p>Load an existing academic workspace and its canonical JSON records.</p></div><span className="selected-count">{classSchedules.length} saved</span></div>
        <div className="generator-period scheduler-select-row">
          <label>ClassScheduler<select value={selectedId} onChange={event => setSelectedId(event.target.value)}><option value="">Select a ClassScheduler</option>{classSchedules.map(item => <option key={item.classScheduleId} value={item.classScheduleId}>{periodLabel(item)}</option>)}</select></label>
          {activeSchedule && <div className="scheduler-active-meta"><strong>{activeSchedule.semester} | AY {activeSchedule.academicYear}</strong><span>ClassScheduler ID: {activeSchedule.classScheduleId}</span></div>}
          {!classSchedules.length && <button className="resource-primary-button" onClick={() => onNavigate?.('schedulerData')}><Plus size={14} /> Create ClassScheduler</button>}
        </div>
      </section>

      {loading && <section className="generator-panel">Loading Scheduler Data...</section>}
      {!loading && selectedId && <>
        <div className="generator-tabs" role="tablist" aria-label="Schedule configuration sections">
          {tabs.map(item => { const Icon = item.icon; return <button key={item.id} type="button" role="tab" aria-selected={tab === item.id} className={`generator-tab ${tab === item.id ? 'active' : ''}`} onClick={() => setTab(item.id)}><Icon size={14} />{item.label}</button>; })}
        </div>

        {tab === 'subjects' && <section className="generator-panel availability-editor">
          <div className="availability-editor-heading"><div><h3><BookOpen size={16} /> Subject Configuration</h3><p>Configure scheduling fields on the existing subject record. Weekly hours are stored only once in subjects.json.</p></div></div>
          {!data.subjects.length ? <div className="saved-classes-empty">No subjects are saved for this ClassScheduler. Add subjects in Scheduler Data first.</div> : <>
            <div className="generator-field subject-config-select"><label>Subject</label><select value={activeSubjectCode} onChange={event => selectSubject(event.target.value)}>{data.subjects.map(subject => <option key={subject.subjectCode} value={subject.subjectCode}>{subject.subjectCode} — {subject.subjectName}</option>)}</select></div>
            {activeSubject && <form onSubmit={saveSubjectConfiguration}>
              <div className="subject-config-grid">
                <label className="generator-field"><span>Weekly Hours</span><input type="number" min="0.5" max="40" step="0.5" value={subjectDraft.weeklyHours} onChange={event => setSubjectDraft(current => ({ ...current, weeklyHours: event.target.value }))} placeholder="e.g. 3" required /></label>
                <label className="generator-field"><span>Preferred Sessions</span><select value={subjectDraft.preferredSessions} onChange={event => setSubjectDraft(current => ({ ...current, preferredSessions: event.target.value }))}><option value="">Engine decides</option><option value="1">1 session</option><option value="2">2 sessions</option><option value="3">3 sessions</option></select></label>
                <label className="generator-field subject-faculty-field"><span>Assigned Faculty</span><select value={subjectDraft.facultyId} onChange={event => setSubjectDraft(current => ({ ...current, facultyId: event.target.value }))}><option value="">Select a saved faculty member</option>{data.faculty.map(faculty => <option key={faculty.facultyId} value={faculty.facultyId}>{faculty.name} ({faculty.facultyId})</option>)}</select></label>
              </div>
              <div className="subject-student-section">
                <div className="available-heading"><div><h3><GraduationCap size={16} /> Enrolled Students</h3><p>Select actual saved student names for {activeSubject.subjectCode}.</p></div><span className="available-total">{subjectDraft.cohorts.length} selected</span></div>
                <label className="student-search"><Search size={14} /><input value={studentQuery} onChange={event => setStudentQuery(event.target.value)} placeholder="Search student full name..." /></label>
                <div className="available-student-list subject-student-list">{filteredStudents.map(student => <label className={`available-student ${subjectDraft.cohorts.includes(student.name) ? 'is-selected' : ''}`} key={student.name}><input type="checkbox" checked={subjectDraft.cohorts.includes(student.name)} onChange={() => toggleStudent(student.name)} /><span className="available-student-info"><strong>{student.name}</strong></span></label>)}{!filteredStudents.length && <div className="available-empty">No student records match this search. Add students in Scheduler Data.</div>}</div>
              </div>
              <div className="generator-form-footer"><span><Info size={13} /> Rooms are assigned by the scheduling engine.</span><button className="resource-primary-button" type="submit" disabled={saving}><Save size={14} />{saving ? 'Saving...' : 'Save Subject Configuration'}</button></div>
            </form>}
            <div className="availability-list-heading"><div><h3>Saved Subject Configurations</h3><p>{data.subjects.filter(item => Number(item.weeklyHours || 0) > 0 || item.faculty?.facultyId || item.cohorts?.length).length} configured · {data.subjects.length} total subjects</p></div></div>
            <div className="faculty-availability-list">{data.subjects.map(subject => { const configured = Number(subject.weeklyHours || 0) > 0 || Boolean(subject.faculty?.facultyId) || Boolean(subject.cohorts?.length); return <article className="faculty-availability-row" key={subject.subjectCode}><div className="availability-day-chip"><BookOpen size={14} /></div><div className="availability-entry-details"><strong>{subject.subjectCode} — {subject.subjectName}</strong><small>{subject.weeklyHours || 0} hrs/week · {subject.faculty?.name || 'No faculty'} · {(subject.cohorts || []).length} students</small></div><span className={`modality-chip ${configured ? 'online' : 'onsite'}`}>{configured ? 'Saved' : 'Not configured'}</span><button type="button" onClick={() => selectSubject(subject.subjectCode)}>Edit</button></article>; })}</div>
          </>}
        </section>}

        {tab === 'availability' && <section className="generator-panel availability-editor">
          <div className="availability-editor-heading"><div><h3><CalendarPlus size={16} /> Faculty Availability</h3><p>Each availability entry is saved inside the corresponding faculty record's availability array.</p></div></div>
          {!data.faculty.length ? <div className="saved-classes-empty">No faculty records are saved for this ClassScheduler. Add faculty in Scheduler Data first.</div> : <>
            <div className="generator-field availability-faculty-select"><label>Faculty Member</label><select value={availabilityFacultyId} onChange={event => { setAvailabilityFacultyId(event.target.value); setAvailabilityEditIndex(null); }}><option value="">Select faculty</option>{data.faculty.map(faculty => <option key={faculty.facultyId} value={faculty.facultyId}>{faculty.name} ({faculty.facultyId})</option>)}</select></div>
            {activeFaculty && <>
              <form className="availability-entry-form" onSubmit={addAvailability}>
                <div className="availability-fields-grid">
                  <label className="generator-field"><span>Day</span><select value={availabilityDraft.day} onChange={event => setAvailabilityDraft(current => ({ ...current, day: event.target.value }))}>{allowedAvailabilityDays.map(day => <option key={day}>{day}</option>)}</select></label>
                  <label className="generator-field"><span>Modality</span><select value={availabilityDraft.modality} onChange={event => setAvailabilityDraft(current => ({ ...current, modality: event.target.value, day: event.target.value === 'Online' ? current.day : (ONSITE_DAYS.includes(current.day) ? current.day : 'Monday') }))}><option>Onsite</option><option>Online</option><option>Hybrid</option></select></label>
                  <label className="generator-field"><span>Start Time</span><input type="time" value={availabilityDraft.start} onChange={event => setAvailabilityDraft(current => ({ ...current, start: event.target.value }))} required /></label>
                  <label className="generator-field"><span>End Time</span><input type="time" value={availabilityDraft.end} onChange={event => setAvailabilityDraft(current => ({ ...current, end: event.target.value }))} required /></label>
                </div>
                {availabilityDraftError && <p className="generator-validation-message" role="alert">{availabilityDraftError}</p>}
                <div className="availability-form-footer"><span><Info size={13} /> Engine limits: Onsite Mon–Fri 07:00–18:00 · Online Mon–Sat 07:00–21:00 · Hybrid Mon–Fri 07:00–21:00.</span><button className="resource-primary-button" type="submit" disabled={saving || Boolean(availabilityDraftError)}><Plus size={14} />{availabilityEditIndex === null ? 'Add Availability' : 'Save Availability'}</button></div>
              </form>
              <div className="availability-list-heading"><div><h3>{activeFaculty.name}</h3><p>{(activeFaculty.availability || []).length} availability entries saved</p></div></div>
              <div className="faculty-availability-list">{(activeFaculty.availability || []).map((entry, index) => <article className="faculty-availability-row" key={`${entry.day}-${index}`}><div className="availability-day-chip">{entry.day.slice(0, 3)}</div><div className="availability-entry-details"><strong>{entry.day}</strong><small>{(entry.time || []).join(', ')}</small></div><span className={`modality-chip ${String(entry.modality).toLowerCase() === 'online' ? 'online' : 'onsite'}`}>{entry.modality}</span><button type="button" onClick={() => editAvailability(index)}>Edit</button><button type="button" onClick={() => deleteAvailability(index)} aria-label="Delete availability" disabled={saving}><Trash2 size={14} /></button></article>)}{!activeFaculty.availability?.length && <div className="saved-classes-empty">No availability has been entered for this faculty member.</div>}</div>
            </>}
          </>}
        </section>}

        {tab === 'fixed' && <section className="generator-panel availability-editor">
          <div className="availability-editor-heading"><div><h3><Clock3 size={16} /> Fixed Schedules</h3><p>Add institution-wide events or blocked periods. This list starts empty and every entry can be edited or deleted.</p></div></div>
          <form className="availability-entry-form" onSubmit={addFixedSchedule}>
            <div className="subject-config-grid">
              <label className="generator-field"><span>Event Name</span><input value={fixedDraft.subjectName} onChange={event => setFixedDraft(current => ({ ...current, subjectName: event.target.value }))} placeholder="e.g. Department Meeting" required /></label>
              <label className="generator-field"><span>Day</span><select value={fixedDraft.day} onChange={event => setFixedDraft(current => ({ ...current, day: event.target.value }))}>{DAYS.map(day => <option key={day}>{day}</option>)}</select></label>
              <label className="generator-field"><span>Start Time</span><input type="time" value={fixedDraft.start} onChange={event => setFixedDraft(current => ({ ...current, start: event.target.value }))} required /></label>
              <label className="generator-field"><span>End Time</span><input type="time" value={fixedDraft.end} onChange={event => setFixedDraft(current => ({ ...current, end: event.target.value }))} required /></label>
              <label className="generator-field"><span>Room Number</span><input value={fixedDraft.roomNumber} onChange={event => setFixedDraft(current => ({ ...current, roomNumber: event.target.value }))} placeholder="e.g. 411" /></label>
            </div>
            <div className="availability-form-footer"><span><Info size={13} /> You can edit or delete any saved fixed schedule.</span><button className="resource-primary-button" type="submit" disabled={saving}><Plus size={14} />{fixedEditIndex === null ? 'Add Fixed Schedule' : 'Save Fixed Schedule'}</button></div>
          </form>
          <div className="faculty-availability-list">{data.fixedsched.map((row, index) => <article className="faculty-availability-row" key={`${row.subjectName}-${row.day}-${index}`}><div className="availability-day-chip">{row.day.slice(0, 3)}</div><div className="availability-entry-details"><strong>{row.subjectName}</strong><small>{row.day} · {row.time} · Room {row.roomNumber || '—'}</small></div><button type="button" onClick={() => editFixedSchedule(index)}>Edit</button><button type="button" onClick={() => deleteFixedSchedule(index)} aria-label="Delete fixed schedule" disabled={saving}><Trash2 size={14} /></button></article>)}</div>
        </section>}

        {tab === 'review' && <section className="generator-panel saved-classes-panel">
          <div className="saved-classes-heading review-top-heading"><div><h3><CheckCircle2 size={15} /> Review & Generate</h3><p>Expand a section only when you need to inspect its saved details.</p></div><div className="review-top-actions"><span className="selected-count">{saveState}</span><button className="resource-primary-button" onClick={generate} disabled={busy || validationIssues.length > 0}><WandSparkles size={14} />{busy ? 'Generating...' : 'Generate Timetable'}</button></div></div>
          <div className="review-summary-grid"><div><small>Subjects</small><strong>{data.subjects.length}</strong></div><div><small>Students</small><strong>{data.students.length}</strong></div><div><small>Faculty</small><strong>{data.faculty.length}</strong></div><div><small>Rooms</small><strong>{data.rooms.length}</strong></div><div><small>Fixed Schedules</small><strong>{data.fixedsched.length}</strong></div></div>
          <div className="review-accordion-list">
            <section className={`review-accordion ${reviewOpen.subjects ? 'is-open' : ''}`}>
              <button type="button" className="review-accordion-trigger" aria-expanded={reviewOpen.subjects} onClick={() => setReviewOpen(current => ({ ...current, subjects: !current.subjects }))}> <span>Subject Configuration</span><span className="review-accordion-count">{data.subjects.length} subjects</span><span className="review-accordion-indicator" aria-hidden="true">{reviewOpen.subjects ? '−' : '+'}</span></button>
              {reviewOpen.subjects && <div className="review-accordion-content">{data.subjects.length ? data.subjects.map(subject => <article className="saved-class-row" key={subject.subjectCode}><div className="saved-class-icon"><BookOpen size={16} /></div><div className="saved-class-details"><strong>{subject.subjectCode} — {subject.subjectName}</strong><small>{subject.weeklyHours || 0} hours/week · {subject.preferredSessions || 'Flexible'} sessions · {subject.faculty?.name || 'No faculty assigned'}</small><small>{(subject.cohorts || []).join(' · ') || 'No students assigned'}</small></div><button type="button" onClick={() => setTab('subjects')}>Edit</button></article>) : <p className="saved-classes-empty">No subjects saved in this ClassScheduler.</p>}</div>}
            </section>
            <section className={`review-accordion ${reviewOpen.faculty ? 'is-open' : ''}`}>
              <button type="button" className="review-accordion-trigger" aria-expanded={reviewOpen.faculty} onClick={() => setReviewOpen(current => ({ ...current, faculty: !current.faculty }))}><span>Faculty Availability</span><span className="review-accordion-count">{data.faculty.length} faculty</span><span className="review-accordion-indicator" aria-hidden="true">{reviewOpen.faculty ? '−' : '+'}</span></button>
              {reviewOpen.faculty && <div className="review-accordion-content">{data.faculty.length ? data.faculty.map(faculty => <article className="saved-class-row" key={faculty.facultyId}><div className="saved-class-icon"><Users size={16} /></div><div className="saved-class-details"><strong>{faculty.name} ({faculty.facultyId})</strong><small>{(faculty.availability || []).map(entry => `${entry.day}: ${(entry.time || []).join(', ')} (${entry.modality})`).join(' · ') || 'No availability entered'}</small></div></article>) : <p className="saved-classes-empty">No faculty saved in this ClassScheduler.</p>}</div>}
            </section>
            <section className={`review-accordion ${reviewOpen.fixed ? 'is-open' : ''}`}>
              <button type="button" className="review-accordion-trigger" aria-expanded={reviewOpen.fixed} onClick={() => setReviewOpen(current => ({ ...current, fixed: !current.fixed }))}><span>Fixed Schedules</span><span className="review-accordion-count">{data.fixedsched.length} events</span><span className="review-accordion-indicator" aria-hidden="true">{reviewOpen.fixed ? '−' : '+'}</span></button>
              {reviewOpen.fixed && <div className="review-accordion-content">{data.fixedsched.length ? data.fixedsched.map((row, index) => <article className="saved-class-row" key={`${row.subjectName}-${index}`}><div className="saved-class-icon"><Clock3 size={16} /></div><div className="saved-class-details"><strong>{row.subjectName}</strong><small>{row.day} · {row.time} · Room {row.roomNumber || '—'}</small></div></article>) : <p className="saved-classes-empty">No fixed schedules added.</p>}</div>}
            </section>
          </div>
          {validationIssues.length > 0 && <div className="generator-validation-message" role="alert"><strong>Resolve these items before generating:</strong><ul>{validationIssues.map(issue => <li key={issue}>{issue}</li>)}</ul></div>}
          <div className="generator-form-footer review-generate-footer"><span><Info size={13} />{validationIssues.length ? `${validationIssues.length} item(s) need attention.` : 'Configuration checks passed.'}</span></div>
        </section>}
      </>}

      {!loading && !selectedId && classSchedules.length === 0 && <section className="generator-panel saved-classes-empty"><CalendarPlus size={22} /><span>No ClassScheduler exists yet. Create one in Scheduler Data before configuring a timetable.</span><button className="resource-primary-button" onClick={() => onNavigate?.('schedulerData')}><Plus size={14} /> Open Scheduler Data</button></section>}
      {error && <div className="generator-message" role="alert">{error.split('\n').map((line, index) => <div key={`${line}-${index}`}>{line}</div>)}</div>}
      {result && <section className="generator-panel saved-classes-panel"><div className="saved-classes-heading"><div><h3><CheckCircle2 size={16} /> Timetable generated successfully</h3><p>Run ID: {result.runId} · Status: {result.finalStatus}</p></div></div><TimetableGrid schedule={result.schedule || {}} /></section>}
    </main>
  );
}

export default GenerateSchedule;
