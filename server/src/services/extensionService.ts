import { ncvavClient } from './ncvavClient.js';

export interface CreateExtensionInput {
  displayname: string;
  extension: string;
  password: string;
  codecs?: string;
  pickupgroup?: string;
  recordings?: 'yes' | 'no';
  voicemail?: 'yes' | 'no';
  voice_email?: string;
  vmtexttomail?: 'yes' | 'no';
  webrtc?: 'yes' | 'no';
  callpermission?: '0' | '1' | '2' | '3';
  callwaiting?: 'yes' | 'no';
}

export interface RegisterStatusItem {
  company?: string;
  extension: string;
  registeraddr?: string;
  expiration?: string;
  device?: string;
}

export interface TalkStatusItem {
  company?: string;
  date?: string;
  extension: string;
  talknumber?: string;
  direction?: string;
  uniqueid?: string;
}

export const extensionService = {
  async list(extension = '') {
    return ncvavClient.post('extensions/extensionlist', { extension });
  },

  async add(input: CreateExtensionInput) {
    // WebRTC kullanımı için webrtc: "yes" varsayılan olarak açık tutulur
    const body = {
      displayname: input.displayname,
      extension: input.extension,
      password: input.password,
      codecs: input.codecs || 'alaw,ulaw',
      pickupgroup: input.pickupgroup || 'DEFAULT',
      recordings: input.recordings || 'yes',
      voicemail: input.voicemail || 'no',
      voice_email: input.voice_email || '',
      vmtexttomail: input.vmtexttomail || 'no',
      webrtc: input.webrtc || 'yes',
      callpermission: input.callpermission || '0',
      callwaiting: input.callwaiting || 'no',
    };
    return ncvavClient.post('extensions/extensionadd', body);
  },

  async remove(extension: string) {
    return ncvavClient.post('extensions/extensiondel', { extension });
  },

  async getRegisterStatus(extension = '') {
    return ncvavClient.post<{ registerstatus?: RegisterStatusItem[] }>(
      'extensions/extensionregstatus',
      { extension },
    );
  },

  async getTalkStatus(extension = '') {
    return ncvavClient.post<{ extensionstalk?: TalkStatusItem[] }>(
      'extensions/extensiontalk',
      { extension },
    );
  },
};
