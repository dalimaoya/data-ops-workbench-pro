import { api } from './request';

export interface DesignFieldDef {
  field_key: string;
  label?: string;
  field_type: string;
  db_mapping_field: string;
  default_value?: string | null;
  default_reuse_last?: boolean;
  enum_values?: unknown[] | null;
  display_order?: number;
  is_required?: boolean;
  is_readonly?: boolean;
  is_visible?: boolean;
  remark?: string | null;
}

export interface DesignValidationRule {
  field_key?: string | null;
  rule_type: string;
  config?: Record<string, unknown>;
  error_message?: string | null;
  severity?: string;
}

export interface ActiveDesign {
  form_id: number;
  design_mode: string;
  version: { id: number; version_no: number; status: string } | null;
  /** design_json: { headerGroups?: { label, span }[] } (P-C2 ④) + future layout. */
  design?: { headerGroups?: { label: string; span: number }[] } & Record<string, unknown>;
  fields: DesignFieldDef[];
  validations: DesignValidationRule[];
  available_columns: string[];
}

export interface DesignVersionRef {
  id: number;
  form_id: number;
  version_no: number;
  status: string;
}

export const getActiveDesign = (formId: number) =>
  api.get<ActiveDesign>(`/form-design/forms/${formId}/active`);

export const createDesignVersion = (
  formId: number,
  data: { fields: DesignFieldDef[]; validations?: DesignValidationRule[]; design?: Record<string, unknown> },
) => api.post<DesignVersionRef>(`/form-design/forms/${formId}/versions`, data);

export const activateDesignVersion = (versionId: number) =>
  api.post<DesignVersionRef>(`/form-design/versions/${versionId}/activate`, {});
