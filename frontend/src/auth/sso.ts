/**
 * SSO helpers — provider discovery and start flow.
 *
 * These call the public SSO endpoints on the backend. They do not
 * touch localStorage; the callback page handles token storage after
 * the IdP round-trip.
 */
import axios from '../api'

export interface SSOProvider {
  id: string
  display_name: string
  email_domain: string
}

export async function listSSOProviders(): Promise<SSOProvider[]> {
  try {
    const r = await axios.get('/auth/sso/providers')
    return r.data.providers || []
  } catch {
    return []
  }
}

/**
 * Build the URL the browser should navigate to in order to start SSO.
 * The backend will 302 to the IdP from there.
 */
export function ssoStartUrl(configId?: string, email?: string): string {
  const params = new URLSearchParams()
  if (configId) params.set('config_id', configId)
  if (email) params.set('email', email)
  const qs = params.toString()
  return `/auth/sso/start${qs ? `?${qs}` : ''}`
}
