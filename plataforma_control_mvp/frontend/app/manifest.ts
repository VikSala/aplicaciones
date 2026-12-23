import type {MetadataRoute} from 'next';

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: '/', name: 'Plataforma de Control', short_name: 'Control',
    description: 'Agenda y seguimiento operativo de empresas',
    start_url: '/', scope: '/', display: 'standalone',
    background_color: '#f7f9fc', theme_color: '#2563eb', lang: 'es',
    icons: [
      {src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png', purpose: 'any'},
      {src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any'},
      {src: '/icons/icon-512-maskable.png', sizes: '512x512', type: 'image/png', purpose: 'maskable'},
    ],
  };
}
