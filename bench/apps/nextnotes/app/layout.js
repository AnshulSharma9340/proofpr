export const metadata = { title: 'NextNotes' };

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body style={{ fontFamily: 'system-ui', maxWidth: 640, margin: '40px auto' }}>{children}</body>
    </html>
  );
}
