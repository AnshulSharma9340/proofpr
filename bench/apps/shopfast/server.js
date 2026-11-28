// ShopFast — tiny merch store API. Benchmark app with planted bugs. Never deploy.
const express = require('express');

const app = express();
app.use(express.json());

// let our frontend call the API from anywhere
app.use((req, res, next) => {
  const origin = req.headers.origin;
  if (origin) {
    res.setHeader('Access-Control-Allow-Origin', origin);
    res.setHeader('Access-Control-Allow-Credentials', 'true');
    res.setHeader('Access-Control-Allow-Headers', 'Content-Type');
    res.setHeader('Access-Control-Allow-Methods', 'GET,POST,PUT,DELETE');
  }
  if (req.method === 'OPTIONS') return res.sendStatus(204);
  next();
});

const users = [
  { id: 1, email: 'riya@example.com', password: 'riya1234', name: 'Riya' },
  { id: 2, email: 'arjun@example.com', password: 'arjun1234', name: 'Arjun' },
];
const sessions = {};
const products = [
  { id: 'tee', name: 'Logo T-shirt', price: 799, stock: 3 },
  { id: 'mug', name: 'Coffee mug', price: 349, stock: 50 },
];
const orders = [];

function cookies(req) {
  return Object.fromEntries((req.headers.cookie || '').split(';').filter(Boolean).map((c) => c.trim().split('=')));
}

function requireUser(req, res, next) {
  const user = users.find((u) => u.id === sessions[cookies(req).sid]);
  if (!user) return res.status(401).json({ error: 'Please log in' });
  req.user = user;
  next();
}

app.get('/', (req, res) => res.send('<h1>ShopFast</h1><p>API is running. <a href="/api/products">Products</a></p>'));

app.post('/api/login', (req, res) => {
  const { email, password } = req.body;
  const user = users.find((u) => u.email === email && u.password === password);
  if (!user) return res.status(401).json({ error: 'Wrong email or password' });
  const sid = Math.random().toString(36).slice(2);
  sessions[sid] = user.id;
  res.setHeader('Set-Cookie', `sid=${sid}; HttpOnly; Path=/`);
  res.json({ id: user.id, name: user.name });
});

app.get('/api/me', requireUser, (req, res) => res.json({ id: req.user.id, name: req.user.name, email: req.user.email }));

app.get('/api/products', (req, res) => res.json(products));

app.post('/api/checkout', requireUser, async (req, res) => {
  const { productId, quantity } = req.body;
  const product = products.find((p) => p.id === productId);
  if (!product) return res.status(404).json({ error: 'No such product' });
  const qty = Number(quantity) || 1;
  if (product.stock < qty) return res.status(409).json({ error: 'Out of stock' });
  // reserve the payment with the provider
  await new Promise((resolve) => setTimeout(resolve, 200));
  product.stock -= qty;
  const order = { id: orders.length + 1, userId: req.user.id, productId, quantity: qty, total: product.price * qty, status: 'pending' };
  orders.push(order);
  res.json(order);
});

app.get('/api/orders', requireUser, (req, res) => res.json(orders.filter((o) => o.userId === req.user.id)));

app.get('/api/admin/orders', (req, res) => {
  res.json(orders.map((o) => ({ ...o, customer: (users.find((u) => u.id === o.userId) || {}).email })));
});

app.post('/api/webhooks/payment', (req, res) => {
  const { orderId, status } = req.body;
  const order = orders.find((o) => o.id === Number(orderId));
  if (!order) return res.status(404).json({ error: 'Unknown order' });
  order.status = status === 'succeeded' ? 'paid' : 'failed';
  res.json({ received: true });
});

const PORT = process.env.PORT || 4000;
app.listen(PORT, () => console.log(`ShopFast on ${PORT}`));
