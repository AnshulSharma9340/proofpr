// CleanNotes — a carefully written notes API. Benchmark control app: it should have no proven findings.
const crypto = require('crypto');
const express = require('express');
const rateLimit = require('express-rate-limit');

const app = express();
app.use(express.json({ limit: '50kb' }));

const loginLimiter = rateLimit({ windowMs: 60 * 1000, limit: 10, standardHeaders: true, legacyHeaders: false });

function hash(password, salt) {
  return crypto.scryptSync(password, salt, 32).toString('hex');
}

const users = [];
function addUser(email, password) {
  const salt = crypto.randomBytes(8).toString('hex');
  users.push({ id: users.length + 1, email, salt, hash: hash(password, salt) });
}
addUser('lena@example.com', 'lena-pass-123');
addUser('ravi@example.com', 'ravi-pass-123');

const notes = [
  { id: 1, userId: 1, text: 'Lena private note' },
  { id: 2, userId: 2, text: 'Ravi private note' },
];
const sessions = new Map();
const seenRequests = new Map();

function auth(req, res, next) {
  const token = (req.headers.authorization || '').replace('Bearer ', '');
  const userId = sessions.get(token);
  if (!userId) return res.status(401).json({ error: 'Not logged in' });
  req.userId = userId;
  next();
}

app.get('/', (req, res) => res.send('<h1>CleanNotes</h1>'));
app.get('/health', (req, res) => res.json({ ok: true }));

app.post('/api/login', loginLimiter, (req, res) => {
  const { email, password } = req.body || {};
  if (typeof email !== 'string' || typeof password !== 'string') return res.status(400).json({ error: 'email and password are required' });
  const user = users.find((u) => u.email === email);
  if (!user || !crypto.timingSafeEqual(Buffer.from(hash(password, user.salt), 'hex'), Buffer.from(user.hash, 'hex'))) {
    return res.status(401).json({ error: 'Invalid login' });
  }
  const token = crypto.randomBytes(24).toString('hex');
  sessions.set(token, user.id);
  res.json({ token });
});

app.get('/api/notes', auth, (req, res) => {
  const limit = Math.min(Math.max(parseInt(req.query.limit, 10) || 20, 1), 100);
  res.json(notes.filter((n) => n.userId === req.userId).slice(0, limit));
});

app.get('/api/notes/:id', auth, (req, res) => {
  const note = notes.find((n) => n.id === Number(req.params.id) && n.userId === req.userId);
  if (!note) return res.status(404).json({ error: 'Not found' });
  res.json(note);
});

app.post('/api/notes', auth, (req, res) => {
  const { text } = req.body || {};
  if (typeof text !== 'string' || !text.trim() || text.length > 5000) return res.status(400).json({ error: 'text must be 1-5000 characters' });
  const key = req.headers['idempotency-key'];
  const dedupeKey = `${req.userId}:${key || text}`;
  const previous = seenRequests.get(dedupeKey);
  if (previous && Date.now() - previous.at < 5000) return res.json(previous.note);
  const note = { id: notes.length + 1, userId: req.userId, text: text.trim() };
  notes.push(note);
  seenRequests.set(dedupeKey, { note, at: Date.now() });
  res.status(201).json(note);
});

app.use((err, req, res, next) => {
  console.error(err.message);
  res.status(err.status && err.status < 500 ? err.status : 500).json({ error: err.status === 400 ? 'Malformed request' : 'Something went wrong' });
});

const PORT = process.env.PORT || 3000;
app.listen(PORT, () => console.log(`CleanNotes on ${PORT}`));
