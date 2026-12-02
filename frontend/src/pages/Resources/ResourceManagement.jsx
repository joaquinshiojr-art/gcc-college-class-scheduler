import { useEffect, useMemo, useState } from 'react';
import { Plus, Search, Pencil, Trash2, X, Users, GraduationCap, DoorOpen, Save, Layers3, BookOpen } from 'lucide-react';
import './ResourceManagement.css';
import { api } from '../../api';

const configs = {
  students: {
    title: 'Students', singular: 'Student', description: 'Maintain the full student names used when enrolling students in subjects.', icon: GraduationCap,
    fields: [{ name: 'name', label: 'Full Name', placeholder: 'e.g. Acuna, Chin Elizabeth G.', required: true }],
    columns: ['name'], labels: ['Full Name'], unique: 'name',
  },
  faculty: {
    title: 'Faculty', singular: 'Faculty Member', description: 'Maintain faculty IDs and full names. Availability is configured in Generate Schedule.', icon: Users,
    fields: [
      { name: 'facultyId', label: 'Faculty ID', placeholder: 'e.g. FAC016', required: true },
      { name: 'name', label: 'Full Name', placeholder: 'e.g. Tsai, Tsung Han Mr.', required: true },
    ],
    columns: ['facultyId', 'name'], labels: ['Faculty ID', 'Full Name'], unique: 'facultyId',
  },
  subjects: {
    title: 'Subjects', singular: 'Subject', description: 'Create the subject record using its code and name. Weekly hours, students, and faculty are configured later in Generate Schedule.', icon: BookOpen,
    fields: [
      { name: 'subjectCode', label: 'Subject Code', placeholder: 'e.g. LAN201', required: true },
      { name: 'subjectName', label: 'Subject Name', placeholder: 'e.g. Mandarin 1 / Level 1', required: true },
    ],
    columns: ['subjectCode', 'subjectName'], labels: ['Subject Code', 'Subject Name'], unique: 'subjectCode',
  },
  rooms: {
    title: 'Rooms', singular: 'Room', description: 'Maintain room numbers, capacities, and room types available to the scheduler.', icon: DoorOpen,
    fields: [
      { name: 'roomId', label: 'Room ID', placeholder: 'e.g. ROOM001', required: true },
      { name: 'roomNumber', label: 'Room Number', placeholder: 'e.g. 411', required: true },
      { name: 'capacity', label: 'Capacity', type: 'number', placeholder: 'e.g. 40', required: true },
      { name: 'type', label: 'Room Type', placeholder: 'e.g. Lecture Room', required: true },
    ],
    columns: ['roomId', 'roomNumber', 'capacity', 'type'], labels: ['Room ID', 'Room Number', 'Capacity', 'Type'], unique: 'roomId',
  },
};

const emptyForm = fields => Object.fromEntries(fields.map(field => [field.name, '']));
const recordKey = (type, record) => type === 'students' ? record.name : type === 'subjects' ? record.subjectCode : type === 'faculty' ? record.facultyId : record.roomId;

