import { ncvavClient } from './ncvavClient.js';

export type CallApplication =
  | 'EXTENSIONS'
  | 'OUTBOUND'
  | 'QUEUE'
  | 'IVR'
  | 'ANNOUNCE'
  | 'DYNAMIC';

export interface OriginateCallInput {
  application: CallApplication;
  destination: string;
  callerid: string;
  caller: Record<string, string>;
  responseurl?: string;
  variable?: string;
  priority?: string;
  vmdetect?: '0' | '1';
}

export interface RedirectCallInput {
  uniqueid: string;
  redirectexten: string;
  application?: string;
}

export const callService = {
  async originate(input: OriginateCallInput) {
    return ncvavClient.post('call/call', {
      application: input.application,
      destination: input.destination,
      callerid: input.callerid,
      responseurl: input.responseurl || '',
      variable: input.variable || '',
      priority: input.priority || '0',
      vmdetect: input.vmdetect || '0',
      caller: input.caller,
    });
  },

  async hangup(uniqueid: string) {
    return ncvavClient.post('call/hangup', { uniqueid });
  },

  async redirect(input: RedirectCallInput) {
    return ncvavClient.post('call/redirect', {
      redirectexten: input.redirectexten,
      application: input.application || '',
      uniqueid: input.uniqueid,
    });
  },

  async spy(listenexten: string, spyexten: string) {
    return ncvavClient.post('call/spy', { listenexten, spyexten });
  },
};
