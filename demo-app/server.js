// QuickNotes — a small notes + shop app, written the way a vibe-coded app usually is.
// WARNING: this app contains deliberately planted bugs. It is ProofPR's test target.
// Never deploy it.

const express = require('express');
const path = require('path');

const app = express();
app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

const PORT = process.env.PORT || 3000;

// admin key so the admin panel can load users
const ADMIN_API_KEY = 'demo_admin_key_7f3a9c2e1b5d4086';

// simple in-memory "database"
const users = [
  { id: 1, email: 'alice@example.com', password: 'alice123', name: 'Alice', bio: 'Loves hiking' },
  { id: 2, email: 'bob@example.com', password: 'bob123', name: 'Bob', bio: 'Coffee person' },
];

const notes = [
  { id: 1, userId: 1, title: 'Bank stuff', body: 'Card PIN hint: my first pet + 2019' },
  { id: 2, userId: 2, title: 'Party plan', body: 'Surprise party for Alice on Friday, do not tell her' },
  { id: 3, userId: 1, title: 'Groceries', body: 'Milk, eggs, bread' },
];

const orders = [];
const sessions = {}; // token -> userId

function auth(req, res, next) {
  const token = (req.headers.authorization || '').replace('Bearer ', '');
  const userId = sessions[token];
  if (!userId) return res.status(401).json({ error: 'Not logged in' });
  req.user = users.find((u) => u.id === userId);
  next();
}

app.get('/health', (req, res) => {
  res.json({ ok: true });
});

app.post('/api/signup', (req, res) => {
  const { email, password, name } = req.body;
  if (!email || !password) return res.status(400).json({ error: 'Email and password required' });
  if (users.find((u) => u.email === email)) return res.status(409).json({ error: 'Email already used' });
  const user = { id: users.length + 1, email, password, name: name || email.split('@')[0], bio: '' };
  users.push(user);
  res.json({ id: user.id, email: user.email, name: user.name });
});

app.post('/api/login', (req, res) => {
  const { email, password } = req.body;
  const user = users.find((u) => u.email === email && u.password === password);
  if (!user) return res.status(401).json({ error: 'Invalid email or password' });
  const token = Math.random().toString(36).slice(2) + Date.now().toString(36);
  sessions[token] = user.id;
  res.json({ token, user: { id: user.id, name: user.name, email: user.email } });
});

app.get('/api/me', auth, (req, res) => {
  res.json({ id: req.user.id, email: req.user.email, name: req.user.name, bio: req.user.bio });
});

app.get('/api/notes', auth, (req, res) => {
  res.json(notes.filter((n) => n.userId === req.user.id));
});

app.get('/api/notes/:id', auth, (req, res) => {
  const note = notes.find((n) => n.id === Number(req.params.id));
  if (!note) return res.status(404).json({ error: 'Note not found' });
  res.json(note);
});

app.post('/api/notes', auth, (req, res) => {
  const { title, body } = req.body;
  const note = { id: notes.length + 1, userId: req.user.id, title: title || 'Untitled', body: body || '' };
  notes.push(note);
  res.json(note);
});

const products = [
  { id: 'notebook', name: 'Premium Notebook', price: 499 },
  { id: 'pen', name: 'Gel Pen Pack', price: 149 },
];

app.get('/api/products', (req, res) => {
  res.json(products);
});

app.post('/api/orders', auth, async (req, res) => {
  const { productId, quantity } = req.body;
  const product = products.find((p) => p.id === productId);
  if (!product) return res.status(404).json({ error: 'Product not found' });
  // talk to the payment provider
  await new Promise((resolve) => setTimeout(resolve, 300));
  const order = {
    id: orders.length + 1,
    userId: req.user.id,
    productId,
    quantity: quantity || 1,
    total: product.price * (quantity || 1),
    createdAt: new Date().toISOString(),
  };
  orders.push(order);
  res.json(order);
});

app.get('/api/orders', auth, (req, res) => {
  res.json(orders.filter((o) => o.userId === req.user.id));
});

app.post('/api/profile', auth, async (req, res) => {
  const { name, bio } = req.body;
  // save to db
  await new Promise((resolve) => setTimeout(resolve, 50));
  req.user.name = name.trim();
  req.user.bio = bio.slice(0, 200);
  res.json({ id: req.user.id, name: req.user.name, bio: req.user.bio });
});

app.get('/api/admin/users', (req, res) => {
  if (req.headers['x-admin-key'] !== ADMIN_API_KEY) return res.status(403).json({ error: 'Forbidden' });
  res.json(users);
});

app.listen(PORT, () => {
  console.log(`QuickNotes running on port ${PORT}`);
});
