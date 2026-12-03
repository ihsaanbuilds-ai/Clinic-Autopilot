import type { Metadata, Viewport } from 'next';
import { Inter, JetBrains_Mono } from 'next/font/google';
import './globals.css';
import { Providers } from './providers';

const inter = Inter({
  subsets: ['latin'],
  variable: '--font-inter',
  display: 'swap',
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ['latin'],
  variable: '--font-jetbrains-mono',
  display: 'swap',
});

export const metadata: Metadata = {
  title: {
    default: 'Clinic Autopilot - AI Receptionist for Clinics',
    template: '%s | Clinic Autopilot',
  },
  description: '24/7 AI receptionist for clinics. Automated WhatsApp booking, waitlist management, reminders, and Google reviews.',
  keywords: ['clinic', 'automation', 'whatsapp', 'booking', 'ai', 'receptionist', 'healthcare'],
  authors: [{ name: 'Clinic Autopilot' }],
  creator: 'Clinic Autopilot',
  openGraph: {
    type: 'website',
    locale: 'en_IN',
    url: 'https://clinic-autopilot.ai',
    siteName: 'Clinic Autopilot',
    title: 'Clinic Autopilot - AI Receptionist for Clinics',
    description: '24/7 AI receptionist for clinics. Automated WhatsApp booking, waitlist management, reminders, and Google reviews.',
    images: [
      {
        url: '/og-image.png',
        width: 1200,
        height: 630,
        alt: 'Clinic Autopilot',
      },
    ],
  },
  twitter: {
    card: 'summary_large_image',
    title: 'Clinic Autopilot',
    description: '24/7 AI receptionist for clinics.',
    images: ['/og-image.png'],
  },
  robots: {
    index: true,
    follow: true,
  },
};

export const viewport: Viewport = {
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#ffffff' },
    { media: '(prefers-color-scheme: dark)', color: '#0c4a6e' },
  ],
  width: 'device-width',
  initialScale: 1,
  maximumScale: 5,
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body
        className={`${inter.variable} ${jetbrainsMono.variable} antialiased`}
      >
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}