import { useEffect, useState } from 'react';
import { CalendarDays, Plus, FolderOpen, Copy, Trash2, ArrowRight } from 'lucide-react';
import { api } from '../../api';

export default function ClassSchedulers({ onNavigate }) {
  const [items, setItems] = useState([]);
  const [academicYear, setAcademicYear] = useState('');
  const [semester, setSemester] = useState('');
  const [duplicateSource, setDuplicateSource] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function refresh() {
    const data = await api('/schedules');
    const rows = data.classSchedules || [];
    setItems(rows);
    const active = localStorage.getItem('gcc-active-class-schedule');
    if (!rows.some(row => row.classScheduleId === active) && rows[0]) {
      localStorage.setItem('gcc-active-class-schedule', rows[0].classScheduleId);
    }
  }
  useEffect(() => { refresh().catch(e => setError(e.message)); }, []);

  function validatePeriod() {
    if (!/^\d{4}-\d{4}$/.test(academicYear) || !semester) {
      setError('Enter an academic year in YYYY-YYYY format and select a semester.');
      return false;
    }
    return true;
  }
  async function create(e) {
    e.preventDefault();
    if (!validatePeriod()) return;
    setBusy(true); setError('');
    try {
      const data = await api('/schedules', { method: 'POST', body: JSON.stringify({ academicYear, semester }) });
      localStorage.setItem('gcc-active-class-schedule', data.classSchedule.classScheduleId);
      await refresh();
      setAcademicYear(''); setSemester('');
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  async function duplicate(item) {
    if (!validatePeriod()) return;
    setBusy(true); setError('');
    try {
      const data = await api(`/schedules/${encodeURIComponent(item.classScheduleId)}/duplicate`, { method: 'POST', body: JSON.stringify({ academicYear, semester }) });
      localStorage.setItem('gcc-active-class-schedule', data.classSchedule.classScheduleId);
      await refresh(); setDuplicateSource(''); setAcademicYear(''); setSemester('');
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  async function remove(item) {
    if (!window.confirm(`Delete ${item.classScheduleId} and all of its Scheduler Data and generated timetables?`)) return;
    try {
      await api(`/schedules/${encodeURIComponent(item.classScheduleId)}`, { method: 'DELETE' });
      if (localStorage.getItem('gcc-active-class-schedule') === item.classScheduleId) localStorage.removeItem('gcc-active-class-schedule');
      await refresh();
    } catch (err) { setError(err.message); }
  }
  function open(item, destination = 'subjects') {
    localStorage.setItem('gcc-active-class-schedule', item.classScheduleId);
    onNavigate?.(destination);
  }

  return <main className="dashboard-main resource-main">
    <section className="resource-heading"><div><div className="resource-eyebrow"><CalendarDays size={13}/> ACADEMIC WORKSPACES</div><h2>ClassSchedulers</h2><p>Create an academic workspace first. Its Scheduler Data is reused when you configure and generate a timetable.</p></div></section>
    <section className="resource-table-panel" style={{ marginBottom: 18 }}>
      <h3><Plus size={16}/> Create ClassScheduler</h3>
      <form onSubmit={create} className="generator-period" style={{ alignItems: 'end', flexWrap: 'wrap' }}>
        <label>Academic Year<input value={academicYear} onChange={e => setAcademicYear(e.target.value)} placeholder="YYYY-YYYY" pattern="[0-9]{4}-[0-9]{4}" required /></label>
        <label>Semester<select value={semester} onChange={e => setSemester(e.target.value)} required><option value="">Select semester</option><option>1st Semester</option><option>2nd Semester</option><option>Summer</option></select></label>
        <button className="resource-primary-button" type="submit" disabled={busy}><Plus size={14}/> Create Workspace</button>
      </form>
      {error && <p className="resource-form-error" role="alert">{error}</p>}
    </section>
    <section className="resource-table-panel">
      <div className="resource-table-header"><div><h3>Saved ClassSchedulers</h3><p>Open an existing workspace, duplicate it for another term, or delete it.</p></div><span className="selected-count">{items.length} saved</span></div>
      <div className="resource-table-scroll"><table className="resource-table"><thead><tr><th>ClassScheduler ID</th><th>Academic Year</th><th>Semester</th><th>Status</th><th>Actions</th></tr></thead><tbody>
        {items.map(item => <tr key={item.classScheduleId}><td><strong>{item.classScheduleId}</strong></td><td>{item.academicYear}</td><td>{item.semester}</td><td>{item.status || 'In Progress'}</td><td><div className="resource-row-actions"><button title="Open Scheduler Data" onClick={() => open(item, 'subjects')}><FolderOpen size={14}/></button><button title="Generate Schedule" onClick={() => open(item, 'generate')}><ArrowRight size={14}/></button><button title="Duplicate" onClick={() => { setDuplicateSource(item.classScheduleId); setError('Enter the new academic year and semester above, then click Duplicate below.'); }}><Copy size={14}/></button><button title="Delete" className="delete-action" onClick={() => remove(item)}><Trash2 size={14}/></button></div></td></tr>)}
        {!items.length && <tr><td colSpan="5"><div className="resource-empty"><CalendarDays size={22}/><strong>No ClassSchedulers yet</strong><p>Create one above before entering Scheduler Data.</p></div></td></tr>}
      </tbody></table></div>
      {duplicateSource && <div className="resource-modal-actions" style={{ paddingTop: 14 }}><span>Duplicate from {duplicateSource}</span><button className="resource-cancel-button" onClick={() => setDuplicateSource('')}>Cancel</button><button className="resource-primary-button" disabled={busy} onClick={() => { const source = items.find(x => x.classScheduleId === duplicateSource); if (source) duplicate(source); }}><Copy size={14}/> Duplicate ClassScheduler</button></div>}
    </section>
  </main>;
}
