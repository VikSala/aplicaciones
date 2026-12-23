import './globals.css';
import PWARegister from '@/components/PWARegister';
export const metadata = {title: 'Plataforma de Control', description: 'Gestión operativa, paneles y calendarios propios', applicationName: 'Plataforma de Control', appleWebApp: {capable: true, statusBarStyle: 'default', title: 'Control'}, icons: {apple: '/icons/icon-192.png'}};
export default function RootLayout({children}: {children: React.ReactNode}) {
  return <html lang="es"><body><PWARegister/>{children}</body></html>;
}
