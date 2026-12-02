import { useEffect, useState } from 'react';
import { CalendarDays, Plus, FolderOpen, Copy, Trash2, ArrowRight, X, Layers3 } from 'lucide-react';
import { api } from '../../api';

const emptyPeriod = { academicYear: '', semester: '' };

export default function ClassSchedulers({ onNavigate }) {
  const [items, setItems] = useState([]);
  const [period, setPeriod] = useState(emptyPeriod);
  const [duplicateSource, setDuplicateSource] = useState(null);
  const [duplicatePeriod, setDuplicatePeriod] = useState(emptyPeriod);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);

  async function refresh() {
    const data = await api('/schedules');
    const rows = data.classSchedules || [];
    setItems(rows);
    const active = localStorage.getItem('gcc-active-class-schedule');
    if (!rows.some(row => row.classScheduleId === active) && rows[0]) {
      localStorage.setItem('gcc-active-class-schedule', rows[0].classScheduleId);
    }
  }

  useEffect(() => {
    refresh().catch(err => setError(err.message)).finally(() => setLoading(false));
  }, []);

  function isValid(value) {
    return /^\d{4}-\d{4}$/.test(value.academicYear) && Boolean(value.semester);
  }

  async function create(event) {
    event.preventDefault();
    setError('');
    setSuccess('');
    if (!isValid(period)) {
      setError('Enter an academic year in YYYY-YYYY format and select a semester.');
      return;
    }
    setBusy(true);
    try {
      const data = await api('/schedules', {
        method: 'POST',
        body: JSON.stringify(period),
      });
      const newId = data.classSchedule.classScheduleId;
      localStorage.setItem('gcc-active-class-schedule', newId);
      setPeriod(emptyPeriod);
      await refresh();
      onNavigate?.('subjects');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function duplicate() {
    if (!duplicateSource) return;
    setError('');
    setSuccess('');
    if (!isValid(duplicatePeriod)) {
      setError('Enter the new academic year in YYYY-YYYY format and select a semester.');
      return;
    }
    setBusy(true);
    try {
      const data = await api(`/schedules/${encodeURIComponent(duplicateSource.classScheduleId)}/duplicate`, {
        method: 'POST',
        body: JSON.stringify(duplicatePeriod),
      });
      const newId = data.classSchedule.classScheduleId;
      localStorage.setItem('gcc-active-class-schedule', newId);
      setDuplicateSource(null);
      setDuplicatePeriod(emptyPeriod);
      await refresh();
      onNavigate?.('subjects');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(item) {
    const confirmed = window.confirm(`Delete ${item.classScheduleId} and all of its Scheduler Data and generated timetables?`);
    if (!confirmed) return;
    setError('');
    setSuccess('');
    try {
      await api(`/schedules/${encodeURIComponent(item.classScheduleId)}`, { method: 'DELETE' });
      if (localStorage.getItem('gcc-active-class-schedule') === item.classScheduleId) {
        localStorage.removeItem('gcc-active-class-schedule');
      }
      await refresh();
      setSuccess(`${item.classScheduleId} was deleted.`);
    } catch (err) {
      setError(err.message);
    }
  }

  function open(item, destination = 'subjects') {
    localStorage.setItem('gcc-active-class-schedule', item.classScheduleId);
    onNavigate?.(destination);
  }

  return (
    <main className="dashboard-main resource-main">
      <section className="resource-heading">
        <div>
          <div className="resource-eyebrow"><Layers3 size={13} /> SCHEDULER DATA WORKSPACE</div>
          <h2>Scheduler Data</h2>
          <p>Create a ClassScheduler first, then maintain its subjects, students, faculty, and rooms. Each workspace keeps its data separate.</p>
        </div>
      </section>

      <section className="resource-table-panel scheduler-create-panel">
        <div className="resource-table-header">
          <div><h3><Plus size={16} /> Create ClassScheduler</h3><p>The system generates the ClassScheduler ID from the selected academic year and semester.</p></div>
        </div>
        <form onSubmit={create} className="scheduler-period-form">
          <label className="resource-field"><span>Academic Year</span><input value={period.academicYear} onChange={e => setPeriod(v => ({ ...v, academicYear: e.target.value }))} placeholder="2026-2027" pattern="[0-9]{4}-[0-9]{4}" required /></label>
          <label className="resource-field"><span>Semester</span><select value={period.semester} onChange={e => setPeriod(v => ({ ...v, semester: e.target.value }))} required><option value="">Select semester</option><option>1st Semester</option><option>2nd Semester</option><option>Summer</option></select></label>
          <button className="resource-primary-button" type="submit" disabled={busy}><Plus size={14} /> Create ClassScheduler</button>
        </form>
      </section>

      {error && <p className="resource-form-error" role="alert">{error}</p>}
      {success && <p className="resource-success-message" role="status">{success}</p>}

      <section className="resource-table-panel">
        <div className="resource-table-header">
          <div><h3>Existing ClassSchedulers</h3><p>Open an existing academic workspace, duplicate its data for another term, or delete it.</p></div>
          <span className="selected-count">{items.length} saved</span>
        </div>
        <div className="resource-table-scroll">
          <table className="resource-table">
            <thead><tr><th>ClassScheduler ID</th><th>Academic Year</th><th>Semester</th><th>Status</th><th>Actions</th></tr></thead>
            <tbody>
              {loading ? <tr><td colSpan="5">Loading ClassSchedulers...</td></tr> : items.map(item => (
                <tr key={item.classScheduleId}>
                  <td><strong>{item.classScheduleId}</strong></td>
                  <td>{item.academicYear || '—'}</td>
                  <td>{item.semester || '—'}</td>
                  <td>{item.status || 'In Progress'}</td>
                  <td><div className="resource-row-actions">
                    <button title="Open Scheduler Data" onClick={() => open(item, 'subjects')}><FolderOpen size={14} /></button>
                    <button title="Open Generate Schedule" onClick={() => open(item, 'generate')}><ArrowRight size={14} /></button>
                    <button title="Duplicate ClassScheduler" onClick={() => { setDuplicateSource(item); setDuplicatePeriod(emptyPeriod); setError(''); }}><Copy size={14} /></button>
                    <button title="Delete ClassScheduler" className="delete-action" onClick={() => remove(item)}><Trash2 size={14} /></button>
                  </div></td>
                </tr>
              ))}
              {!loading && !items.length && <tr><td colSpan="5"><div className="resource-empty"><CalendarDays size={22} /><strong>No ClassSchedulers yet</strong><p>Create an academic workspace above to start entering Scheduler Data.</p></div></td></tr>}
            </tbody>
          </table>
        </div>
      </section>

      {duplicateSource && <div className="resource-modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) setDuplicateSource(null); }}>
        <section className="resource-modal" role="dialog" aria-modal="true" aria-labelledby="duplicate-title">
          <div className="resource-modal-header"><div><span className="resource-modal-icon"><Copy size={17} /></span><div><h3 id="duplicate-title">Duplicate {duplicateSource.classScheduleId}</h3><p>Copy its Scheduler Data into a new academic workspace.</p></div></div><button className="resource-modal-close" onClick={() => setDuplicateSource(null)} aria-label="Close"><X size={18} /></button></div>
          <form onSubmit={event => { event.preventDefault(); duplicate(); }}>
            <div className="resource-form-grid">
              <label className="resource-field"><span>New Academic Year</span><input value={duplicatePeriod.academicYear} onChange={e => setDuplicatePeriod(v => ({ ...v, academicYear: e.target.value }))} placeholder="2027-2028" pattern="[0-9]{4}-[0-9]{4}" required /></label>
              <label className="resource-field"><span>New Semester</span><select value={duplicatePeriod.semester} onChange={e => setDuplicatePeriod(v => ({ ...v, semester: e.target.value }))} required><option value="">Select semester</option><option>1st Semester</option><option>2nd Semester</option><option>Summer</option></select></label>
            </div>
            <div className="resource-modal-actions"><button type="button" className="resource-cancel-button" onClick={() => setDuplicateSource(null)}>Cancel</button><button type="submit" className="resource-primary-button" disabled={busy}><Copy size={14} /> Duplicate Data</button></div>
          </form>
        </section>
      </div>}
    </main>
  );
}
