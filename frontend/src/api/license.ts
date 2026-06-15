import { api } from './request';

export interface LicenseStatus {
  state: string; // none | active | grace | expired | invalid
  license_no: string | null;
  fingerprint_current: string;
  fingerprint_bound: string | null;
  fingerprint_match: boolean | null;
  issued_at: string | null;
  expires_at: string | null;
  grace_until: string | null;
  grace_days: number | null;
  modules: string[];
  plugin_keys: string[];
  feature_flags: Record<string, unknown>;
  quota: {
    projects: { used: number; limit: number | null };
    users: { used: number; limit: number | null };
  };
}

export interface FingerprintInfo {
  fingerprint: string;
  install_uuid: string;
  algorithm: string;
  hostname: string;
}

export const fetchLicenseStatus = () => api.get<LicenseStatus>('/license/status');

export const fetchFingerprint = () => api.get<FingerprintInfo>('/license/fingerprint');

export const importLicense = (file: File) => {
  const fd = new FormData();
  fd.append('file', file);
  return api.post('/license/import', fd);
};
