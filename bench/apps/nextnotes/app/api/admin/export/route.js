import { NextResponse } from 'next/server';
import { notes, users } from '../../../../lib/db';

export const dynamic = 'force-dynamic';

// export everything for the admin dashboard
export async function GET() {
  return NextResponse.json({ users, notes });
}
