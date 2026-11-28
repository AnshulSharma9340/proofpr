import React, { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { supabase } from './supabase.js';

function App() {
  const [orders, setOrders] = useState([]);
  const [error, setError] = useState('');

  async function loadOrders() {
    const { data, error } = await supabase.from('orders').select('*');
    if (error) setError(error.message);
    else setOrders(data);
  }

  return (
    <main style={{ fontFamily: 'system-ui', maxWidth: 640, margin: '40px auto' }}>
      <h1>VibeStore</h1>
      <p>Handmade candles, shipped across India.</p>
      <button onClick={loadOrders}>Admin: load all orders</button>
      {error && <p>{error}</p>}
      <ul>
        {orders.map((o) => (
          <li key={o.id}>
            #{o.id} {o.email} ₹{o.total}
          </li>
        ))}
      </ul>
    </main>
  );
}

createRoot(document.getElementById('root')).render(<App />);
