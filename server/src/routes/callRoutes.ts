import { Router } from 'express';
import { callService } from '../services/callService.js';
import { reportService } from '../services/reportService.js';

export const callRoutes = Router();

callRoutes.post('/calls/originate', async (req, res, next) => {
  try {
    const { application, destination, callerid, caller, responseurl, variable, priority, vmdetect } =
      req.body || {};

    if (!application || !destination || !callerid || !caller) {
      res.status(400).json({
        ok: false,
        error: 'application, destination, callerid ve caller alanları zorunludur.',
      });
      return;
    }

    const data = await callService.originate({
      application,
      destination,
      callerid,
      caller,
      responseurl,
      variable,
      priority,
      vmdetect,
    });

    res.json({ ok: true, data });
  } catch (err) {
    next(err);
  }
});

callRoutes.post('/calls/hangup', async (req, res, next) => {
  try {
    const { uniqueid } = req.body || {};
    if (!uniqueid) {
      res.status(400).json({ ok: false, error: 'uniqueid alanı zorunludur.' });
      return;
    }
    const data = await callService.hangup(String(uniqueid));
    res.json({ ok: true, data });
  } catch (err) {
    next(err);
  }
});

callRoutes.post('/calls/redirect', async (req, res, next) => {
  try {
    const { uniqueid, redirectexten, application } = req.body || {};
    if (!uniqueid || !redirectexten) {
      res.status(400).json({ ok: false, error: 'uniqueid ve redirectexten alanları zorunludur.' });
      return;
    }
    const data = await callService.redirect({
      uniqueid: String(uniqueid),
      redirectexten: String(redirectexten),
      application: application ? String(application) : '',
    });
    res.json({ ok: true, data });
  } catch (err) {
    next(err);
  }
});

callRoutes.post('/calls/spy', async (req, res, next) => {
  try {
    const { listenexten, spyexten } = req.body || {};
    if (!listenexten || !spyexten) {
      res.status(400).json({ ok: false, error: 'listenexten ve spyexten alanları zorunludur.' });
      return;
    }
    const data = await callService.spy(String(listenexten), String(spyexten));
    res.json({ ok: true, data });
  } catch (err) {
    next(err);
  }
});

callRoutes.get('/dids', async (_req, res, next) => {
  try {
    const data = await reportService.getDidList();
    res.json({ ok: true, data });
  } catch (err) {
    next(err);
  }
});

callRoutes.post('/reports/cdr', async (req, res, next) => {
  try {
    const { startdate, enddate } = req.body || {};
    if (!startdate || !enddate) {
      res.status(400).json({ ok: false, error: 'startdate ve enddate (YYYY-MM-DD) zorunludur.' });
      return;
    }
    const data = await reportService.getCdr(req.body);
    res.json({ ok: true, data });
  } catch (err) {
    next(err);
  }
});

callRoutes.post('/reports/recording', async (req, res, next) => {
  try {
    const { startdate, enddate, uniqueid, recordingfile } = req.body || {};
    if (!startdate || !enddate || (!uniqueid && !recordingfile)) {
      res.status(400).json({
        ok: false,
        error: 'startdate, enddate ve (uniqueid veya recordingfile) zorunludur.',
      });
      return;
    }
    const data = await reportService.getRecording({ startdate, enddate, uniqueid, recordingfile });
    res.json({ ok: true, data });
  } catch (err) {
    next(err);
  }
});
