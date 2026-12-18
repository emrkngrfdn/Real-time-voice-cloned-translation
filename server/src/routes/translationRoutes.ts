import { Router } from 'express';
import { claudeService } from '../services/claudeService.js';
import { sixGService } from '../services/sixGService.js';

export const translationRoutes = Router();

/**
 * Sadece Claude API üzerinden düşük gecikmeli çeviri testi.
 */
translationRoutes.post('/translate', async (req, res, next) => {
  try {
    const { text, sourceLang = 'tr-TR', targetLang = 'en-US', mode = 'final' } = req.body || {};
    if (!text || !String(text).trim()) {
      res.status(400).json({ ok: false, error: 'text alanı zorunludur.' });
      return;
    }

    const result = await claudeService.translate({
      text: String(text),
      sourceLang: String(sourceLang),
      targetLang: String(targetLang),
      mode: mode === 'draft' ? 'draft' : 'final',
    });

    res.json({ ok: true, ...result });
  } catch (err) {
    next(err);
  }
});

/**
 * Tam Ses Çevirisi + 6G İletim Hattı:
 * 1) STT metnini Claude API (claude-sonnet-5-5) ile çevirir
 * 2) Çevrilen metni Grup 9 6G Servisine (POST /api/6g/transmit) gönderir
 */
translationRoutes.post('/translate-and-transmit', async (req, res, next) => {
  try {
    const {
      text,
      sourceLang = 'tr-TR',
      targetLang = 'en-US',
      rawMediaKb = 1200,
      targetPhone = '',
      skipSixG = false,
    } = req.body || {};

    if (!text || !String(text).trim()) {
      res.status(400).json({ ok: false, error: 'text alanı zorunludur.' });
      return;
    }

    // 1. Claude API ile anlık çeviri
    const translation = await claudeService.translate({
      text: String(text),
      sourceLang: String(sourceLang),
      targetLang: String(targetLang),
    });

    // 2. 6G Simülasyon Katmanına iletim (POST /api/6g/transmit)
    let sixGResult = null;
    let sixGError: string | null = null;

    if (!skipSixG) {
      try {
        sixGResult = await sixGService.transmit({
          source: 'voice_translation',
          text: translation.translatedText,
          raw_media_kb: Number(rawMediaKb) || 1200,
          target_phone: String(targetPhone || '').trim(),
        });
        if (!sixGResult.ok) {
          sixGError = `6G servisi HTTP ${sixGResult.status} döndürdü.`;
        }
      } catch (err) {
        sixGError =
          err instanceof Error
            ? `6G servisine ulaşılamadı: ${err.message}`
            : '6G servisine ulaşılamadı.';
      }
    }

    res.json({
      ok: true,
      originalText: translation.originalText,
      translatedText: translation.translatedText,
      model: translation.model,
      translateLatencyMs: translation.latencyMs,
      sixG: sixGResult,
      sixGError,
    });
  } catch (err) {
    next(err);
  }
});

/**
 * Çeviri olmadan doğrudan 6G /api/6g/transmit uç noktasını test etmek için proxy.
 */
translationRoutes.post('/6g/transmit', async (req, res, next) => {
  try {
    const { source = 'voice_translation', text, raw_media_kb = 1200, target_phone = '' } =
      req.body || {};
    if (!text || !String(text).trim()) {
      res.status(400).json({ ok: false, error: 'text alanı zorunludur.' });
      return;
    }

    const result = await sixGService.transmit({
      source: source === 'lip_reading' ? 'lip_reading' : 'voice_translation',
      text: String(text),
      raw_media_kb: Number(raw_media_kb) || 1200,
      target_phone: String(target_phone || ''),
    });

    res.status(result.ok ? 200 : 502).json({ ok: result.ok, ...result });
  } catch (err) {
    next(err);
  }
});
