import { useState, type FormEvent } from 'react';
import { LogIn, LogOut, Plus, ShieldCheck } from 'lucide-react';
import { api } from '../core/api';
import type { RegistrationState } from '../core/SipPhoneEngine';

interface RegisterPanelProps {
  registrationState: RegistrationState;
  sipDomain: string;
  apiConfigured: boolean;
  onConnect: (extension: string, password: string, displayName?: string) => void;
  onDisconnect: () => void;
  onExtensionCreated?: () => void;
}

const STATE_LABELS: Record<RegistrationState, { text: string; cls: string }> = {
  disconnected: { text: 'Çevrimdışı', cls: '' },
  connecting: { text: 'Bağlanıyor...', cls: 'warn' },
  connected: { text: 'WSS Bağlı', cls: 'warn' },
  registered: { text: 'Kayıtlı (Hazır)', cls: 'ok' },
  registration_failed: { text: 'Kayıt Hatası', cls: 'err' },
};

export function RegisterPanel({
  registrationState,
  sipDomain,
  apiConfigured,
  onConnect,
  onDisconnect,
  onExtensionCreated,
}: RegisterPanelProps) {
  const [extension, setExtension] = useState('901-SOLVEDEMO');
  const [password, setPassword] = useState('');
  const [displayName, setDisplayName] = useState('Grup 9 - 901');

  const [showCreate, setShowCreate] = useState(false);
  const [newExt, setNewExt] = useState('');
  const [newPass, setNewPass] = useState('');
  const [newName, setNewName] = useState('');
  const [createMsg, setCreateMsg] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const isConnected =
    registrationState === 'registered' ||
    registrationState === 'connecting' ||
    registrationState === 'connected';

  const statusMeta = STATE_LABELS[registrationState];

  const handleLogin = (e: FormEvent) => {
    e.preventDefault();
    if (!extension.trim() || !password.trim()) return;
    onConnect(extension.trim(), password.trim(), displayName.trim() || extension.trim());
  };

  const handleCreateExtension = async (e: FormEvent) => {
    e.preventDefault();
    setCreateMsg(null);
    setCreating(true);
    try {
      await api.createExtension({
        extension: newExt.trim(),
        password: newPass.trim(),
        displayname: newName.trim() || `WebRTC ${newExt.trim()}`,
        webrtc: 'yes',
        codecs: 'alaw,ulaw',
        recordings: 'yes',
      });
      setCreateMsg(`Dahili ${newExt.trim()} WebRTC aktif olarak oluşturuldu.`);
      setExtension(newExt.trim());
      setPassword(newPass.trim());
      setDisplayName(newName.trim() || `WebRTC ${newExt.trim()}`);
      setNewExt('');
      setNewPass('');
      setNewName('');
      onExtensionCreated?.();
    } catch (err) {
      setCreateMsg(err instanceof Error ? err.message : 'Dahili oluşturulamadı.');
    } finally {
      setCreating(false);
    }
  };

  return (
    <section className="card">
      <div className="card-title">
        <span>
          <ShieldCheck size={18} /> SIP Oturumu
        </span>
        <span className={`badge ${statusMeta.cls}`}>{statusMeta.text}</span>
      </div>

      <form onSubmit={handleLogin}>
        <div className="field">
          <label>WebRTC Kullanıcı Adı ({sipDomain})</label>
          <input
            className="input"
            value={extension}
            onChange={(e) => setExtension(e.target.value)}
            placeholder="Örn: 901-SOLVEDEMO"
            disabled={isConnected}
            required
          />
        </div>

        <div className="field">
          <label>SIP Parola</label>
          <input
            className="input"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Dahili şifresi"
            disabled={isConnected}
            required
          />
        </div>

        <div className="field">
          <label>Görünen İsim</label>
          <input
            className="input"
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            placeholder="Örn: Ahmet Yılmaz"
            disabled={isConnected}
          />
        </div>

        {!isConnected ? (
          <button type="submit" className="btn btn-primary">
            <LogIn size={16} /> Santrale Bağlan (REGISTER)
          </button>
        ) : (
          <button
            type="button"
            className="btn btn-danger"
            style={{ width: '100%' }}
            onClick={onDisconnect}
          >
            <LogOut size={16} /> Bağlantıyı Kes
          </button>
        )}
      </form>

      <hr className="divider" />

      <button
        type="button"
        className="btn btn-ghost btn-sm"
        style={{ width: '100%' }}
        onClick={() => setShowCreate((v) => !v)}
        disabled={!apiConfigured}
        title={!apiConfigured ? 'Önce .env dosyasına NCVAV_TOKEN ekleyin' : undefined}
      >
        <Plus size={15} /> Yeni WebRTC Dahili Oluştur (API)
      </button>

      {showCreate && (
        <form onSubmit={handleCreateExtension} style={{ marginTop: 12 }}>
          {createMsg && <div className="alert info">{createMsg}</div>}
          <div className="field">
            <label>Yeni Dahili (Rakam)</label>
            <input
              className="input"
              value={newExt}
              onChange={(e) => setNewExt(e.target.value)}
              placeholder="Örn: 102"
              required
            />
          </div>
          <div className="field">
            <label>Parola</label>
            <input
              className="input"
              type="password"
              value={newPass}
              onChange={(e) => setNewPass(e.target.value)}
              placeholder="En az 4 karakter"
              required
            />
          </div>
          <div className="field">
            <label>İsim</label>
            <input
              className="input"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Örn: Kullanıcı 102"
            />
          </div>
          <button type="submit" className="btn btn-primary btn-sm" disabled={creating}>
            {creating ? 'Oluşturuluyor...' : 'WebRTC Dahili Ekle'}
          </button>
        </form>
      )}
    </section>
  );
}
