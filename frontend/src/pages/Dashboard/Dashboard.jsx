
import {
  LayoutDashboard,
  CalendarDays,
  FolderOpen,
  ClipboardList,
  Trash2,
  Download,
  Settings,
  LogOut,
  Search,
  Bell,
  DoorOpen,
  Users,
  BookOpen,
  GraduationCap,
  Activity,
  CalendarPlus,
  ChevronDown,
  ChevronRight,
} from 'lucide-react';
import ResourceManagement from '../Resources/ResourceManagement';
import GenerateSchedule from '../GenerateSchedule/GenerateSchedule';
import ClassSchedulers from '../ClassSchedulers/ClassSchedulers';
import { LoadSchedule, DeleteSchedule, ExportSchedule, SettingsPage } from '../SchedulerPages';

import { useEffect, useState } from 'react';
import { api } from '../../api';
import './Dashboard.css';

function Dashboard({ onLogout, page = 'dashboard', onNavigate, user }) {
  const [presetsOpen, setPresetsOpen] = useState(['students', 'faculty', 'rooms', 'subjects'].includes(page));
  const [summary, setSummary] = useState({});
  useEffect(() => { (async () => { try { const schedules = await api('/schedules'); const list = schedules.classSchedules || []; const active = localStorage.getItem('gcc-active-class-schedule') || list[0]?.classScheduleId; const entries = active ? await Promise.all(['students','faculty','rooms','subjects'].map(async k => [k, (await api(`/master/${k}?classScheduleId=${encodeURIComponent(active)}`))[k]?.length || 0])) : ['students','faculty','rooms','subjects'].map(k => [k, 0]); const generated = await api('/generated'); setSummary({ ...Object.fromEntries(entries), saved: list.length, generated: generated.generatedSchedules?.length || 0 }); } catch {} })(); }, []);
  const stats = [{ title: 'Total Rooms', value: summary.rooms ?? '—', icon: DoorOpen }, { title: 'Total Faculty', value: summary.faculty ?? '—', icon: Users }, { title: 'Total Subjects', value: summary.subjects ?? '—', icon: BookOpen }, { title: 'Total Students', value: summary.students ?? '—', icon: GraduationCap }, { title: 'Saved Configurations', value: summary.saved ?? '—', icon: CalendarDays }, { title: 'Generated Timetables', value: summary.generated ?? '—', icon: Activity }];
  const pageTitles = { dashboard: 'Dashboard', classSchedules: 'ClassSchedulers', generate: 'Generate Schedule', students: 'Build Students', faculty: 'Build Faculty', rooms: 'Build Rooms', subjects: 'Build Subjects', load: 'Load Schedule', delete: 'Delete Schedule', export: 'Export', settings: 'Settings' };
  const currentTitle = pageTitles[page] || 'Dashboard';
  return (
    <div className="dashboard-page">

      {/* Sidebar */}
      <aside className="dashboard-sidebar">

        <div className="dashboard-brand">
          <img
            className="dashboard-logo"
            src="https://www.gcc.edu.ph/assets/img/themes/gcc_logo.png"
            alt="Grace Christian College logo"
            onError={(e) => {
              e.currentTarget.style.display = 'none';
            }}
          />

          <h2>Grace Christian College</h2>
          <p>Class Scheduling System</p>
        </div>

        <nav className="dashboard-nav">

          <button className={`nav-item ${page === 'dashboard' ? 'active' : ''}`} onClick={() => onNavigate?.('dashboard')}>
            <LayoutDashboard className="nav-icon" />
            Dashboard
          </button>

          <button className={`nav-item ${page === 'classSchedules' ? 'active' : ''}`} onClick={() => onNavigate?.('classSchedules')}>
            <CalendarDays className="nav-icon" />
            ClassSchedulers
          </button>

          <button className={`nav-item ${page === 'generate' ? 'active' : ''}`} onClick={() => onNavigate?.('generate')}>
            <CalendarPlus className="nav-icon" />
            Generate Schedule
          </button>

          <button className={`nav-item ${page === 'load' ? 'active' : ''}`} onClick={() => onNavigate?.('load')}>
            <FolderOpen className="nav-icon" />
            Load Schedule
          </button>

          <button className={`nav-item ${['students', 'faculty', 'rooms', 'subjects'].includes(page) ? 'active' : ''}`} onClick={() => setPresetsOpen((open) => !open)} aria-expanded={presetsOpen}>
            <ClipboardList className="nav-icon" />
            <span>Scheduler Data</span>
            {presetsOpen ? <ChevronDown className="nav-chevron" /> : <ChevronRight className="nav-chevron" />}
          </button>

          {presetsOpen && <div className="preset-subnav">
            <button className={`nav-item preset-nav-item ${page === 'subjects' ? 'active' : ''}`} onClick={() => onNavigate?.('subjects')}><BookOpen className="nav-icon" />Subjects</button>
            <button className={`nav-item preset-nav-item ${page === 'students' ? 'active' : ''}`} onClick={() => onNavigate?.('students')}><GraduationCap className="nav-icon" />Students</button>
            <button className={`nav-item preset-nav-item ${page === 'faculty' ? 'active' : ''}`} onClick={() => onNavigate?.('faculty')}><Users className="nav-icon" />Faculty</button>
            <button className={`nav-item preset-nav-item ${page === 'rooms' ? 'active' : ''}`} onClick={() => onNavigate?.('rooms')}><DoorOpen className="nav-icon" />Rooms</button>
          </div>}

          <button className={`nav-item ${page === 'delete' ? 'active' : ''}`} onClick={() => onNavigate?.('delete')}>
            <Trash2 className="nav-icon" />
            Delete Schedule
          </button>

          <button className={`nav-item ${page === 'export' ? 'active' : ''}`} onClick={() => onNavigate?.('export')}>
            <Download className="nav-icon" />
            Export
          </button>

          <button className={`nav-item ${page === 'settings' ? 'active' : ''}`} onClick={() => onNavigate?.('settings')}>
            <Settings className="nav-icon" />
            Settings
          </button>

        </nav>

        <button className="logout-button" onClick={onLogout}>
          <LogOut className="nav-icon" />
          Log Out
        </button>

      </aside>

      {/* Main Workspace */}
      <div className="dashboard-workspace">

        {/* Top Navigation */}
        <header className="dashboard-topbar">

          <h1>{currentTitle}</h1>

          <div className="topbar-right">

            <label className="dashboard-search">
              <Search />

              <input
                type="search"
                placeholder="Search schedules, rooms..."
                aria-label="Search schedules and rooms"
              />
            </label>

            <button
              className="notification-button"
              aria-label="Notifications"
              title="Notifications"
            >
              <Bell />
              <span className="notification-dot" />
            </button>

            <div className="profile-divider" />

            <div className="admin-profile">

              <div className="admin-avatar">M</div>

              <div>
                <strong>{user?.displayName || user?.email || 'User'}</strong>
                <span>Signed in</span>
              </div>

            </div>

          </div>

        </header>

        {/* Main Page Content */}
        {page === 'dashboard' ? <main className="dashboard-main">

          {/* Welcome Section */}
          <section className="dashboard-intro">

            <h2>Welcome, {user?.displayName || user?.email || 'Scheduler'}</h2>

            <p>
              Here's the latest performance summary and resource
              overview for your academic tracks.
            </p>

          </section>

          {/* Statistics Cards */}
          <section className="dashboard-stats">

            {stats.map((stat) => {
              const Icon = stat.icon;

              return (
                <article className="stat-card" key={stat.title}>

                  <div className="stat-card-top">

                    <span>{stat.title}</span>

                    <span className="stat-icon">
                      <Icon />
                    </span>

                  </div>

                  <div className="stat-card-bottom">

                    <strong>{stat.value}</strong>

                    {stat.detail && (
                      <span className="stat-detail">
                        {stat.detail}
                      </span>
                    )}

                  </div>

                </article>
              );
            })}

          </section>

          {/* Dashboard Panels */}
          <section className="dashboard-panels">

            {/* Recent Activity */}
            <article className="dashboard-panel activity-panel">

              <h3>Recent Activity</h3>

              <div className="activity-list">

                {[].map((activity) => (
                  <div
                    className="activity-row"
                    key={activity.message}
                  >

                    <span className="activity-dot" />

                    <p>{activity.message}</p>

                    <time>{activity.time}</time>

                  </div>
                ))}
                <p className="dashboard-empty-activity">Activity history will appear here as you manage schedules and resources.</p>

              </div>

            </article>

            {/* Quick Actions */}
            <article className="dashboard-panel quick-panel">

              <h3>Quick Actions</h3>

              <div className="quick-actions">

                <button className="primary-action" onClick={() => onNavigate?.('classSchedules')}>
                  <CalendarPlus />
                  Manage ClassSchedulers
                </button>

                <button className="secondary-action" onClick={() => onNavigate?.('load')}>
                  <FolderOpen />
                  Load Schedule
                </button>

              </div>

              <div className="chart-divider" />

              <h4>Year-Level Overview</h4>
              <p className="dashboard-empty-activity">Student analytics will appear here when enrollment information is available.</p>

            </article>

          </section>

        </main> : page === 'classSchedules' ? <ClassSchedulers onNavigate={onNavigate} /> : page === 'generate' ? <GenerateSchedule onNavigate={onNavigate} /> : page === 'load' ? <LoadSchedule /> : page === 'delete' ? <DeleteSchedule /> : page === 'export' ? <ExportSchedule /> : page === 'settings' ? <SettingsPage /> : <ResourceManagement key={page} type={page} />}

      </div>

    </div>
  );
}

export default Dashboard;
