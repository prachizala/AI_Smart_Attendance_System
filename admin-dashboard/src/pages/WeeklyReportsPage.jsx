import React, { useState, useEffect, useCallback } from 'react';
import { Calendar, Download, RefreshCw, Users, Clock, CheckCircle2, AlertTriangle, Search } from 'lucide-react';
import { adminApi } from '../api/adminClient';
import WeeklyAttendanceChart from '../components/WeeklyAttendanceChart';

const toIsoDate = (d) => d.toISOString().slice(0, 10);

const getMondayOfCurrentWeek = () => {
  const now = new Date();
  const day = now.getDay();
  const diff = day === 0 ? -6 : 1 - day;
  const monday = new Date(now);
  monday.setDate(now.getDate() + diff);
  return toIsoDate(monday);
};

export default function WeeklyReportsPage() {
  const todayIso = toIsoDate(new Date());
  const [startDate, setStartDate] = useState(getMondayOfCurrentWeek());
  const [endDate, setEndDate] = useState(todayIso);
  const [report, setReport] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isExporting, setIsExporting] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [error, setError] = useState('');

  const fetchReport = useCallback(async (sDate = startDate, eDate = endDate) => {
    setIsLoading(true);
    setError('');
    try {
      const data = await adminApi.getWeeklyReport(sDate, eDate);
      setReport(data);
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to load attendance report.');
    } finally {
      setIsLoading(false);
    }
  }, [startDate, endDate]);

  useEffect(() => {
    fetchReport();
  }, [fetchReport]);

  const applyPreset = (preset) => {
    const now = new Date();
    let s = getMondayOfCurrentWeek();
    let e = toIsoDate(now);

    if (preset === 'last_week') {
      const monday = new Date(getMondayOfCurrentWeek());
      const lastMon = new Date(monday);
      lastMon.setDate(monday.getDate() - 7);
      const lastSun = new Date(monday);
      lastSun.setDate(monday.getDate() - 1);
      s = toIsoDate(lastMon);
      e = toIsoDate(lastSun);
    } else if (preset === '30_days') {
      const d = new Date(now);
      d.setDate(now.getDate() - 29);
      s = toIsoDate(d);
    } else if (preset === '5_months') {
      const d = new Date(now);
      d.setMonth(now.getMonth() - 5);
      s = toIsoDate(d);
    }

    setStartDate(s);
    setEndDate(e);
  };

  const handleExportCsv = async () => {
    setIsExporting(true);
    try {
      await adminApi.downloadAttendanceCsv(startDate, endDate);
    } catch (err) {
      alert('Failed to download CSV: ' + (err.response?.data?.detail || err.message));
    } finally {
      setIsExporting(false);
    }
  };

  const employeeRows = (report?.employee_summary || []).filter((emp) => {
    const q = searchQuery.toLowerCase();
    return (
      !q ||
      emp.full_name?.toLowerCase().includes(q) ||
      emp.employee_id?.toLowerCase().includes(q) ||
      emp.email?.toLowerCase().includes(q)
    );
  });

  const logRows = (report?.logs || []).filter((log) => {
    const q = searchQuery.toLowerCase();
    return (
      !q ||
      log.employee_name?.toLowerCase().includes(q) ||
      log.employee_id?.toLowerCase().includes(q) ||
      log.email?.toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-6 transition-colors duration-300">
      {/* Header & Date Controls */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-slate-900 dark:text-white tracking-tight">
            Weekly &amp; 5-Month Attendance Reports
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Track weekly employee attendance, total hours worked, and export full spreadsheets for Excel.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => applyPreset('this_week')}
            className="px-3 py-1.5 rounded-xl text-xs font-semibold bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 cursor-pointer"
          >
            This Week
          </button>
          <button
            type="button"
            onClick={() => applyPreset('last_week')}
            className="px-3 py-1.5 rounded-xl text-xs font-semibold bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 cursor-pointer"
          >
            Last Week
          </button>
          <button
            type="button"
            onClick={() => applyPreset('30_days')}
            className="px-3 py-1.5 rounded-xl text-xs font-semibold bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 cursor-pointer"
          >
            Last 30 Days
          </button>
          <button
            type="button"
            onClick={() => applyPreset('5_months')}
            className="px-3 py-1.5 rounded-xl text-xs font-semibold bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-200 dark:border-indigo-800 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100 cursor-pointer"
          >
            Last 5 Months
          </button>

          <button
            type="button"
            onClick={handleExportCsv}
            disabled={isExporting}
            className="flex items-center gap-1.5 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold shadow-sm transition disabled:opacity-50 cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            <span>{isExporting ? 'Exporting...' : 'Download CSV (Excel)'}</span>
          </button>
        </div>
      </div>

      {/* Custom Date Range & Search Bar */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <Calendar className="w-4 h-4 text-indigo-500" />
            <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">From</label>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
            />
          </div>
          <div className="flex items-center gap-2">
            <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">To</label>
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              className="bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl px-2.5 py-1.5 text-xs text-slate-900 dark:text-slate-100"
            />
          </div>
          <button
            type="button"
            onClick={() => fetchReport(startDate, endDate)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? 'animate-spin' : ''}`} />
            <span>Apply Range</span>
          </button>
        </div>

        <div className="relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            placeholder="Filter by employee or email..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl pl-9 pr-3 py-1.5 text-xs text-slate-900 dark:text-slate-100 w-56"
          />
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-red-50 dark:bg-red-950/70 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300 text-xs">
          {error}
        </div>
      )}

      {/* KPI Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>Employees Tracked</span>
            <Users className="w-4 h-4 text-indigo-500" />
          </div>
          <div className="mt-2 text-2xl font-black text-slate-900 dark:text-white">
            {report?.summary?.total_employees ?? 0}
          </div>
        </div>
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>Total Check-Ins ({report?.total_days ?? 0}d)</span>
            <CheckCircle2 className="w-4 h-4 text-emerald-500" />
          </div>
          <div className="mt-2 text-2xl font-black text-emerald-600 dark:text-emerald-400">
            {report?.summary?.total_punches ?? 0}
          </div>
        </div>
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>Late Check-Ins</span>
            <AlertTriangle className="w-4 h-4 text-amber-500" />
          </div>
          <div className="mt-2 text-2xl font-black text-amber-600 dark:text-amber-400">
            {report?.summary?.total_late ?? 0}
          </div>
        </div>
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
            <span>Total Working Hours</span>
            <Clock className="w-4 h-4 text-indigo-500" />
          </div>
          <div className="mt-2 text-2xl font-black text-slate-900 dark:text-white">
            {report?.summary?.total_working_hours ?? 0} hrs
          </div>
        </div>
      </div>

      {/* Live Daily Trend Chart (when <= 62 days selected) */}
      {report?.daily_breakdown && report.daily_breakdown.length > 0 && (
        <WeeklyAttendanceChart
          dailyBreakdown={report.daily_breakdown}
          dateLabel={`${report.start_date} → ${report.end_date}`}
        />
      )}

      {/* Per-Employee Weekly / Range Summary Table */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl overflow-hidden shadow-sm">
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800">
          <h3 className="text-sm font-bold text-slate-900 dark:text-white">
            Employee Attendance Summary ({startDate} to {endDate})
          </h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-slate-700 dark:text-slate-300">
            <thead className="bg-slate-50 dark:bg-slate-800/80 text-slate-500 dark:text-slate-400 uppercase font-semibold border-b border-slate-200 dark:border-slate-800">
              <tr>
                <th className="py-3 px-4">Employee</th>
                <th className="py-3 px-4">Email</th>
                <th className="py-3 px-4 text-center">Present</th>
                <th className="py-3 px-4 text-center">Late</th>
                <th className="py-3 px-4 text-center">Leave</th>
                <th className="py-3 px-4 text-center">Absent</th>
                <th className="py-3 px-4 text-right">Hours</th>
                <th className="py-3 px-4 text-right">Rate</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60">
              {employeeRows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-8 text-center text-slate-400">
                    {isLoading ? 'Loading report...' : 'No employees found for this filter.'}
                  </td>
                </tr>
              ) : (
                employeeRows.map((emp) => (
                  <tr key={emp.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="py-3 px-4">
                      <div className="font-bold text-slate-900 dark:text-white">{emp.full_name}</div>
                      <div className="text-[11px] font-mono text-indigo-600 dark:text-indigo-400">{emp.employee_id}</div>
                    </td>
                    <td className="py-3 px-4 text-slate-500 dark:text-slate-400">{emp.email}</td>
                    <td className="py-3 px-4 text-center font-bold text-emerald-600">{emp.present_days}</td>
                    <td className="py-3 px-4 text-center font-bold text-amber-600">{emp.late_days}</td>
                    <td className="py-3 px-4 text-center font-semibold text-purple-600">{emp.leave_days}</td>
                    <td className="py-3 px-4 text-center font-semibold text-rose-600">{emp.absent_days}</td>
                    <td className="py-3 px-4 text-right font-mono">{emp.total_working_hours}h</td>
                    <td className="py-3 px-4 text-right font-bold">{emp.attendance_rate}%</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Detailed Punch Logs Table */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl overflow-hidden shadow-sm">
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
          <h3 className="text-sm font-bold text-slate-900 dark:text-white">
            Detailed Attendance Logs ({logRows.length})
          </h3>
        </div>
        <div className="overflow-x-auto max-h-96">
          <table className="w-full text-left text-xs text-slate-700 dark:text-slate-300">
            <thead className="bg-slate-50 dark:bg-slate-800/80 text-slate-500 dark:text-slate-400 uppercase font-semibold border-b border-slate-200 dark:border-slate-800 sticky top-0">
              <tr>
                <th className="py-3 px-4">Date</th>
                <th className="py-3 px-4">Employee</th>
                <th className="py-3 px-4">Check-In</th>
                <th className="py-3 px-4">Check-Out</th>
                <th className="py-3 px-4">Hours</th>
                <th className="py-3 px-4">Distance</th>
                <th className="py-3 px-4 text-right">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60">
              {logRows.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-slate-400">
                    {isLoading ? 'Loading logs...' : 'No attendance logs recorded in this date range.'}
                  </td>
                </tr>
              ) : (
                logRows.map((log) => (
                  <tr key={log.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="py-2.5 px-4 font-mono">{log.date}</td>
                    <td className="py-2.5 px-4">
                      <span className="font-semibold text-slate-900 dark:text-white">{log.employee_name}</span>{' '}
                      <span className="text-[11px] font-mono text-indigo-500">({log.employee_id})</span>
                    </td>
                    <td className="py-2.5 px-4 font-mono">
                      {log.check_in ? new Date(log.check_in).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '--'}
                    </td>
                    <td className="py-2.5 px-4 font-mono">
                      {log.check_out ? new Date(log.check_out).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : 'Active'}
                    </td>
                    <td className="py-2.5 px-4 font-mono">{log.working_hours}h</td>
                    <td className="py-2.5 px-4 font-mono">
                      {log.distance_meters != null ? `${Math.round(log.distance_meters)}m` : '--'}
                    </td>
                    <td className="py-2.5 px-4 text-right">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                        log.status === 'late'
                          ? 'bg-amber-50 text-amber-700 border border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800'
                          : 'bg-emerald-50 text-emerald-700 border border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800'
                      }`}>
                        {log.status}
                      </span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
