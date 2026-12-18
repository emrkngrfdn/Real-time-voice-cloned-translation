import { useState, type FormEvent } from 'react';
import { Mic, MicOff, Pause, Phone, PhoneOff, Play } from 'lucide-react';
import type { SipPhoneSnapshot } from '../core/SipPhoneEngine';

interface SoftphoneProps {
  snapshot: SipPhoneSnapshot;
  callDurationSec: number;
  onCall: (target: string) => void;
  onHangup: () => void;
  onToggleMute: () => void;
  onToggleHold: () => void;
  onSendDtmf: (tone: string) => void;
}

const DIAL_KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '*', '0', '#'];

function formatDuration(totalSec: number): string {
  const m = String(Math.floor(totalSec / 60)).padStart(2, '0');
  const s = String(totalSec % 60).padStart(2, '0');
  return `${m}:${s}`;
}

export function Softphone({
  snapshot,
  callDurationSec,
  onCall,
  onHangup,
  onToggleMute,
  onToggleHold,
  onSendDtmf,
}: SoftphoneProps) {
  const [target, setTarget] = useState('102');

  const isRegistered = snapshot.registrationState === 'registered';
  const isBusy = snapshot.callState !== 'idle';
  const isInCall = snapshot.callState === 'in_call';

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!isBusy && target.trim()) {
      onCall(target.trim());
    }
  };

  const handleKeyPress = (digit: string) => {
    if (isInCall) {
      onSendDtmf(digit);
    } else {
      setTarget((prev) => prev + digit);
    }
  };

  const statusText =
    snapshot.callState === 'dialing'
      ? 'Aranıyor...'
      : snapshot.callState === 'ringing'
        ? 'Gelen Arama'
        : snapshot.callState === 'in_call'
          ? snapshot.isOnHold
            ? 'Beklemede'
            : 'Görüşmede'
          : isRegistered
            ? 'Aramaya Hazır'
            : 'Önce SIP Bağlantısı Kurun';

  return (
    <section className="card">
      <div className="card-title">
        <span>
          <Phone size={18} /> Softphone
        </span>
        {snapshot.extension && <span className="badge">Dahili: {snapshot.extension}</span>}
      </div>

      {snapshot.lastError && <div className="alert">{snapshot.lastError}</div>}

      <div className="call-display">
        <div className="status">{statusText}</div>
        <div className="party">{isBusy ? snapshot.remoteParty : target || '—'}</div>
        <div className="timer">{isInCall ? formatDuration(callDurationSec) : '00:00'}</div>
      </div>

      <form onSubmit={handleSubmit}>
        <div className="field">
          <label>Aranacak Dahili / Numara</label>
          <input
            className="input"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            placeholder="Örn: 102 veya 05XXXXXXXXX"
            disabled={isBusy}
          />
        </div>

        <div className="dialpad">
          {DIAL_KEYS.map((key) => (
            <button
              key={key}
              type="button"
              className="dial-key"
              onClick={() => handleKeyPress(key)}
            >
              {key}
            </button>
          ))}
        </div>

        <div className="call-actions">
          {!isBusy ? (
            <button
              type="submit"
              className="btn btn-success full"
              disabled={!isRegistered || !target.trim()}
            >
              <Phone size={17} /> Sesli Ara
            </button>
          ) : (
            <>
              <button
                type="button"
                className={`btn btn-ghost ${snapshot.isMuted ? 'active' : ''}`}
                disabled={!isInCall}
                onClick={onToggleMute}
              >
                {snapshot.isMuted ? <MicOff size={16} /> : <Mic size={16} />}
                {snapshot.isMuted ? 'Sesi Aç' : 'Sessize Al'}
              </button>

              <button
                type="button"
                className={`btn btn-ghost ${snapshot.isOnHold ? 'active' : ''}`}
                disabled={!isInCall}
                onClick={onToggleHold}
              >
                {snapshot.isOnHold ? <Play size={16} /> : <Pause size={16} />}
                {snapshot.isOnHold ? 'Devam Et' : 'Beklet'}
              </button>

              <button type="button" className="btn btn-danger full" onClick={onHangup}>
                <PhoneOff size={17} /> Çağrıyı Sonlandır
              </button>
            </>
          )}
        </div>
      </form>
    </section>
  );
}
