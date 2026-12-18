import { Router } from 'express';
import { extensionService } from '../services/extensionService.js';

export const extensionRoutes = Router();

extensionRoutes.get('/', async (req, res, next) => {
  try {
    const extension = typeof req.query.extension === 'string' ? req.query.extension : '';
    const data = await extensionService.list(extension);
    res.json({ ok: true, data });
  } catch (err) {
    next(err);
  }
});

extensionRoutes.post('/', async (req, res, next) => {
  try {
    const { displayname, extension, password } = req.body || {};
    if (!extension || !/^\d+$/.test(String(extension))) {
      res.status(400).json({ ok: false, error: 'extension alanı zorunlu ve yalnızca rakam olmalıdır.' });
      return;
    }
    if (!password || String(password).length < 4) {
      res.status(400).json({ ok: false, error: 'password alanı zorunlu ve en az 4 karakter olmalıdır.' });
      return;
    }

    const data = await extensionService.add({
      displayname: displayname || `Dahili ${extension}`,
      extension: String(extension),
      password: String(password),
      codecs: req.body.codecs,
      pickupgroup: req.body.pickupgroup,
      recordings: req.body.recordings,
      webrtc: req.body.webrtc || 'yes',
      callpermission: req.body.callpermission,
      callwaiting: req.body.callwaiting,
    });

    res.status(201).json({ ok: true, data });
  } catch (err) {
    next(err);
  }
});

extensionRoutes.delete('/:extension', async (req, res, next) => {
  try {
    const { extension } = req.params;
    const data = await extensionService.remove(extension);
    res.json({ ok: true, data });
  } catch (err) {
    next(err);
  }
});

/**
 * Canlı SIP kayıt durumu (extensionregstatus) + aktif görüşmeler (extensiontalk)
 */
extensionRoutes.get('/status', async (req, res, next) => {
  try {
    const extension = typeof req.query.extension === 'string' ? req.query.extension : '';
    const [regRes, talkRes] = await Promise.all([
      extensionService.getRegisterStatus(extension),
      extensionService.getTalkStatus(extension),
    ]);

    res.json({
      ok: true,
      registerstatus: regRes?.registerstatus ?? [],
      extensionstalk: talkRes?.extensionstalk ?? [],
    });
  } catch (err) {
    next(err);
  }
});
