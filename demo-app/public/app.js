// QuickNotes frontend

const ADMIN_API_KEY = 'demo_admin_key_7f3a9c2e1b5d4086';

let token = localStorage.getItem('token');

async function api(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...(options.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'Request failed');
  return data;
}

const $ = (id) => document.getElementById(id);

async function showApp() {
  const me = await api('/api/me');
  $('who').textContent = me.name;
  $('profile-name').value = me.name;
  $('profile-bio').value = me.bio;
  $('login-section').classList.add('hidden');
  $('app-section').classList.remove('hidden');
  await Promise.all([loadNotes(), loadProducts(), loadOrders()]);
}

async function loadNotes() {
  const notes = await api('/api/notes');
  $('notes').innerHTML = notes.map((n) => `<li><strong>${n.title}</strong>: ${n.body}</li>`).join('');
}

async function loadProducts() {
  const products = await api('/api/products');
  $('products').innerHTML = products
    .map((p) => `<p>${p.name} — ₹${p.price} <button data-product="${p.id}" class="buy">Buy now</button></p>`)
    .join('');
  document.querySelectorAll('.buy').forEach((btn) => {
    btn.addEventListener('click', async () => {
      await api('/api/orders', { method: 'POST', body: JSON.stringify({ productId: btn.dataset.product, quantity: 1 }) });
      await loadOrders();
    });
  });
}

async function loadOrders() {
  const orders = await api('/api/orders');
  $('orders').innerHTML = orders.map((o) => `<li>#${o.id} ${o.productId} — ₹${o.total}</li>`).join('');
}

$('login-btn').addEventListener('click', async () => {
  try {
    const data = await api('/api/login', {
      method: 'POST',
      body: JSON.stringify({ email: $('email').value, password: $('password').value }),
    });
    token = data.token;
    localStorage.setItem('token', token);
    await showApp();
  } catch (err) {
    $('login-msg').textContent = err.message;
  }
});

$('logout').addEventListener('click', (e) => {
  e.preventDefault();
  localStorage.removeItem('token');
  location.reload();
});

$('add-note').addEventListener('click', async () => {
  await api('/api/notes', { method: 'POST', body: JSON.stringify({ title: $('note-title').value, body: $('note-body').value }) });
  $('note-title').value = '';
  $('note-body').value = '';
  await loadNotes();
});

$('save-profile').addEventListener('click', async () => {
  const data = await api('/api/profile', {
    method: 'POST',
    body: JSON.stringify({ name: $('profile-name').value, bio: $('profile-bio').value }),
  });
  $('profile-msg').textContent = 'Saved!';
  $('who').textContent = data.name;
});

$('load-users').addEventListener('click', async () => {
  const users = await api('/api/admin/users', { headers: { 'x-admin-key': ADMIN_API_KEY } });
  $('admin-users').innerHTML = users.map((u) => `<li>${u.name} (${u.email})</li>`).join('');
});

if (token) showApp().catch(() => localStorage.removeItem('token'));
