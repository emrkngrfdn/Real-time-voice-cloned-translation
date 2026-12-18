import { useCallback, useEffect, useState } from 'react';
import { Activity, Phone, PhoneOff, RefreshCw, Terminal, Users } from 'lucide-react';
import { api, type RegisterStatusItem, type TalkStatusItem } from '../core/api';
import type { SipLogEntry } from '../core/SipPhoneEngine';

interface LiveStatusPanelProps {
  apiConfigured: boolean;
  canCall: boolean;
  currentExtension: string;
  logs: SipLogEntry[];
  refreshSignal: number;
  onQuickCall: (extension: string) => void;
}

export function LiveStatusPanel({
  apiConfigured,
  canCall,
  currentExtension,
  logs,
  refreshSignal,
  onQuickCall,
}: LiveStatusPanelProps) {
  const [registered, setRegistered] = useState<RegisterStatusItem[]>([]);
  const [talks, setTalks] = useState<TalkStatusItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    if (!apiConfigured) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.getExtensionsStatus();
      setRegistered(Array.isArray(res.registerstatus) ? res.registerstatus : []);
      setTalks(Array.isArray(res.extensionstalk) ? res.extensionstalk : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Santral durumu alınamadı.');
    } finally {
      setLoading(false);
    }
  }, [apiConfigured]);

  useEffect(() => {
    fetchStatus();
  }, [fetchStatus, refreshSignal]);

  const handleApiHangup = async (uniqueid?: string) => {
    if (!uniqueid) return;
    try {
      await api.hangupByUniqueId(uniqueid);
      fetchStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Çağrı sonlandırılamadı.');
    }
  };

  return (
    <section className="card">
      <div className="card-title">
        <span>
          <Activity size={18} /> Canlı Santral & Loglar
        </span>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={fetchStatus}
          disabled={!apiConfigured || loading}
        >
          <RefreshCw size={14} /> {loading ? 'Yenileniyor...' : 'Yenile'}
        </button>
      </div>

      {!apiConfigured && (
        <div className="alert info">
          <code>.env</code> dosyasında <code>NCVAV_TOKEN</code> henüz tanımlı değil. Token
          eklediğinizde çevrimiçi dahililer ve canlı görüşmeler burada listelenir.
        </div>
      )}

      {error && <div className="alert">{error}</div>}

      <div style={{ marginBottom: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: '0.84rem', marginBottom: 8, color: 'var(--muted)' }}>
          <Users size={15} /> Çevrimiçi Dahililer ({registered.length})
        </div>
        {registered.length === 0 ? (
          <div className="list-item" style={{ color: 'var(--muted)' }}>
            Kayıtlı çevrimiçi dahili bulunamadı.
          </div>
        ) : (
          <div className="list">
            {registered.map((item) => (
              <div className="list-item" key={`${item.extension}-${item.registeraddr || ''}`}>
                <div>
                  <strong>Dahili {item.extension}</strong>
                  <div className="meta">{item.device || item.registeraddr || 'WebRTC / SIP'}</div>
                </div>
                {item.extension !== currentExtension && (
                  <button
                    type="button"
                    className="btn btn-success btn-sm"
                    disabled={!canCall}
                    onClick={() => onQuickCall(item.extension)}
                  >
                    <Phone size={13} /> Ara
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      <div style={{ marginBottom: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: '0.84rem', marginBottom: 8, color: 'var(--muted)' }}>
          <Activity size={15} /> Aktif Görüşmeler ({talks.length})
        </div>
        {talks.length === 0 ? (
          <div className="list-item" style={{ color: 'var(--muted)' }}>
            Şu anda aktif görüşme yok.
          </div>
        ) : (
          <div className="list">
            {talks.map((t) => (
              <div className="list-item" key={t.uniqueid || `${t.extension}-${t.talknumber}`}>
                <div>
                  <strong>
                    {t.extension} ↔ {t.talknumber}
                  </strong>
                  <div className="meta">
                    {t.direction || 'CALL'} · {t.uniqueid || ''}
                  </div>
                </div>
                {t.uniqueid && (
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    onClick={() => handleApiHangup(t.uniqueid)}
                  >
                    <PhoneOff size={13} /> Kapat
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      <hr className="divider" />

      <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: '0.84rem', marginBottom: 8, color: 'var(--muted)' }}>
        <Terminal size={15} /> SIP / WebRTC Sinyal Logları
      </div>
      <div className="logs">
        {logs.length === 0 ? (
          <div className="log-row">Henüz olay yok. Bağlantı kurduğunuzda SIP olayları burada görünür.</div>
        ) : (
          logs.map((entry) => (
            <div key={entry.id} className={`log-row ${entry.level}`}>
              [{entry.time}] {entry.message}
            </div>
          ))
        )}
      </div>
    </section>
  );
}
