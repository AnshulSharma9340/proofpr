import { NextResponse } from 'next/server';
import { sessions, users } from '../../../lib/db';

export const dynamic = 'force-dynamic';

export async function POST(request) {
  const { email, password } = await request.json();
  const user = users.find((u) => u.email === email && u.password === password);
  if (!user) return NextResponse.json({ error: 'Invalid login' }, { status: 401 });
  const token = Math.random().toString(36).slice(2);
  sessions.set(token, user.id);
  const res = NextResponse.json({ id: user.id, name: user.name });
  res.cookies.set('token', token, { httpOnly: true, path: '/' });
  return res;
}
