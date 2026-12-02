import './TimetableGrid.css';

const DAYS = ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];
const START = 7 * 60;
const END = 21 * 60;
function assignLanes(items) {
  const sorted = [...items].sort((a,b)=>(a.startMinutes||0)-(b.startMinutes||0)||(a.endMinutes||0)-(b.endMinutes||0));
  const laneEnds=[]; const placed=[];
  for (const item of sorted) {
    const start=Number(item.startMinutes), end=Number(item.endMinutes);
    let lane=laneEnds.findIndex(value=>value<=start);
    if(lane<0)lane=laneEnds.length;
    laneEnds[lane]=end; placed.push({item,lane});
  }
  return placed.map(x=>({...x,totalLanes:Math.max(1,laneEnds.length)}));
}
export default function TimetableGrid({ schedule = {} }) {
  const timeRows=Array.from({length:(END-START)/30+1},(_,i)=>START+i*30);
  return <div className="timetable-scroll"><div className="timetable-grid">
    <div className="timetable-time-head">Time</div>
    {DAYS.map(day=><div className="timetable-day-head" key={day}>{day}</div>)}
    <div className="timetable-time-axis">{timeRows.slice(0,-1).map(m=><div key={m} className="timetable-time-label">{`${String(Math.floor(m/60)).padStart(2,'0')}:${String(m%60).padStart(2,'0')}`}</div>)}</div>
    {DAYS.map(day=>{
      const events=assignLanes((schedule[day]||[]).filter(x=>!x.isFixed || x.subjectName));
      return <div className="timetable-day-column" key={day}>
        {timeRows.slice(0,-1).map(m=><div key={m} className="timetable-slot" />)}
        {events.map(({item,lane,totalLanes},i)=>{
          const top=Math.max(0,Number(item.startMinutes)-START), height=Math.max(34,Number(item.endMinutes)-Number(item.startMinutes));
          return <article key={`${item.subjectCode}-${item.startMinutes}-${i}`} className={`timetable-event ${item.isFixed?'fixed':''} ${item.modality==='online'?'online':''}`} style={{top:`${top}px`,height:`${height}px`,left:`calc(${lane*100/totalLanes}% + 2px)`,width:`calc(${100/totalLanes}% - 4px)`}} title={`${item.subjectName} · ${item.startTime}-${item.endTime}`}>
            <strong>{item.subjectCode || 'Fixed'}</strong><span>{item.subjectName}</span><small>{item.startTime}–{item.endTime}</small><small>{item.facultyName || item.resourceLabel}</small>
          </article>;
        })}
      </div>;
    })}
  </div></div>;
}
