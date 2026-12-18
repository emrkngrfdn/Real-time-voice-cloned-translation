import { ncvavClient } from './ncvavClient.js';

export interface CdrQueryInput {
  startdate: string;
  enddate: string;
  cli?: string;
  cld?: string;
  direction?: 'INBOUND' | 'OUTBOUND' | 'LOCAL' | 'OTHER' | '';
  status?: '1' | '0' | '';
  uniqueid?: string;
  limit?: string;
  offset?: string;
}

export interface RecordingQueryInput {
  startdate: string;
  enddate: string;
  uniqueid?: string;
  recordingfile?: string;
}

export const reportService = {
  async getCompanyInfo() {
    return ncvavClient.post('info/compinfo');
  },

  async getDidList() {
    return ncvavClient.post('did/didlist');
  },

  async getCdr(query: CdrQueryInput) {
    return ncvavClient.post('reports/cdr', {
      startdate: query.startdate,
      enddate: query.enddate,
      cdrid: '',
      eqcdrid: '',
      did: '',
      cli: query.cli || '',
      cld: query.cld || '',
      duration: '',
      billsec: '',
      ringtime: '',
      queryoperator: '',
      status: query.status || '',
      direction: query.direction || '',
      uniqueid: query.uniqueid || '',
      application: '',
      limit: query.limit || '50',
      offset: query.offset || '0',
      countonly: 'no',
    });
  },

  async getRecording(query: RecordingQueryInput) {
    return ncvavClient.post('reports/getrecording', {
      startdate: query.startdate,
      enddate: query.enddate,
      uniqueid: query.uniqueid || '',
      recordingfile: query.recordingfile || '',
    });
  },
};
