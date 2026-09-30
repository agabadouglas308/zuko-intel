import axios from 'axios'

// Request interceptor: attach the token from localStorage to every request
axios.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers = config.headers || {}
    config.headers['Authorization'] = `Bearer ${token}`
  }
  return config
})

// Response interceptor: on 401, clear the token and redirect to login
axios.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error?.response?.status === 401) {
      localStorage.removeItem('token')
      // Avoid redirect loop if we're already on /login
      if (!window.location.pathname.startsWith('/login')) {
        window.location.href = '/login'
      }
    }
    return Promise.reject(error)
  }
)

export default axios

/**
 * Fetch a one-time WebSocket ticket (30s TTL, single use).
 */
export async function getWSTicket(): Promise<string> {
  const r = await axios.post('/auth/ws-ticket')
  return r.data.ticket
}
