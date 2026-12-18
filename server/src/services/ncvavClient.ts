import { env } from '../config/env.js';

export class NcvavApiError extends Error {
  public readonly statusCode: number;
  public readonly details?: unknown;

  constructor(message: string, statusCode = 502, details?: unknown) {
    super(message);
    this.name = 'NcvavApiError';
    this.statusCode = statusCode;
    this.details = details;
  }
}

class NcvavClient {
  private cachedToken: string | null = env.ncvavToken || null;

  /**
   * Token'ı .env içindeki NCVAV_TOKEN'dan okur; boşsa NCVAV_USERNAME + NCVAV_PASSWORD
   * ile POST /gettoken/gettoken çağrısı yaparak token üretir.
   */
  public async getToken(forceRefresh = false): Promise<string> {
    if (!forceRefresh && this.cachedToken) {
      return this.cachedToken;
    }

    if (!forceRefresh && env.ncvavToken) {
      this.cachedToken = env.ncvavToken;
      return this.cachedToken;
    }

    if (!env.ncvavUsername || !env.ncvavPassword) {
      throw new NcvavApiError(
        'NCVAV kimlik bilgileri eksik. Lütfen .env dosyasına NCVAV_TOKEN veya NCVAV_USERNAME/NCVAV_PASSWORD ekleyin.',
        503,
      );
    }

    const url = `${env.ncvavApiUrl}/gettoken/gettoken`;
    const response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        username: env.ncvavUsername,
        password: env.ncvavPassword,
      },
      body: '',
    });

    const rawText = await response.text();
    if (!response.ok) {
      throw new NcvavApiError(
        `NCVAV gettoken isteği başarısız (${response.status})`,
        response.status,
        rawText,
      );
    }

    const parsed = this.parseBody(rawText);
    const token =
      typeof parsed === 'string'
        ? parsed.trim()
        : typeof parsed === 'object' && parsed !== null
          ? String(
              (parsed as Record<string, unknown>).token ||
                (parsed as Record<string, unknown>).TOKENKEY ||
                (parsed as Record<string, unknown>).tokenkey ||
                '',
            ).trim()
          : '';

    if (!token || token === '-1') {
      throw new NcvavApiError('NCVAV gettoken geçerli bir token döndürmedi.', 401, parsed);
    }

    this.cachedToken = token;
    return token;
  }

  /**
   * NCVAV dokümantasyonuna göre tüm uç noktalar POST metodu ile çağrılır
   * ve token bilgisi HTTP header içerisinde gönderilir.
   */
  public async post<T = unknown>(
    endpoint: string,
    payload?: Record<string, unknown>,
  ): Promise<T> {
    const token = await this.getToken();
    const cleanPath = endpoint.replace(/^\/+/, '');
    const url = `${env.ncvavApiUrl}/${cleanPath}`;

    const response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        token,
      },
      body: payload ? JSON.stringify(payload) : '',
    });

    const rawText = await response.text();
    if (!response.ok) {
      throw new NcvavApiError(
        `NCVAV API hatası (${cleanPath} -> HTTP ${response.status})`,
        response.status,
        rawText,
      );
    }

    const parsed = this.parseBody(rawText);

    // NCVAV dokümanı: -1 => Hata, 0 => Değişiklik yapılmadı, n => Etkilenen işlem sayısı
    if (parsed === -1 || parsed === '-1') {
      throw new NcvavApiError(
        `NCVAV işlem hatası döndürdü (-1): ${cleanPath}`,
        400,
        parsed,
      );
    }

    return parsed as T;
  }

  private parseBody(rawText: string): unknown {
    const trimmed = rawText.trim();
    if (!trimmed) return null;
    try {
      return JSON.parse(trimmed);
    } catch {
      return trimmed;
    }
  }
}

export const ncvavClient = new NcvavClient();
