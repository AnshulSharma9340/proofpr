import { NextResponse } from 'next/server';
import { notes, userFromRequest } from '../../../../lib/db';

export const dynamic = 'force-dynamic';

export async function GET(request, { params }) {
  const user = userFromRequest(request);
  if (!user) return NextResponse.json({ error: 'Not logged in' }, { status: 401 });
  const note = notes.find((n) => n.id === Number(params.id));
  if (!note) return NextResponse.json({ error: 'Not found' }, { status: 404 });
  return NextResponse.json(note);
}
