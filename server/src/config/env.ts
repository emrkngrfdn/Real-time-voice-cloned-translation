import dotenv from 'dotenv';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// Kök dizindeki .env dosyasını yükle (santral-webrtc/.env)
dotenv.config({ path: path.resolve(__dirname, '../../../.env') });

function parseList(value: string | undefined, fallback: string[]): string[] {
  if (!value || !value.trim()) return fallback;
  return value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);
}

export const env = {
  port: Number(process.env.PORT || 3001),
  clientOrigin: process.env.CLIENT_ORIGIN || 'http://localhost:5173',

  // 1. NCVAV REST API (capi.ncvav.com)
  ncvavApiUrl: (process.env.NCVAV_API_URL || 'https://capi.ncvav.com').replace(/\/+$/, ''),
  ncvavToken: (process.env.NCVAV_TOKEN || '').trim(),
  ncvavUsername: (process.env.NCVAV_USERNAME || '').trim(),
  ncvavPassword: (process.env.NCVAV_PASSWORD || '').trim(),
  ncvavWebhookToken: (process.env.NCVAV_WEBHOOK_TOKEN || '').trim(),

  // 2. Santral WebRTC / SIP
  sipWssUrl: (process.env.SIP_WSS_URL || 'wss://cls.ncvav.com:4443/ws').trim(),
  sipDomain: (process.env.SIP_DOMAIN || 'cls.ncvav.com').trim(),
  stunServers: parseList(process.env.STUN_SERVERS, ['stun:stun.l.google.com:19302']),

  // 3. Claude API (Konuşma Çevirisi)
  anthropicApiKey: (process.env.ANTHROPIC_API_KEY || '').trim(),
  anthropicModel: (process.env.ANTHROPIC_MODEL || 'claude-sonnet-5-5').trim(),
  anthropicApiUrl: (
    process.env.ANTHROPIC_API_URL || 'https://api.anthropic.com/v1/messages'
  ).trim(),

  // 4. Grup 9 - 6G Simülasyon Servisi
  sixGApiUrl: (process.env.SIXG_API_URL || 'https://grup9.solveline.com.tr').replace(/\/+$/, ''),
  sixGWsUrl: (process.env.SIXG_WS_URL || 'wss://grup9.solveline.com.tr/ws/6g/stream').trim(),
} as const;

export function hasNcvavCredentials(): boolean {
  return Boolean(env.ncvavToken || (env.ncvavUsername && env.ncvavPassword));
}

export function hasAnthropicKey(): boolean {
  return Boolean(env.anthropicApiKey);
}
