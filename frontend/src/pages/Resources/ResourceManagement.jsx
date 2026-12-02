import { useEffect, useMemo, useState } from 'react';
import { Plus, Search, Pencil, Trash2, X, Users, GraduationCap, DoorOpen, Save, Layers3, BookOpen } from 'lucide-react';
import './ResourceManagement.css';
import { api } from '../../api';

const configs = {
  students: { title: 'Build Students', singular: 'Student', description: 'Add the full student names used by the scheduling system.', icon: GraduationCap,
    fields: [{ name: 'name', label: 'Full Name', placeholder: 'e.g. Acuna, Chin Elizabeth G.', required: true }],
    columns: ['name'], labels: ['Full Name'], unique: 'name' },
  faculty: { title: 'Build Faculty', singular: 'Faculty', description: 'Manage faculty members and the subjects they are assigned to teach.', icon: Users,
    fields: [
      { name: 'facultyId', label: 'Faculty ID', placeholder: 'e.g. FAC016', required: true },
      { name: 'name', label: 'Full Name', placeholder: 'e.g. Tsai, Tsung Han Mr.', required: true },
      { name: 'subjectAssignmentsText', label: 'Assigned Subject Codes', placeholder: 'LAN201, LAN202', required: false }
    ], columns: ['facultyId', 'name', 'subjectAssignments'], labels: ['Faculty ID', 'Full Name', 'Subject Assignments'], unique: 'facultyId' },
  subjects: { title: 'Build Subjects', singular: 'Subject', description: 'Create subjects using only the subject code, name, and hours per week.', icon: BookOpen,
    fields: [
      { name: 'subjectCode', label: 'Subject Code', placeholder: 'e.g. LAN201', required: true },
      { name: 'subjectName', label: 'Subject Name', placeholder: 'e.g. Mandarin 1 / Level 1', required: true },
      { name: 'weeklyHours', label: 'Hours Per Week', type: 'number', placeholder: 'e.g. 3', required: true }
    ], columns: ['subjectCode', 'subjectName', 'weeklyHours'], labels: ['Subject Code', 'Subject Name', 'Hours / Week'], unique: 'subjectCode' },
  rooms: { title: 'Build Rooms', singular: 'Room', description: 'Manage rooms available for onsite classes.', icon: DoorOpen,
    fields: [
      { name: 'roomId', label: 'Room ID', placeholder: 'e.g. ROOM411', required: true },
      { name: 'roomName', label: 'Room Name', placeholder: 'e.g. Room 411', required: true },
      { name: 'capacity', label: 'Room Capacity', type: 'number', placeholder: 'e.g. 40', required: true },
          ], columns: ['roomId', 'roomName', 'capacity'], labels: ['Room ID', 'Room Name', 'Capacity'], unique: 'roomId' }
};
const emptyForm = (fields) => Object.fromEntries(fields.map((field) => [field.name, '']));

