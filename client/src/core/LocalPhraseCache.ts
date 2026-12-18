export interface QuickPhrase {
  id: string;
  labelTr: string;
  category: 'emergency' | 'call' | 'custom';
  translations: Record<string, string>;
}

const CUSTOM_PHRASES_STORAGE_KEY = 'grup9_custom_quick_phrases_v1';

export function loadCustomQuickPhrases(): QuickPhrase[] {
  try {
    const raw = window.localStorage.getItem(CUSTOM_PHRASES_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as QuickPhrase[]) : [];
  } catch {
    return [];
  }
}

export function saveCustomQuickPhrases(phrases: QuickPhrase[]): void {
  try {
    window.localStorage.setItem(CUSTOM_PHRASES_STORAGE_KEY, JSON.stringify(phrases));
  } catch {
    // localStorage erişilemezse sessizce geç
  }
}

/**
 * SpeechNinja benzeri Hızlı İfade Panosu + Cihaz İçi Anlık Sözlük (< 5 ms).
 * Sık kullanılan selamlaşma, arama ve acil durum cümleleri Claude API'ye
 * gitmeden tarayıcı belleğinden anında çevrilir ve doğrudan 6G hattına iletilir.
 */
export const QUICK_PHRASES: QuickPhrase[] = [
  {
    id: 'emergency-help',
    labelTr: 'Acil yardım gerekiyor',
    category: 'emergency',
    translations: {
      tr: 'Acil yardım gerekiyor',
      en: 'Emergency help is needed',
      de: 'Dringende Hilfe wird benötigt',
      fr: "Besoin d'aide d'urgence",
      es: 'Se necesita ayuda de emergencia',
      ar: 'مطلوب مساعدة طارئة',
    },
  },
  {
    id: 'share-location',
    labelTr: 'Konumumu paylaşıyorum',
    category: 'emergency',
    translations: {
      tr: 'Konumumu paylaşıyorum',
      en: 'I am sharing my location',
      de: 'Ich teile meinen Standort',
      fr: 'Je partage ma position',
      es: 'Estoy compartiendo mi ubicación',
      ar: 'أشارك موقعي الآن',
    },
  },
  {
    id: 'i-am-safe',
    labelTr: 'Güvendeyim, iyiyim',
    category: 'emergency',
    translations: {
      tr: 'Güvendeyim, iyiyim',
      en: 'I am safe, I am okay',
      de: 'Ich bin in Sicherheit, mir geht es gut',
      fr: 'Je suis en sécurité, je vais bien',
      es: 'Estoy a salvo, estoy bien',
      ar: 'أنا بأمان وبخير',
    },
  },
  {
    id: 'can-you-hear',
    labelTr: 'Beni duyabiliyor musunuz?',
    category: 'call',
    translations: {
      tr: 'Beni duyabiliyor musunuz?',
      en: 'Can you hear me?',
      de: 'Können Sie mich hören?',
      fr: 'Pouvez-vous m’entendre ?',
      es: '¿Puede oírme?',
      ar: 'هل تسمعني؟',
    },
  },
  {
    id: 'wait-moment',
    labelTr: 'Bir dakika bekleyin',
    category: 'call',
    translations: {
      tr: 'Bir dakika bekleyin',
      en: 'Please wait a moment',
      de: 'Bitte warten Sie einen Moment',
      fr: 'Veuillez patienter un instant',
      es: 'Por favor, espere un momento',
      ar: 'يرجى الانتظار لحظة',
    },
  },
  {
    id: 'hello-how',
    labelTr: 'Merhaba, nasılsınız?',
    category: 'call',
    translations: {
      tr: 'Merhaba, nasılsınız?',
      en: 'Hello, how are you?',
      de: 'Hallo, wie geht es Ihnen?',
      fr: 'Bonjour, comment allez-vous ?',
      es: 'Hola, ¿cómo está?',
      ar: 'مرحباً، كيف حالك؟',
    },
  },
];

