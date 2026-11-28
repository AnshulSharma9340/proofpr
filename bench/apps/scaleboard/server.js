// ScaleBoard — a small SaaS dashboard. Benchmark app with planted bugs. Never deploy.
const express = require('express');
const session = require('express-session');
const fs = require('fs');
const path = require('path');

const app = express();
app.use(express.json());
app.use(session({ secret: 'keyboard cat', resave: false, saveUninitialized: false }));

const UPLOADS = path.join(__dirname, 'uploads');
fs.mkdirSync(UPLOADS, { recursive: true });

const users = [
  { id: 1, email: 'meera@example.com', password: 'meera123', plan: 'free' },
  { id: 2, email: 'kabir@example.com', password: 'kabir123', plan: 'free' },
];

function requireLogin(req, res, next) {
  const user = users.find((u) => u.id === req.session.userId);
  if (!user) return res.status(401).json({ error: 'Not logged in' });
  req.user = user;
  next();
}

app.get('/', (req, res) => res.send('<h1>ScaleBoard</h1><p>Dashboards for small teams.</p>'));
app.get('/health', (req, res) => res.json({ ok: true }));

app.post('/api/login', (req, res) => {
  const { email, password } = req.body || {};
  const user = users.find((u) => u.email === email && u.password === password);
  if (!user) return res.status(401).json({ error: 'Invalid login' });
  req.session.userId = user.id;
  res.json({ id: user.id, plan: user.plan });
});

app.get('/api/me', requireLogin, (req, res) => res.json({ id: req.user.id, email: req.user.email, plan: req.user.plan }));

app.post('/api/files', requireLogin, (req, res) => {
  const { name, content } = req.body || {};
  if (!name || !/^[a-z0-9_-]+\.txt$/.test(name)) return res.status(400).json({ error: 'Bad file name' });
  fs.writeFileSync(path.join(UPLOADS, `${req.user.id}-${name}`), String(content || ''));
  res.json({ saved: name });
});

app.get('/api/files/:name', requireLogin, (req, res) => {
  const file = path.join(UPLOADS, `${req.user.id}-${req.params.name}`);
  if (!fs.existsSync(file)) return res.status(404).json({ error: 'Not found' });
  res.json({ name: req.params.name, content: fs.readFileSync(file, 'utf8') });
});

app.post('/api/subscribe', requireLogin, async (req, res) => {
  try {
    await fetch(`${process.env.PAYMENTS_API_URL}/v1/charges`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', authorization: `Bearer ${process.env.PAYMENTS_SECRET_KEY}` },
      body: JSON.stringify({ customer: req.user.email, amount: 99900, currency: 'inr' }),
    });
    req.user.plan = 'pro';
    res.json({ plan: 'pro' });
  } catch (err) {
    res.status(502).json({ error: 'Payment provider unreachable' });
  }
});

// send the weekly digest
setInterval(() => {
  console.log(`sending digest to ${users.length} users`);
}, 60 * 60 * 1000);

const PORT = process.env.PORT || 5050;
app.listen(PORT, () => console.log(`ScaleBoard on ${PORT}`));
