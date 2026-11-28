// in-memory data for the demo
export const users = [
  { id: 1, email: 'tara@example.com', password: 'tara123', name: 'Tara' },
  { id: 2, email: 'dev@example.com', password: 'dev12345', name: 'Dev' },
];

export const notes = [
  { id: 1, userId: 1, text: 'Tara: salary negotiation notes' },
  { id: 2, userId: 2, text: 'Dev: passport renewal appointment' },
];

export const sessions = new Map();

export function userFromRequest(request) {
  const token = request.cookies.get('token')?.value;
  const id = sessions.get(token);
  return users.find((u) => u.id === id) || null;
}
