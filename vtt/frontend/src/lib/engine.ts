import type { AppConfig } from './types'

/**
 * Plain links back to the world engine's dashboard (#251). The tabletop never calls the engine: these are ordinary
 * links the DM's browser follows. Its address is `ENGINE_PUBLIC_URL` (the `engineUrl` of /api/config); unset, the
 * compose default is guessed: this host at port 5173 while the tabletop is on its own port 8080. Otherwise null (no
 * link shown).
 */
export function engineBase(config: AppConfig | null): string | null {
  if (config?.engineUrl) return config.engineUrl.replace(/\/+$/, '')
  if (location.port === '8080') return `${location.protocol}//${location.hostname}:5173`
  return null
}

/** The World atlas, opened on a place (and the scene's day and forecast) when given one. */
export function atlasLink(base: string, place?: { id?: string } | null, day?: number | null, branch?: string | null): string {
  if (!place?.id) return `${base}/#/world`
  const q = new URLSearchParams()
  if (day != null) q.set('day', String(day))
  if (branch && branch !== 'main') q.set('forecast', branch)
  const query = q.toString()
  return `${base}/#/world/place/${place.id.split('/').map(encodeURIComponent).join('/')}${query ? `?${query}` : ''}`
}