function ResourceManagement({ type = 'students' }) {
  const config = configs[type] || configs.students;
  const [records, setRecords] = useState([]);
  const [schedules, setSchedules] = useState([]);
  const [selectedId, setSelectedId] = useState('');
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(() => emptyForm(config.fields));
  const [error, setError] = useState('');
  useEffect(() => {
    api('/schedules').then((data) => {
      const list = data.classSchedules || []; setSchedules(list);
      const saved = localStorage.getItem('gcc-active-class-schedule');
      setSelectedId(list.some(x => x.classScheduleId === saved) ? saved : list[0]?.classScheduleId || '');
    }).catch((err) => setError(err.message));
  }, []);
  useEffect(() => {
    if (!selectedId) { setRecords([]); setLoading(false); return; }
    let active = true; setLoading(true);
    api(`/master/${type}?classScheduleId=${encodeURIComponent(selectedId)}`).then((data) => active && setRecords(data[type] || [])).catch((err) => active && setError(err.message)).finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [type, selectedId]);
  useEffect(() => { setForm(emptyForm(config.fields)); setShowForm(false); setEditingId(null); setQuery(''); }, [type]);
  const filteredRecords = useMemo(() => records.filter((record) => Object.values(record).some((value) => String(Array.isArray(value) ? value.join(', ') : value).toLowerCase().includes(query.toLowerCase()))), [records, query]);
  function openAddForm() { setEditingId(null); setForm(emptyForm(config.fields)); setError(''); setShowForm(true); }
  function recordKey(record) { return type === 'students' ? record.name : record._id; }
  function openEditForm(record) {
    setEditingId(recordKey(record));
    setForm({ ...emptyForm(config.fields), ...Object.fromEntries(config.fields.map((field) => [field.name, field.name === 'subjectAssignmentsText' ? (record.subjectAssignments || []).join(', ') : record[field.name] ?? ''])) });
    setError(''); setShowForm(true);
  }
  function saveRecord(event) {
    event.preventDefault();
    if (!selectedId) { setError('Create or select a ClassScheduler first.'); return; }
    const missing = config.fields.find((field) => field.required && !String(form[field.name] ?? '').trim());
    if (missing) { setError(`${missing.label} is required.`); return; }
    const key = config.unique;
    if (records.some((record) => String(record[key]).toLowerCase() === String(form[key]).toLowerCase() && recordKey(record) !== editingId)) { setError(`${key} already exists in this ClassScheduler.`); return; }
    const payload = { ...form };
    if (type === 'faculty') { payload.subjectAssignments = String(form.subjectAssignmentsText || '').split(',').map(x => x.trim().toUpperCase()).filter(Boolean); delete payload.subjectAssignmentsText; }
    if (type === 'subjects') payload.weeklyHours = Number(form.weeklyHours);
    if (type === 'rooms') payload.capacity = Number(form.capacity);
    const suffix = `?classScheduleId=${encodeURIComponent(selectedId)}`;
    const request = editingId ? api(`/master/${type}/${encodeURIComponent(editingId)}${suffix}`, { method: 'PUT', body: JSON.stringify({ record: payload }) }) : api(`/master/${type}${suffix}`, { method: 'POST', body: JSON.stringify({ record: payload }) });
    request.then(() => api(`/master/${type}${suffix}`)).then((data) => { setRecords(data[type] || []); setShowForm(false); setEditingId(null); setForm(emptyForm(config.fields)); setError(''); }).catch((err) => setError(err.message));
  }
  function deleteRecord(record) {
    if (window.confirm(`Delete ${config.singular.toLowerCase()} ${record[config.unique]}?`)) api(`/master/${type}/${encodeURIComponent(recordKey(record))}?classScheduleId=${encodeURIComponent(selectedId)}`, { method: 'DELETE' }).then(() => setRecords((current) => current.filter((item) => recordKey(item) !== recordKey(record)))).catch((err) => setError(err.message));
  }
  const Icon = config.icon;
  return <main className="dashboard-main resource-main">
    <section className="resource-heading"><div><div className="resource-eyebrow"><Layers3 size={13}/> RESOURCE MANAGEMENT</div><h2>{config.title}</h2><p>{config.description}</p></div><button className="resource-primary-button" onClick={openAddForm} disabled={!selectedId}><Plus size={15}/> Add {config.singular}</button></section>
    <section className="resource-table-panel" style={{marginBottom:16}}><label className="resource-field"><span>Active ClassScheduler</span><select value={selectedId} onChange={e => { setSelectedId(e.target.value); localStorage.setItem('gcc-active-class-schedule', e.target.value); }}><option value="">Select a ClassScheduler</option>{schedules.map(x => <option key={x.classScheduleId} value={x.classScheduleId}>{x.classScheduleId} · {x.academicYear} · {x.semester}</option>)}</select></label>{!schedules.length && <p>Create a ClassScheduler first, then select it here before adding Scheduler Data.</p>}</section>
    <section className="resource-summary-grid"><article className="resource-summary-card"><span className="resource-summary-icon"><Icon size={17}/></span><div><small>Total {type === 'faculty' ? 'Faculty' : type === 'rooms' ? 'Rooms' : type === 'subjects' ? 'Subjects' : 'Students'}</small><strong>{records.length}</strong></div></article><article className="resource-summary-card"><span className="resource-summary-icon"><Users size={17}/></span><div><small>Records displayed</small><strong>{filteredRecords.length}</strong></div></article></section>
    <section className="resource-table-panel"><div className="resource-table-header"><div><h3>Registered {type === 'faculty' ? 'Faculty' : type === 'rooms' ? 'Rooms' : type === 'subjects' ? 'Subjects' : 'Students'}</h3><p>View, update, or remove saved records.</p></div><label className="resource-search"><Search size={14}/><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder={`Search ${type}...`}/></label></div>
      <div className="resource-table-scroll"><table className="resource-table"><thead><tr>{config.labels.map((label) => <th key={label}>{label}</th>)}<th className="actions-heading">Actions</th></tr></thead><tbody>
        {loading ? <tr><td colSpan={config.labels.length + 1}>Loading records...</td></tr> : filteredRecords.length ? filteredRecords.map((record) => <tr key={recordKey(record)}>{config.columns.map((column) => <td key={column}>{column === 'weeklyHours' ? `${record[column]} hrs` : column === 'subjectAssignments' ? (record[column] || []).join(', ') || '—' : record[column] || '—'}</td>)}<td><div className="resource-row-actions"><button title="Edit" onClick={() => openEditForm(record)}><Pencil size={14}/></button><button title="Delete" className="delete-action" onClick={() => deleteRecord(record)}><Trash2 size={14}/></button></div></td></tr>) : <tr><td colSpan={config.labels.length + 1}><div className="resource-empty"><span><Icon size={22}/></span><strong>{query ? 'No matching records found' : `No ${type} added yet`}</strong><p>{query ? 'Try a different search term.' : `Start by adding your first ${config.singular.toLowerCase()} record.`}</p>{!query && <button onClick={openAddForm} disabled={!selectedId}><Plus size={14}/> Add {config.singular}</button>}</div></td></tr>}
      </tbody></table></div><div className="resource-table-footer">Showing {filteredRecords.length} of {records.length} records</div>
    </section>
    {showForm && <div className="resource-modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setShowForm(false); }}><section className="resource-modal" role="dialog" aria-modal="true" aria-labelledby="resource-modal-title"><div className="resource-modal-header"><div><span className="resource-modal-icon"><Icon size={17}/></span><div><h3 id="resource-modal-title">{editingId ? `Edit ${config.singular}` : `Add ${config.singular}`}</h3><p>Enter the information below.</p></div></div><button className="resource-modal-close" onClick={() => setShowForm(false)} aria-label="Close"><X size={18}/></button></div>
      <form onSubmit={saveRecord}><div className="resource-form-grid">{config.fields.map((field) => <label className="resource-field" key={field.name}><span>{field.label}{field.required && <b> *</b>}</span><input type={field.type || 'text'} min={field.type === 'number' ? 1 : undefined} value={form[field.name]} onChange={(event) => setForm((current) => ({ ...current, [field.name]: event.target.value }))} placeholder={field.placeholder} required={field.required}/></label>)}</div>{error && <p className="resource-form-error">{error}</p>}<div className="resource-modal-actions"><button type="button" className="resource-cancel-button" onClick={() => setShowForm(false)}>Cancel</button><button type="submit" className="resource-primary-button"><Save size={14}/>{editingId ? 'Save Changes' : `Save ${config.singular}`}</button></div></form>
    </section></div>}
    {error && !showForm && <p role="alert" className="resource-form-error">{error}</p>}
  </main>;
}
export default ResourceManagement;
