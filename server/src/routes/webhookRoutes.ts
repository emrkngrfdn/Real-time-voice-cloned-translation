import { Router } from 'express';
import { env } from '../config/env.js';
import { eventStore } from '../services/eventStore.js';

export const webhookRoutes = Router();

/**
 * NCVAV Event URL alıcısı (eventurlset ile bu adres tanımlanabilir).
 */
webhookRoutes.post('/webhooks/ncvav', (req, res) => {
  const body = req.body as { events?: { urltoken?: string } } | undefined;

  if (env.ncvavWebhookToken) {
    const incomingToken = body?.events?.urltoken || req.header('x-urltoken') || '';
    if (incomingToken !== env.ncvavWebhookToken) {
      res.status(401).json({ ok: false, error: 'Geçersiz webhook token.' });
      return;
    }
  }

  const stored = eventStore.push(body);
  res.json({ ok: true, id: stored.id });
});

webhookRoutes.get('/events', (_req, res) => {
  res.json({ ok: true, events: eventStore.list() });
});

/**
 * Tarayıcıya canlı santral olaylarını iletmek için SSE akışı.
 */
webhookRoutes.get('/events/stream', (req, res) => {
  res.setHeader('Content-Type', 'text/event-stream');
  res.setHeader('Cache-Control', 'no-cache');
  res.setHeader('Connection', 'keep-alive');
  res.flushHeaders?.();

  res.write(`data: ${JSON.stringify({ type: 'connected', count: eventStore.list().length })}\n\n`);
  eventStore.subscribe(res);

  const heartbeat = setInterval(() => {
    res.write(': keepalive\n\n');
  }, 25000);

  req.on('close', () => {
    clearInterval(heartbeat);
  });
});