const BUILTIN_WORDS: Array<Record<string, string>> = [
  { tr: 'selam', en: 'Hello', de: 'Hallo', fr: 'Salut', es: 'Hola', ar: 'مرحباً' },
  { tr: 'merhaba', en: 'Hello', de: 'Hallo', fr: 'Bonjour', es: 'Hola', ar: 'مرحباً' },
  { tr: 'evet', en: 'Yes', de: 'Ja', fr: 'Oui', es: 'Sí', ar: 'نعم' },
  { tr: 'hayır', en: 'No', de: 'Nein', fr: 'Non', es: 'No', ar: 'لا' },
  { tr: 'tamam', en: 'Okay', de: 'Okay', fr: "D'accord", es: 'De acuerdo', ar: 'حسناً' },
  { tr: 'teşekkürler', en: 'Thank you', de: 'Danke', fr: 'Merci', es: 'Gracias', ar: 'شكراً' },
  { tr: 'teşekkür ederim', en: 'Thank you', de: 'Vielen Dank', fr: 'Merci beaucoup', es: 'Muchas gracias', ar: 'شكراً جزيلاً' },
  { tr: 'nasılsın', en: 'How are you?', de: 'Wie geht es dir?', fr: 'Comment ça va ?', es: '¿Cómo estás?', ar: 'كيف حالك؟' },
  { tr: 'nasılsınız', en: 'How are you?', de: 'Wie geht es Ihnen?', fr: 'Comment allez-vous ?', es: '¿Cómo está?', ar: 'كيف حالك؟' },
  { tr: 'iyiyim', en: 'I am fine', de: 'Mir geht es gut', fr: 'Je vais bien', es: 'Estoy bien', ar: 'أنا بخير' },
  { tr: 'anladım', en: 'I understand', de: 'Ich verstehe', fr: "J'ai compris", es: 'Entiendo', ar: 'فهمت' },
  { tr: 'yardım edin', en: 'Please help', de: 'Bitte helfen Sie', fr: "Aidez-moi s'il vous plaît", es: 'Por favor ayude', ar: 'الرجاء المساعدة' },
  { tr: 'acil durum', en: 'Emergency', de: 'Notfall', fr: 'Urgence', es: 'Emergencia', ar: 'حالة طوارئ' },
  { tr: 'görüşürüz', en: 'See you later', de: 'Bis später', fr: 'À bientôt', es: 'Hasta luego', ar: 'أراك لاحقاً' },
  { tr: 'hoşça kal', en: 'Goodbye', de: 'Auf Wiedersehen', fr: 'Au revoir', es: 'Adiós', ar: 'وداعاً' },
];

function shortLang(code: string): string {
  return code.split('-')[0].toLowerCase();
}

function normalizeText(text: string): string {
  return text
    .trim()
    .toLowerCase()
    .replace(/[.!?,;]+$/g, '')
    .replace(/\s+/g, ' ');
}

/**
 * Hibrit Çeviri Katmanı 1 (Edge / Tarayıcı İçi Önbellek):
 * - Dahili sık kalıplar + oturum içinde Claude'dan dönen çevirileri önbellekler.
 * - Eşleşme durumunda < 5 ms yanıt üretir.
 */
class LocalPhraseCache {
  private sessionCache = new Map<string, string>();
  private builtinIndex = new Map<string, Record<string, string>>();

  constructor() {
    for (const entry of BUILTIN_WORDS) {
      for (const [lang, phrase] of Object.entries(entry)) {
        this.builtinIndex.set(`${lang}:${normalizeText(phrase)}`, entry);
      }
    }
    for (const q of QUICK_PHRASES) {
      for (const [lang, phrase] of Object.entries(q.translations)) {
        this.builtinIndex.set(`${lang}:${normalizeText(phrase)}`, q.translations);
      }
    }
  }

  public lookup(text: string, sourceLang: string, targetLang: string): string | null {
    const src = shortLang(sourceLang);
    const tgt = shortLang(targetLang);
    const norm = normalizeText(text);
    if (!norm) return null;

    if (src === tgt) return text.trim();

    const sessionKey = `${src}->${tgt}:${norm}`;
    const fromSession = this.sessionCache.get(sessionKey);
    if (fromSession) return fromSession;

    const builtin = this.builtinIndex.get(`${src}:${norm}`);
    if (builtin && builtin[tgt]) {
      return builtin[tgt];
    }

    return null;
  }

  public remember(
    originalText: string,
    translatedText: string,
    sourceLang: string,
    targetLang: string,
  ): void {
    const src = shortLang(sourceLang);
    const tgt = shortLang(targetLang);
    const norm = normalizeText(originalText);
    if (!norm || !translatedText.trim()) return;

    const key = `${src}->${tgt}:${norm}`;
    this.sessionCache.set(key, translatedText.trim());

    // Bellek şişmesini önlemek için en fazla 300 cümle sakla
    if (this.sessionCache.size > 300) {
      const firstKey = this.sessionCache.keys().next().value;
      if (firstKey) this.sessionCache.delete(firstKey);
    }
  }
}

export const localPhraseCache = new LocalPhraseCache();
