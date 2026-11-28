// PgTasks — team todo API on Postgres. Benchmark app with planted bugs. Never deploy.
const express = require('express');
const { Pool } = require('pg');

const app = express();
app.use(express.json());
const pool = new Pool({ connectionString: process.env.DATABASE_URL });
const sessions = {};

async function init() {
  for (let i = 0; i < 30; i++) {
    try {
      await pool.query('SELECT 1');
      break;
    } catch (e) {
      await new Promise((r) => setTimeout(r, 1000));
    }
  }
  await pool.query(`CREATE TABLE IF NOT EXISTS users (id SERIAL PRIMARY KEY, email TEXT UNIQUE, password TEXT)`);
  await pool.query(`CREATE TABLE IF NOT EXISTS tasks (id SERIAL PRIMARY KEY, user_id INT REFERENCES users(id), title TEXT, done BOOLEAN DEFAULT false)`);
  await pool.query(`INSERT INTO users (email, password) VALUES ('nina@example.com', 'nina123'), ('omar@example.com', 'omar123') ON CONFLICT DO NOTHING`);
  const { rows } = await pool.query('SELECT count(*)::int AS n FROM tasks');
  if (rows[0].n === 0) {
    await pool.query(`INSERT INTO tasks (user_id, title) VALUES (1, 'Nina: prepare investor update'), (2, 'Omar: renew company domain')`);
  }
}

async function auth(req, res, next) {
  const token = (req.headers.authorization || '').replace('Bearer ', '');
  if (!sessions[token]) return res.status(401).json({ error: 'Not logged in' });
  req.userId = sessions[token];
  next();
}

app.get('/health', (req, res) => res.json({ ok: true }));

app.post('/api/login', async (req, res) => {
  const { email, password } = req.body;
  const { rows } = await pool.query('SELECT id FROM users WHERE email = $1 AND password = $2', [email, password]);
  if (!rows[0]) return res.status(401).json({ error: 'Invalid login' });
  const token = Math.random().toString(36).slice(2);
  sessions[token] = rows[0].id;
  res.json({ token });
});

app.get('/api/tasks', auth, async (req, res) => {
  const q = req.query.q || '';
  const { rows } = await pool.query(`SELECT * FROM tasks WHERE user_id = ${req.userId} AND title ILIKE '%${q}%' ORDER BY id`);
  res.json(rows);
});

app.post('/api/tasks', auth, async (req, res) => {
  const { title } = req.body;
  const { rows } = await pool.query('INSERT INTO tasks (user_id, title) VALUES ($1, $2) RETURNING *', [req.userId, title || 'Untitled']);
  res.json(rows[0]);
});

app.put('/api/tasks/:id', auth, async (req, res) => {
  const { title, done } = req.body;
  const { rows } = await pool.query('UPDATE tasks SET title = COALESCE($1, title), done = COALESCE($2, done) WHERE id = $3 RETURNING *', [title, done, req.params.id]);
  if (!rows[0]) return res.status(404).json({ error: 'Not found' });
  res.json(rows[0]);
});

const PORT = process.env.PORT || 3000;
init().then(() => app.listen(PORT, () => console.log(`PgTasks on ${PORT}`)));
