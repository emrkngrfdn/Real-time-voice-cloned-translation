import { Phone, PhoneIncoming, PhoneOff } from 'lucide-react';

interface IncomingCallModalProps {
  remoteParty: string;
  onAnswer: () => void;
  onReject: () => void;
}

export function IncomingCallModal({ remoteParty, onAnswer, onReject }: IncomingCallModalProps) {
  return (
    <div className="incoming-overlay" role="dialog" aria-modal="true">
      <div className="incoming-card">
        <div className="ring-badge">
          <PhoneIncoming size={30} />
        </div>
        <p style={{ color: 'var(--muted)', fontSize: '0.85rem' }}>Gelen Sesli Arama</p>
        <h2 style={{ fontSize: '1.5rem', marginTop: 4 }}>{remoteParty}</h2>

        <div className="incoming-actions">
          <button type="button" className="btn btn-danger" onClick={onReject}>
            <PhoneOff size={17} /> Reddet
          </button>
          <button type="button" className="btn btn-success" onClick={onAnswer}>
            <Phone size={17} /> Cevapla
          </button>
        </div>
      </div>
    </div>
  );
}
