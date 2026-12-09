/** The project site; the changelog links in the app already point here. */
export const SITE_URL = 'https://kanchi.io'

export const siteLink = (path: string) => `${SITE_URL}${path.startsWith('/') ? path : `/${path}`}`
