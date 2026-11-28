'use client';

import { useState } from 'react';

export default function Home() {
  const [idea, setIdea] = useState('');
  const [summary, setSummary] = useState('');

  async function summarize() {
    const res = await fetch('https://api.openai.example/v1/chat/completions', {
      method: 'POST',
      headers: {
        'content-type': 'application/json',
        authorization: `Bearer ${process.env.NEXT_PUBLIC_OPENAI_API_KEY}`,
      },
      body: JSON.stringify({ model: 'gpt-x', messages: [{ role: 'user', content: `Summarize: ${idea}` }] }),
    });
    const data = await res.json();
    setSummary(data.choices?.[0]?.message?.content || '');
  }

  return (
    <main>
      <h1>NextNotes</h1>
      <p>Write a note and let AI summarize it.</p>
      <textarea value={idea} onChange={(e) => setIdea(e.target.value)} rows={4} cols={60} />
      <br />
      <button onClick={summarize}>Summarize with AI</button>
      <p>{summary}</p>
    </main>
  );
}
