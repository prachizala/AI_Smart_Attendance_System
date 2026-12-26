import axios from 'axios';

export const API_BASE_URL = (() => {
  const envUrl =
    import.meta.env.VITE_API_URL ||
    import.meta.env.VITE_API_BASE_URL;

  // 1. Explicit production / environment URL has highest priority
  if (envUrl && typeof envUrl === 'string' && envUrl.trim().length > 0) {
    return envUrl.trim().replace(/\/+$/, '');
  }

  // 2. Local development fallback
  if (typeof window !== 'undefined' && window.location) {
    const { hostname } = window.location;
    if (hostname === 'localhost' || hostname === '127.0.0.1') {
      return `http://${hostname}:8000`;
    }
  }

  return 'http://localhost:8000';
})();

const adminClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 15000,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Initialize Authorization header from existing token in localStorage if available
const initialToken = typeof window !== 'undefined' ? localStorage.getItem('admin_token') : null;
if (initialToken) {
  adminClient.defaults.headers.common['Authorization'] = `Bearer ${initialToken}`;
}

export const setAdminToken = (newToken) => {
  if (newToken) {
    if (typeof window !== 'undefined') {
      localStorage.setItem('admin_token', newToken);
    }
    adminClient.defaults.headers.common['Authorization'] = `Bearer ${newToken}`;
  } else {
    if (typeof window !== 'undefined') {
      localStorage.removeItem('admin_token');
    }
    delete adminClient.defaults.headers.common['Authorization'];
  }
};

// Automatic Request Interceptor: Ensures fresh token is always attached
adminClient.interceptors.request.use(
  (config) => {
    if (typeof window !== 'undefined') {
      const currentToken = localStorage.getItem('admin_token');
      if (currentToken) {
        config.headers['Authorization'] = `Bearer ${currentToken}`;
      }
    }
    return config;
  },
  (error) => Promise.reject(error)
);

// Response Interceptor: Handle 401 Unauthorized globally
adminClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response && error.response.status === 401) {
      if (typeof window !== 'undefined') {
        const isLoginAttempt = error.config?.url?.includes('/api/auth/login');
        if (!isLoginAttempt) {
          // Token is expired or revoked during an authenticated operation
          setAdminToken(null);
          localStorage.removeItem('admin_user');
          const event = new CustomEvent('auth:expired', {
            detail: error.response?.data?.detail || 'Session expired. Please log in again.'
          });
          window.dispatchEvent(event);
        }
      }
    }
    return Promise.reject(error);
  }
);

export const adminApi = {
  // Auth
  login: async (identifier, password) => {
    const res = await adminClient.post('/api/auth/login', { identifier, password });
    return res.data;
  },
  getMe: async () => {
    const res = await adminClient.get('/api/auth/me');
    return res.data;
  },

  // System Config
  getSystemConfig: async () => {
    const res = await adminClient.get('/api/system/config');
    return res.data;
  },

  // Employees
  getEmployees: async () => {
    const res = await adminClient.get('/api/auth/users');
    return res.data;
  },
  createEmployee: async (data) => {
    const res = await adminClient.post('/api/auth/register', data);
    return res.data;
  },
  bulkCreateEmployees: async (users) => {
    const res = await adminClient.post('/api/auth/bulk-register', { users });
    return res.data;
  },
  resetUserPassword: async (userId, newPassword) => {
    const res = await adminClient.put(`/api/auth/users/${userId}/password`, {
      new_password: newPassword,
    });
    return res.data;
  },
  updateUserStatus: async (userId, isActive) => {
    const res = await adminClient.put(`/api/auth/users/${userId}/status`, {
      is_active: isActive,
    });
    return res.data;
  },

  // Attendance
  getStats: async () => {
    const res = await adminClient.get('/api/attendance/stats');
    return res.data;
  },
  getTodayStats: async () => {
    const res = await adminClient.get('/api/attendance/stats');
    return res.data;
  },
  getTodayAttendance: async () => {
    const res = await adminClient.get('/api/admin/attendance/today');
    return res.data;
  },
  getAttendanceLogs: async () => {
    const res = await adminClient.get('/api/admin/attendance/today');
    return res.data;
  },
  getWeeklyReport: async (startDate = null, endDate = null) => {
    const params = {};
    if (startDate) params.start_date = startDate;
    if (endDate) params.end_date = endDate;
    const res = await adminClient.get('/api/reports/attendance/weekly', { params });
    return res.data;
  },
  downloadAttendanceCsv: async (startDate = null, endDate = null) => {
    const params = {};
    if (startDate) params.start_date = startDate;
    if (endDate) params.end_date = endDate;
    const res = await adminClient.get('/api/reports/attendance/csv', {
      params,
      responseType: 'blob',
    });
    const blob = new Blob([res.data], { type: 'text/csv;charset=utf-8;' });
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    const label = startDate && endDate ? `${startDate}_to_${endDate}` : 'weekly_report';
    link.setAttribute('download', `attendance_report_${label}.csv`);
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
  },

  // Leaves
  getLeaves: async () => {
    const res = await adminClient.get('/api/leaves/all');
    return res.data;
  },
  reviewLeave: async (leaveId, status, rejectionReason = null) => {
    const res = await adminClient.put(`/api/leaves/${leaveId}/review`, null, {
      params: {
        status_update: status,
        remarks: rejectionReason || undefined,
      },
    });
    return res.data;
  },

  // Payroll
  getPayrolls: async () => {
    const res = await adminClient.get('/api/payroll/all');
    return res.data;
  },
  generatePayroll: async (month, year) => {
    const res = await adminClient.post('/api/payroll/generate', { month, year });
    return res.data;
  },
  getPayslipData: async (payrollId) => {
    const res = await adminClient.get(`/api/reports/payroll/payslip-data/${payrollId}`);
    return res.data;
  },

  // HR Intelligence, Anti-Spoofing & Overtime Engine
  getAnomalies: async (unresolvedOnly = false, severity = null) => {
    let url = '/api/hr/anomalies';
    const params = [];
    if (unresolvedOnly) params.push('unresolved_only=true');
    if (severity) params.push(`severity=${severity}`);
    if (params.length > 0) url += `?${params.join('&')}`;
    const res = await adminClient.get(url);
    return res.data;
  },
  resolveAnomaly: async (anomalyId) => {
    const res = await adminClient.post(`/api/hr/anomalies/${anomalyId}/resolve`);
    return res.data;
  },
  getOvertimeSummary: async (month = null, year = null) => {
    let url = '/api/hr/overtime-summary';
    const params = [];
    if (month) params.push(`month=${month}`);
    if (year) params.push(`year=${year}`);
    if (params.length > 0) url += `?${params.join('&')}`;
    const res = await adminClient.get(url);
    return res.data;
  },
  getPayslipHtmlUrl: (employeeId, month = null, year = null) => {
    let url = `${API_BASE_URL}/api/hr/payslip/${employeeId}`;
    const params = [];
    if (month) params.push(`month=${month}`);
    if (year) params.push(`year=${year}`);
    if (params.length > 0) url += `?${params.join('&')}`;
    return url;
  },
  getPayslipsCsvUrl: (month = null, year = null) => {
    let url = `${API_BASE_URL}/api/hr/export/payslips.csv`;
    const params = [];
    if (month) params.push(`month=${month}`);
    if (year) params.push(`year=${year}`);
    if (params.length > 0) url += `?${params.join('&')}`;
    return url;
  },
};

export default adminClient;
