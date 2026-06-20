export type CapabilityKey = string;

export interface CapabilityContextValue {
  loading: boolean;
  error: string | null;
  status: Record<CapabilityKey, boolean>;
  isEnabled: (cap: CapabilityKey) => boolean;
  refresh: () => Promise<void>;
}
