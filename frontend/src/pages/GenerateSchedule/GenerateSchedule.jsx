import { useEffect, useMemo, useState } from 'react';
import { Plus, Search, Users, BookOpen, UserRound, X, Save, CalendarPlus, GraduationCap, CheckCircle2, Info, Trash2, WandSparkles } from 'lucide-react';
import './GenerateSchedule.css';
import { api } from '../../api';
import TimetableGrid from '../TimetableGrid';

const DAYS = ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];
const empty = { subjectOfferings: [], facultyAvailability: [], fixedSchedules: [] };

function GenerateSchedule({ onNavigate }) {
  const [masters, setMasters] = useState({ subjects: [], faculty: [], students: [], rooms: [] });
  const [configs, setConfigs] = useState([]);
  const [selectedId, setSelectedId] = useState('');
  const [config, setConfig] = useState(empty);
  const [tab, setTab] = useState('subjectOfferings');
  const [saveState, setSaveState] = useState('Saved');
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [subjectId, setSubjectId] = useState('');
  const [facultyId, setFacultyId] = useState('');
  const [weeklyHours, setWeeklyHours] = useState('3');
  const [preferredSessions, setPreferredSessions] = useState('');
  const [cohorts, setCohorts] = useState([]);
  const [studentQuery, setStudentQuery] = useState('');
  const [avFaculty, setAvFaculty] = useState('');
  const [avSubject, setAvSubject] = useState('');
  const [avDay, setAvDay] = useState('Monday');
  const [avStart, setAvStart] = useState('07:00');
  const [avEnd, setAvEnd] = useState('12:00');
  const [avModality, setAvModality] = useState('Onsite');
  const [fixedName, setFixedName] = useState('');
  const [fixedDay, setFixedDay] = useState('Monday');
  const [fixedStart, setFixedStart] = useState('09:00');
  const [fixedEnd, setFixedEnd] = useState('10:00');
  const [editingOfferingId, setEditingOfferingId] = useState('');
  const [editingAvailabilityId, setEditingAvailabilityId] = useState('');
  const [editingFixedId, setEditingFixedId] = useState('');

  const filteredStudents = useMemo(() => masters.students.filter(s => String(s.name || '').toLowerCase().includes(studentQuery.toLowerCase())), [masters.students, studentQuery]);
  const facultyName = id => { const f=masters.faculty.find(x=>x.facultyId===id); return f ? (f.name || `${f.firstName || ''} ${f.lastName || ''}`.trim()) : id; };
  const selectedSubject = masters.subjects.find(x => (x.subjectId || x.subjectCode || x._id) === subjectId);
  const facultyForSubject = (code) => masters.faculty.filter(f => (f.subjectAssignments || []).includes(code));
  const validationIssues = useMemo(() => {
    const issues = [];
    if (!config.subjectOfferings.length) issues.push('Add at least one subject offering.');
    for (const offering of config.subjectOfferings) {
      const subject = masters.subjects.find(x => (x.subjectId || x.subjectCode) === offering.subjectId);
      const faculty = masters.faculty.find(x => x.facultyId === offering.facultyId);
      if (!subject) issues.push(`Offering ${offering.subjectId || ''} refers to a subject that is not saved in Scheduler Data.`);
      if (!faculty) issues.push(`${subject?.subjectCode || offering.subjectId}: select a saved faculty member.`);
      else if (!(faculty.subjectAssignments || []).includes(subject?.subjectCode || '')) issues.push(`${faculty.name || faculty.facultyId} is not assigned to ${subject?.subjectCode || 'this subject'}.`);
      if (!offering.cohorts?.length) issues.push(`${subject?.subjectCode || offering.subjectId}: select at least one enrolled student.`);
      const savedNames = new Set(masters.students.map(student => student.name));
      for (const name of offering.cohorts || []) if (!savedNames.has(name)) issues.push(`${subject?.subjectCode || offering.subjectId}: ${name} is not in this ClassScheduler's student records.`);
      if (faculty && !config.facultyAvailability.some(entry => entry.facultyId === faculty.facultyId)) issues.push(`${faculty.name || faculty.facultyId}: add faculty availability.`);
    }
    if (config.facultyAvailability.some(entry => ['onsite', 'hybrid'].includes(String(entry.modality).toLowerCase())) && !masters.rooms.length) issues.push('Add at least one room for onsite availability.');
    return [...new Set(issues)];
  }, [config, masters]);

  async function refreshConfigs() {
    const data = await api('/schedules');
    const rows = data.classSchedules || [];
    setConfigs(rows);
    if (!selectedId && rows.length) {
      const active = localStorage.getItem('gcc-active-class-schedule');
      setSelectedId(rows.some(x => x.classScheduleId === active) ? active : rows[0].classScheduleId);
    }
  }
  useEffect(() => { refreshConfigs().catch(e => setError(e.message)); }, []);
  useEffect(() => {
    if (!selectedId) {
      setMasters({ subjects: [], faculty: [], students: [], rooms: [] });
      setConfig(empty);
      return;
    }
    let active = true;
    Promise.all([
      ...['subjects','faculty','students','rooms'].map(async kind => [kind, (await api(`/master/${kind}?classScheduleId=${encodeURIComponent(selectedId)}`))[kind] || []]),
      api(`/schedules/${encodeURIComponent(selectedId)}`)
    ]).then(results => {
      if (!active) return;
      const schedule = results[4];
      setMasters(Object.fromEntries(results.slice(0, 4)));
      setConfig({
        subjectOfferings: schedule.subjectOfferings || [],
        facultyAvailability: schedule.facultyAvailability || [],
        fixedSchedules: schedule.fixedSchedules || []
      });
      setSaveState('Saved');
      setError('');
    }).catch(e => { if (active) setError(e.message); });
    localStorage.setItem('gcc-active-class-schedule', selectedId);
    return () => { active = false; };
  }, [selectedId]);

  async function saveCollection(key, items) {
    if (!selectedId) return;
    setSaveState('Saving...');
    setError('');
    try {
      const data = await api(`/schedules/${encodeURIComponent(selectedId)}/${key}`, {
        method: 'PUT',
        body: JSON.stringify({ [key]: items })
      });
      setConfig(current => ({ ...current, [key]: data[key] }));
      setSaveState('Saved');
      await refreshConfigs();
    } catch (e) {
      setSaveState('Save failed');
      setError(e.message);
    }
  }
  function addOffering(e) {
    e.preventDefault(); setError('');
    if (!subjectId || !facultyId || !cohorts.length) { setError('Select a subject, its assigned faculty member, and at least one student.'); return; }
    const offering={id:editingOfferingId || `OFF-${crypto.randomUUID().slice(0,8)}`,subjectId,facultyId,weeklyHours:Number(weeklyHours),preferredSessions:preferredSessions ? Number(preferredSessions) : null,cohorts};
    const next=editingOfferingId ? config.subjectOfferings.map(x=>x.id===editingOfferingId?offering:x) : [...config.subjectOfferings,offering];
    saveCollection('subjectOfferings',next); setSubjectId('');setFacultyId('');setCohorts([]);setPreferredSessions('');setEditingOfferingId('');
  }
  function addAvailability(e) {
    e.preventDefault();
    if (!selectedId || !avSubject || !avFaculty) {setError('Select a faculty member.');return;}
    if (avStart>=avEnd) {setError('End time must be later than start time.');return;}
    const entry={id:editingAvailabilityId || `AVL-${crypto.randomUUID().slice(0,8)}`,subjectId:avSubject,facultyId:avFaculty,day:avDay,startTime:avStart,endTime:avEnd,modality:avModality};
    const next=editingAvailabilityId?config.facultyAvailability.map(x=>x.id===editingAvailabilityId?entry:x):[...config.facultyAvailability,entry];saveCollection('facultyAvailability',next);setEditingAvailabilityId('');
  }
  function addFixed(e) {
    e.preventDefault();
    if (!fixedName.trim() || fixedStart>=fixedEnd) {setError('Enter an event name and a valid time range.');return;}
    const entry={id:editingFixedId || `FIX-${crypto.randomUUID().slice(0,8)}`,name:fixedName.trim(),day:fixedDay,startTime:fixedStart,endTime:fixedEnd};
    const next=editingFixedId?config.fixedSchedules.map(x=>x.id===editingFixedId?entry:x):[...config.fixedSchedules,entry];saveCollection('fixedSchedules',next);setFixedName('');setEditingFixedId('');
  }
  function editOffering(o) { setEditingOfferingId(o.id); setSubjectId(o.subjectId); setFacultyId(o.facultyId); setWeeklyHours(String(o.weeklyHours)); setPreferredSessions(o.preferredSessions ? String(o.preferredSessions) : ''); setCohorts(o.cohorts || []); setTab('subjectOfferings'); }
  function editAvailability(a) { setEditingAvailabilityId(a.id); setAvSubject(a.subjectId || masters.faculty.find(f=>f.facultyId===a.facultyId)?.subjectAssignments?.[0] || ''); setAvFaculty(a.facultyId); setAvDay(a.day); setAvStart(a.startTime); setAvEnd(a.endTime); setAvModality(a.modality); setTab('facultyAvailability'); }
  function editFixed(f) { setEditingFixedId(f.id); setFixedName(f.name); setFixedDay(f.day); setFixedStart(f.startTime); setFixedEnd(f.endTime); setTab('fixedSchedules'); }
  async function generate() {
    if (!selectedId) return; setBusy(true);setError('');setResult(null);
    try { const data=await api(`/schedules/${encodeURIComponent(selectedId)}/generate`,{method:'POST',body:'{}'});setResult(data);await refreshConfigs(); }
    catch(e){setError(e.message);} finally{setBusy(false);}
  }
  const removeItem=(key,id)=>saveCollection(key,config[key].filter(x=>x.id!==id));
  const activeMeta=configs.find(x=>x.classScheduleId===selectedId);

  return <main className="dashboard-main generator-main">
    <section className="generator-heading"><div><div className="resource-eyebrow"><CalendarPlus size={13}/> CLASS SCHEDULING</div><h2>Generate Schedule</h2><p>Configure a timetable using the Scheduler Data saved in your active ClassScheduler.</p></div></section>
    {!selectedId ? <section className="generator-panel saved-classes-empty"><CalendarPlus size={22}/><span>Create a ClassScheduler first, then return here to configure its timetable.</span><button className="resource-primary-button" onClick={() => onNavigate?.('classSchedules')}><Plus size={14}/> Create ClassScheduler</button></section> : <>
    <section className="generator-panel" style={{marginBottom:18}}>
      <div className="saved-classes-heading"><div><h3><BookOpen size={15}/> Active ClassScheduler</h3><p>Generate Schedule loads reusable Scheduler Data from this existing academic workspace.</p></div><span className="selected-count">{configs.length} saved</span></div>
      <div className="generator-period" style={{alignItems:'end',flexWrap:'wrap'}}>
        <label style={{minWidth:280}}>Select ClassScheduler<select value={selectedId} onChange={e=>setSelectedId(e.target.value)}><option value="">Select a ClassScheduler</option>{configs.map(c=><option key={c.classScheduleId} value={c.classScheduleId}>{c.classScheduleId} · {c.academicYear} · {c.semester}</option>)}</select></label>
        {activeMeta && <p className="generator-hint">Active: <strong>{activeMeta.academicYear}</strong> · <strong>{activeMeta.semester}</strong> · {saveState}</p>}
      </div>
    </section>
      <div className="generator-tabs" role="tablist" aria-label="Schedule setup tabs">
        <button type="button" role="tab" aria-selected={tab==='subjectOfferings'} className={`generator-tab ${tab==='subjectOfferings'?'active':''}`} onClick={()=>setTab('subjectOfferings')}><BookOpen size={14}/> Build Subject Offerings</button>
        <button type="button" role="tab" aria-selected={tab==='facultyAvailability'} className={`generator-tab ${tab==='facultyAvailability'?'active':''}`} onClick={()=>setTab('facultyAvailability')}><CalendarPlus size={14}/> Faculty Availability</button>
        <button type="button" role="tab" aria-selected={tab==='fixedSchedules'} className={`generator-tab ${tab==='fixedSchedules'?'active':''}`} onClick={()=>setTab('fixedSchedules')}><Users size={14}/> Fixed Schedules</button>
        <button type="button" role="tab" aria-selected={tab==='review'} className={`generator-tab ${tab==='review'?'active':''}`} onClick={()=>setTab('review')}><CheckCircle2 size={14}/> Review & Generate</button>
      </div>
      {tab==='subjectOfferings' && <section className="generator-panel availability-editor">
        <div className="availability-editor-heading"><div><h3><Plus size={16}/> Add Subject Offering</h3><p>Choose a reusable subject, assign faculty, set weekly hours and select enrolled students.</p></div></div>
        <form onSubmit={addOffering} className="generator-layout" style={{gridTemplateColumns:'minmax(0,1fr) minmax(280px,.85fr)'}}>
          <div>
            <div className="generator-field"><label>Subject</label><select value={subjectId} onChange={e=>{setSubjectId(e.target.value);setFacultyId('');const found=masters.subjects.find(x=>(x.subjectId||x.subjectCode||x._id)===e.target.value);if(found)setWeeklyHours(String(found.weeklyHours||3));}}><option value="">Select a subject</option>{masters.subjects.map(s=><option key={s._id || s.subjectCode} value={s.subjectId || s.subjectCode || s._id}>{s.subjectCode} — {s.subjectName}</option>)}</select></div>
            <div className="generator-field"><label>Faculty</label><select value={facultyId} onChange={e=>setFacultyId(e.target.value)}><option value="">Select assigned faculty</option>{facultyForSubject(selectedSubject?.subjectCode || '').map(f=><option key={f._id} value={f.facultyId}>{f.name || `${f.firstName || ''} ${f.lastName || ''}`} ({f.facultyId})</option>)}</select></div>
            <div className="availability-fields-grid"><div className="generator-field"><label>Weekly Hours</label><input type="number" min="1" max="12" value={weeklyHours} onChange={e=>setWeeklyHours(e.target.value)}/></div><div className="generator-field"><label>Preferred Sessions (optional)</label><select value={preferredSessions} onChange={e=>setPreferredSessions(e.target.value)}><option value="">Engine decides</option><option value="1">1 session</option><option value="2">2 sessions</option><option value="3">3 sessions</option></select></div></div>
            <div className="generator-form-footer"><span><Info size={13}/> Rooms are assigned automatically.</span><button className="resource-primary-button" type="submit"><Plus size={14}/> {editingOfferingId?'Save Offering':'Add Offering'}</button></div>
          </div>
          <aside className="available-panel"><div className="available-heading"><div><h3><GraduationCap size={16}/> Enrolled Students</h3><p>Select the students in this offering.</p></div><span className="available-total">{cohorts.length}</span></div><label className="student-search"><Search size={14}/><input value={studentQuery} onChange={e=>setStudentQuery(e.target.value)} placeholder="Search student full name..."/></label><div className="available-student-list">{filteredStudents.map(s=><label className={`available-student ${cohorts.includes(s.name)?'is-selected':''}`} key={s.name}><input type="checkbox" checked={cohorts.includes(s.name)} onChange={()=>setCohorts(v=>v.includes(s.name)?v.filter(x=>x!==s.name):[...v,s.name])}/><span className="available-student-avatar"><UserRound size={13}/></span><span className="available-student-info"><strong>{s.name}</strong></span></label>)}{!filteredStudents.length&&<div className="available-empty">No student records found. Add students under Scheduler Data.</div>}</div></aside>
        </form>
      </section>}
      {tab==='facultyAvailability' && <section className="generator-panel availability-editor"><div className="availability-editor-heading"><div><h3><CalendarPlus size={16}/> Faculty Availability</h3><p>Availability is a hard scheduling constraint. Modality is taken from these entries.</p></div></div>
        <form className="availability-entry-form" onSubmit={addAvailability}><div className="generator-field"><label>Subject</label><select value={avSubject} onChange={e=>{setAvSubject(e.target.value);setAvFaculty('');}}><option value="">Select subject</option>{masters.subjects.map(s=><option key={s._id || s.subjectCode} value={s.subjectCode}>{s.subjectCode} — {s.subjectName}</option>)}</select></div><div className="generator-field"><label>Faculty Member</label><select value={avFaculty} onChange={e=>setAvFaculty(e.target.value)}><option value="">Select assigned faculty</option>{facultyForSubject(avSubject).map(f=><option key={f._id} value={f.facultyId}>{f.name || `${f.firstName || ''} ${f.lastName || ''}`} ({f.facultyId})</option>)}</select></div><div className="availability-fields-grid"><div className="generator-field"><label>Day</label><select value={avDay} onChange={e=>setAvDay(e.target.value)}>{DAYS.map(d=><option key={d}>{d}</option>)}</select></div><div className="generator-field"><label>Modality</label><select value={avModality} onChange={e=>setAvModality(e.target.value)}><option>Onsite</option><option>Online</option><option>Hybrid</option></select></div><div className="generator-field"><label>Start Time</label><input type="time" value={avStart} onChange={e=>setAvStart(e.target.value)}/></div><div className="generator-field"><label>End Time</label><input type="time" value={avEnd} onChange={e=>setAvEnd(e.target.value)}/></div></div><div className="availability-form-footer"><span><Info size={13}/> Add multiple days or time ranges.</span><button className="resource-primary-button"><Plus size={14}/> {editingAvailabilityId?'Save Availability':'Add Availability'}</button></div></form>
        <div className="faculty-availability-list">{config.facultyAvailability.map(a=><article className="faculty-availability-row" key={a.id}><div className="availability-day-chip">{a.day.slice(0,3)}</div><div className="availability-entry-details"><strong>{facultyName(a.facultyId)}</strong><small>{a.day} · {a.startTime}–{a.endTime}</small></div><span className={`modality-chip ${a.modality==='Online'?'online':'onsite'}`}>{a.modality}</span><button onClick={()=>editAvailability(a)} title="Edit availability">Edit</button><button onClick={()=>removeItem('facultyAvailability',a.id)} aria-label="Delete availability"><X size={15}/></button></article>)}</div>
      </section>}
      {tab==='fixedSchedules' && <section className="generator-panel availability-editor"><div className="availability-editor-heading"><div><h3><CalendarPlus size={16}/> Fixed Schedules</h3><p>Institution-wide time blocks. These prevent all classes from being scheduled during the selected period.</p></div></div><form className="availability-entry-form" onSubmit={addFixed}><div className="generator-field"><label>Event Name</label><input value={fixedName} onChange={e=>setFixedName(e.target.value)} placeholder="e.g. Chapel"/></div><div className="availability-fields-grid"><div className="generator-field"><label>Day</label><select value={fixedDay} onChange={e=>setFixedDay(e.target.value)}>{DAYS.map(d=><option key={d}>{d}</option>)}</select></div><div className="generator-field"><label>Start Time</label><input type="time" value={fixedStart} onChange={e=>setFixedStart(e.target.value)}/></div><div className="generator-field"><label>End Time</label><input type="time" value={fixedEnd} onChange={e=>setFixedEnd(e.target.value)}/></div></div><div className="availability-form-footer"><span><Info size={13}/> No faculty, room, or student assignment is needed.</span><button className="resource-primary-button"><Plus size={14}/> {editingFixedId?'Save Fixed Schedule':'Add Fixed Schedule'}</button></div></form><div className="faculty-availability-list">{config.fixedSchedules.map(f=><article className="faculty-availability-row" key={f.id}><div className="availability-day-chip">{f.day.slice(0,3)}</div><div className="availability-entry-details"><strong>{f.name}</strong><small>{f.day} · {f.startTime}–{f.endTime}</small></div>{!['FIX-CHAPEL','FIX-ASSEMBLY'].includes(f.id) && <><button onClick={()=>editFixed(f)} title="Edit fixed schedule">Edit</button><button onClick={()=>removeItem('fixedSchedules',f.id)} aria-label="Delete fixed schedule"><X size={15}/></button></>}</article>)}</div></section>}
      {tab==='review' && <section className="generator-panel saved-classes-panel"><div className="saved-classes-heading"><div><h3><CheckCircle2 size={15}/> Configuration Summary</h3><p>Changes are saved to the backend as you add or remove records.</p></div><span className="selected-count">{saveState}</span></div><div className="saved-class-list">
        <p>{config.subjectOfferings.length} subject offerings · {config.facultyAvailability.length} faculty availability entries · {masters.rooms.length} rooms · {config.fixedSchedules.length} fixed schedules</p>
        <h4>Subject Offerings</h4>
        {config.subjectOfferings.map(o=>{const subject=masters.subjects.find(x=>(x.subjectId||x.subjectCode)===o.subjectId);return <article className="saved-class-row" key={o.id}><div className="saved-class-icon"><BookOpen size={16}/></div><div className="saved-class-details"><strong>{subject?.subjectCode} — {subject?.subjectName || 'Subject'}</strong><small>{facultyName(o.facultyId)} · {o.weeklyHours} hours/week · {(o.cohorts || []).length} students · {o.preferredSessions || 'Flexible'} sessions</small><small>{(o.cohorts || []).join(' · ')}</small></div><button onClick={()=>editOffering(o)} title="Edit offering">Edit</button><button onClick={()=>removeItem('subjectOfferings',o.id)} title="Delete offering"><Trash2 size={15}/></button></article>})}
        <h4>Faculty Availability</h4>
        {config.facultyAvailability.map(entry=><article className="saved-class-row" key={entry.id}><div className="saved-class-icon"><CalendarPlus size={16}/></div><div className="saved-class-details"><strong>{facultyName(entry.facultyId)}</strong><small>{entry.subjectId} · {entry.day} · {entry.startTime}–{entry.endTime} · {entry.modality}</small></div></article>)}
        <h4>Available Rooms</h4>
        {masters.rooms.map(room=><article className="saved-class-row" key={room._id || room.roomId}><div className="saved-class-icon"><Users size={16}/></div><div className="saved-class-details"><strong>{room.roomName}</strong><small>{room.roomId} · Capacity {room.capacity}</small></div></article>)}
        <h4>Fixed Schedules</h4>
        {config.fixedSchedules.map(fixed=><article className="saved-class-row" key={fixed.id}><div className="saved-class-icon"><CalendarPlus size={16}/></div><div className="saved-class-details"><strong>{fixed.name}</strong><small>{fixed.day} · {fixed.startTime}–{fixed.endTime}</small></div></article>)}
        {validationIssues.length > 0 && <div className="generator-message" role="alert"><strong>Resolve these items before generating:</strong><ul>{validationIssues.map(issue=><li key={issue}>{issue}</li>)}</ul></div>}
      </div><div className="generator-form-footer"><span><Info size={13}/> {validationIssues.length ? `${validationIssues.length} item(s) need attention.` : 'Required configuration checks passed.'}</span><button className="resource-primary-button" onClick={generate} disabled={busy || validationIssues.length > 0}><WandSparkles size={14}/>{busy?'Working...':'Generate Timetable'}</button></div></section>}
      {result && <section className="generator-panel saved-classes-panel"><h3><CheckCircle2 size={16}/> Timetable generated · {result.runId}</h3><p>Validated by the v5 scheduling engine. You can find this run in Load Schedule.</p><TimetableGrid schedule={result.schedule || {}} /></section>}
    </>}
    {error && <div className="generator-message" role="alert">{error}</div>}
  </main>;
}
export default GenerateSchedule;