function ResourceManagement({ type = 'students', onNavigate }) {
  const config = configs[type] || configs.students;
  const [records, setRecords] = useState([]);
  const [schedules, setSchedules] = useState([]);
  const [selectedId, setSelectedId] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [query, setQuery] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(() => emptyForm(config.fields));
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let active = true;
    api('/schedules').then(data => {
      if (!active) return;
      const list = data.classSchedules || [];
      setSchedules(list);
      const saved = localStorage.getItem('gcc-active-class-schedule');
      setSelectedId(list.some(row => row.classScheduleId === saved) ? saved : list[0]?.classScheduleId || '');
    }).catch(err => active && setError(err.message)).finally(() => active && setLoading(false));
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!selectedId) {
      setRecords([]);
      setLoading(false);
      return undefined;
    }
    let active = true;
    setLoading(true);
    setError('');
    localStorage.setItem('gcc-active-class-schedule', selectedId);
    api(`/scheduler-data/${type}?classScheduleId=${encodeURIComponent(selectedId)}`)
      .then(data => { if (active) setRecords(data[type] || []); })
      .catch(err => { if (active) setError(err.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [type, selectedId]);

  useEffect(() => {
    setForm(emptyForm(config.fields));
    setShowForm(false);
    setEditingId(null);
    setQuery('');
  }, [type]);

  const filteredRecords = useMemo(() => records.filter(record =>
    Object.values(record).some(value => String(Array.isArray(value) ? value.join(', ') : value ?? '').toLowerCase().includes(query.toLowerCase()))
  ), [records, query]);

  function openAddForm() {
    setEditingId(null);
    setForm(emptyForm(config.fields));
    setError('');
    setNotice('');
    setShowForm(true);
  }

  function openEditForm(record) {
    setEditingId(recordKey(type, record));
    setForm({ ...emptyForm(config.fields), ...Object.fromEntries(config.fields.map(field => [field.name, record[field.name] ?? ''])) });
    setError('');
    setNotice('');
    setShowForm(true);
  }

  async function saveRecord(event) {
    event.preventDefault();
    setError('');
    setNotice('');
    if (!selectedId) {
      setError('Create or select a ClassScheduler first.');
      return;
    }
    const missing = config.fields.find(field => field.required && !String(form[field.name] ?? '').trim());
    if (missing) {
      setError(`${missing.label} is required.`);
      return;
    }
    const payload = { ...form };
    if (type === 'rooms') payload.capacity = Number(form.capacity);
    const suffix = `?classScheduleId=${encodeURIComponent(selectedId)}`;
    const path = editingId
      ? `/scheduler-data/${type}/${encodeURIComponent(editingId)}${suffix}`
      : `/scheduler-data/${type}${suffix}`;
    setSaving(true);
    try {
      await api(path, {
        method: editingId ? 'PUT' : 'POST',
        body: JSON.stringify({ record: payload }),
      });
      const data = await api(`/scheduler-data/${type}${suffix}`);
      setRecords(data[type] || []);
      setShowForm(false);
      setEditingId(null);
      setForm(emptyForm(config.fields));
      setNotice(`${config.singular} ${editingId ? 'updated' : 'saved'} successfully.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function deleteRecord(record) {
    const name = record[config.unique];
    if (!window.confirm(`Delete ${config.singular.toLowerCase()} ${name}?`)) return;
    setError('');
    setNotice('');
    try {
      await api(`/scheduler-data/${type}/${encodeURIComponent(recordKey(type, record))}?classScheduleId=${encodeURIComponent(selectedId)}`, { method: 'DELETE' });
      setRecords(current => current.filter(item => recordKey(type, item) !== recordKey(type, record)));
      setNotice(`${config.singular} deleted.`);
    } catch (err) {
      setError(err.message);
    }
  }

  const Icon = config.icon;
  const activeSchedule = schedules.find(item => item.classScheduleId === selectedId);

  return (
    <main className="dashboard-main resource-main">
      <section className="resource-heading">
        <div>
          <div className="resource-eyebrow"><Layers3 size={13} /> SCHEDULER DATA</div>
          <h2>{config.title}</h2>
          <p>{config.description}</p>
        </div>
        <button className="resource-primary-button" onClick={openAddForm} disabled={!selectedId}><Plus size={15} /> Add {config.singular}</button>
      </section>

      <section className="resource-table-panel resource-schedule-selector">
        <label className="resource-field"><span>Active ClassScheduler</span>
          <select value={selectedId} onChange={event => { setSelectedId(event.target.value); localStorage.setItem('gcc-active-class-schedule', event.target.value); }}>
            <option value="">Select a ClassScheduler</option>
            {schedules.map(item => <option key={item.classScheduleId} value={item.classScheduleId}>{item.semester} · AY {item.academicYear} · {item.classScheduleId}</option>)}
          </select>
        </label>
        {activeSchedule && <div className="resource-schedule-context"><strong>{activeSchedule.semester} | AY {activeSchedule.academicYear}</strong><span>ClassScheduler ID: {activeSchedule.classScheduleId}</span></div>}
        {!loading && !schedules.length && <p className="resource-empty-note">Create a ClassScheduler before adding resources. <button type="button" onClick={() => onNavigate?.('schedulerData')}>Open Scheduler Data</button></p>}
      </section>

      {error && !showForm && <p role="alert" className="resource-form-error">{error}</p>}
      {notice && <p role="status" className="resource-success-message">{notice}</p>}

      <section className="resource-summary-grid">
        <article className="resource-summary-card"><span className="resource-summary-icon"><Icon size={17} /></span><div><small>Total {config.title}</small><strong>{records.length}</strong></div></article>
        <article className="resource-summary-card"><span className="resource-summary-icon"><Users size={17} /></span><div><small>Records displayed</small><strong>{filteredRecords.length}</strong></div></article>
      </section>

      <section className="resource-table-panel">
        <div className="resource-table-header">
          <div><h3>Saved {config.title}</h3><p>View, update, or remove records in the selected ClassScheduler.</p></div>
          <label className="resource-search"><Search size={14} /><input value={query} onChange={event => setQuery(event.target.value)} placeholder={`Search ${config.title.toLowerCase()}...`} /></label>
        </div>
        <div className="resource-table-scroll">
          <table className="resource-table">
            <thead><tr>{config.labels.map(label => <th key={label}>{label}</th>)}<th className="actions-heading">Actions</th></tr></thead>
            <tbody>
              {loading ? <tr><td colSpan={config.labels.length + 1}>Loading records...</td></tr> : filteredRecords.length ? filteredRecords.map(record => (
                <tr key={recordKey(type, record)}>
                  {config.columns.map(column => <td key={column}>{column === 'capacity' ? `${record[column]} seats` : record[column] || '—'}</td>)}
                  <td><div className="resource-row-actions"><button title="Edit" onClick={() => openEditForm(record)}><Pencil size={14} /></button><button title="Delete" className="delete-action" onClick={() => deleteRecord(record)}><Trash2 size={14} /></button></div></td>
                </tr>
              )) : <tr><td colSpan={config.labels.length + 1}><div className="resource-empty"><span><Icon size={22} /></span><strong>{query ? 'No matching records found' : `No ${config.title.toLowerCase()} added yet`}</strong><p>{query ? 'Try a different search term.' : `Add the first ${config.singular.toLowerCase()} to this ClassScheduler.`}</p>{!query && <button onClick={openAddForm} disabled={!selectedId}><Plus size={14} /> Add {config.singular}</button>}</div></td></tr>}
            </tbody>
          </table>
        </div>
        <div className="resource-table-footer">Showing {filteredRecords.length} of {records.length} records</div>
      </section>

      {showForm && <div className="resource-modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) setShowForm(false); }}>
        <section className="resource-modal" role="dialog" aria-modal="true" aria-labelledby="resource-modal-title">
          <div className="resource-modal-header"><div><span className="resource-modal-icon"><Icon size={17} /></span><div><h3 id="resource-modal-title">{editingId ? `Edit ${config.singular}` : `Add ${config.singular}`}</h3><p>Enter the record details below.</p></div></div><button className="resource-modal-close" onClick={() => setShowForm(false)} aria-label="Close"><X size={18} /></button></div>
          <form onSubmit={saveRecord}>
            <div className="resource-form-grid">{config.fields.map(field => <label className="resource-field" key={field.name}><span>{field.label}{field.required && <b> *</b>}</span><input type={field.type || 'text'} min={field.type === 'number' ? 1 : undefined} value={form[field.name]} onChange={event => setForm(current => ({ ...current, [field.name]: event.target.value }))} placeholder={field.placeholder} required={field.required} /></label>)}</div>
            {error && <p className="resource-form-error" role="alert">{error}</p>}
            <div className="resource-modal-actions"><button type="button" className="resource-cancel-button" onClick={() => setShowForm(false)}>Cancel</button><button type="submit" className="resource-primary-button" disabled={saving}><Save size={14} />{saving ? 'Saving...' : editingId ? 'Save Changes' : `Save ${config.singular}`}</button></div>
          </form>
        </section>
      </div>}
    </main>
  );
}

export default ResourceManagement;
