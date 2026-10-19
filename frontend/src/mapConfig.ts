const cartoApiKey = import.meta.env.VITE_CARTO_API_KEY?.trim()
const cartoKeyQuery = cartoApiKey ? `?key=${encodeURIComponent(cartoApiKey)}` : ''

export const cartoDarkTileUrl =
  `https://basemaps.cartocdn.com/rastertiles/dark_all/{z}/{x}/{y}.png${cartoKeyQuery}`

export const cartoAttribution = '&copy; OpenStreetMap contributors &copy; CARTO'
