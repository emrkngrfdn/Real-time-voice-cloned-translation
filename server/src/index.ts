import cors from 'cors';
import express, { type NextFunction, type Request, type Response } from 'express';
import { env, hasAnthropicKey, hasNcvavCredentials } from './config/env.js';
import { callRoutes } from './routes/callRoutes.js';
import { configRoutes } from './routes/configRoutes.js';
import { extensionRoutes } from './routes/extensionRoutes.js';
import { translationRoutes } from './routes/translationRoutes.js';
import { webhookRoutes } from './routes/webhookRoutes.js';
import { ClaudeApiError } from './services/claudeService.js';
import { NcvavApiError } from './services/ncvavClient.js';

const app = express();

app.use(
  cors({
    origin: env.clientOrigin,
    credentials: true,
  }),
);
app.use(express.json({ limit: '10mb' }));

app.use('/api', configRoutes);
app.use('/api/extensions', extensionRoutes);
app.use('/api', callRoutes);
app.use('/api', translationRoutes);
app.use('/api', webhookRoutes);

// Merkezi hata yakalayıcı
app.use((err: unknown, _req: Request, res: Response, _next: NextFunction) => {
  if (err instanceof NcvavApiError || err instanceof ClaudeApiError) {
    res.status(err.statusCode).json({
      ok: false,
      error: err.message,
      details: err.details,
    });
    return;
  }

  const message = err instanceof Error ? err.message : 'Beklenmeyen sunucu hatası';
  res.status(500).json({ ok: false, error: message });
});

app.listen(env.port, () => {
  console.log(`[Santral WebRTC + Çeviri API] http://localhost:${env.port} adresinde çalışıyor`);
  console.log(`[SIP/WebRTC] WSS=${env.sipWssUrl} | Domain=${env.sipDomain}`);
  console.log(
    `[NCVAV API] URL=${env.ncvavApiUrl} | Token=${hasNcvavCredentials() ? 'Hazır' : 'Eksik (.env)'}`,
  );
  console.log(
    `[Claude API] Model=${env.anthropicModel} | Key=${hasAnthropicKey() ? 'Hazır' : 'Eksik (.env)'}`,
  );
  console.log(`[6G Köprü] POST=${env.sixGApiUrl}/api/6g/transmit | WS=${env.sixGWsUrl}`);
});
