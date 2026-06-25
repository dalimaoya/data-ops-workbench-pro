import { errText } from '../../utils/err';
import { useCallback, useEffect, useState } from 'react';
import { Card, Descriptions, Table, Tag, Space, Button, Typography, Input, Switch, Select, Tooltip, App, Breadcrumb, Tabs } from 'antd';
import { ArrowLeftOutlined, SyncOutlined, SaveOutlined, RollbackOutlined, ReloadOutlined, SafetyOutlined, MedicineBoxOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useNavigate, useParams } from 'react-router-dom';
import {
  fetchTable, fetchFields, fetchBackupVersions, previewRollback, executeRollback,
  updateTableConfig, updateField, syncTableFields,
  fetchMaskConfig, updateMaskConfig, exportMasked, checkTableStructure,
} from '../../api';
import type { ManagedTable, FieldConfig, BackupVersion } from '../../api/types';

// 脱敏规则选项(对齐后端 MASK_RULES;custom 暂不在内联表里配)。
const MASK_OPTS = [
  { value: '', label: '不脱敏' },
  { value: 'phone', label: '手机号' },
  { value: 'id_card', label: '身份证' },
  { value: 'name', label: '姓名' },
  { value: 'bank_card', label: '银行卡' },
];
function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
}

const SENS: Record<string, { label: string; color: string }> = {
  normal: { label: '普通', color: 'default' },
  sensitive: { label: '敏感', color: 'orange' },
  high_sensitive: { label: '高敏感', color: 'red' },
};

const triggerLabel = (t: string) =>
  t?.includes('form') ? '填报回写前' : t?.includes('rollback') ? '回退前' : t?.includes('writeback') ? '回写前' : (t || '手动');


// 字段里参与编辑、需要 diff/回写的列
type EditableField = Pick<FieldConfig, 'field_alias' | 'remark' | 'is_displayed' | 'is_editable' | 'is_required'>;
const EDIT_KEYS: (keyof EditableField)[] = ['field_alias', 'remark', 'is_displayed', 'is_editable', 'is_required'];

export default function TableDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const [table, setTable] = useState<ManagedTable | null>(null);
  const [fields, setFields] = useState<FieldConfig[] | null>(null);
  const [orig, setOrig] = useState<Record<number, FieldConfig>>({});
  const [alias, setAlias] = useState('');
  const [comment, setComment] = useState('');
  const [origMeta, setOrigMeta] = useState({ alias: '', comment: '' });
  const [versions, setVersions] = useState<BackupVersion[] | null>(null);
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [checking, setChecking] = useState(false);
  // 字段脱敏规则:field_name → 规则类型('' = 不脱敏)。
  const [maskMap, setMaskMap] = useState<Record<string, string>>({});
  const [maskOrig, setMaskOrig] = useState<Record<string, string>>({});

  const load = useCallback(() => {
    const tid = Number(id);
    setFields(null);
    fetchTable(tid).then((t) => {
      setTable(t);
      setAlias(t?.table_alias ?? '');
      setComment(t?.table_comment ?? '');
      setOrigMeta({ alias: t?.table_alias ?? '', comment: t?.table_comment ?? '' });
    });
    fetchFields(tid).then((fs) => {
      setFields(fs);
      const map: Record<number, FieldConfig> = {};
      fs.forEach((f) => { map[f.id] = { ...f }; });
      setOrig(map);
    });
    fetchMaskConfig(tid).then((mfs) => {
      const m: Record<string, string> = {};
      mfs.forEach((mf) => {
        const t = mf.mask_rule?.type;
        // custom 且无 pattern 视为「不脱敏」(我们用 custom-empty 作清除哨兵)
        m[mf.field_name] = t && t !== 'custom' ? t : (t === 'custom' && mf.mask_rule?.custom_pattern ? 'custom' : '');
      });
      setMaskMap(m); setMaskOrig({ ...m });
    }).catch(() => undefined);
  }, [id]);

  useEffect(load, [load]);

  const loadVersions = () => { setVersions(null); fetchBackupVersions(Number(id)).then(setVersions); };

  const setField = (fid: number, patch: Partial<FieldConfig>) =>
    setFields((p) => (p ? p.map((f) => (f.id === fid ? { ...f, ...patch } : f)) : p));

  const metaDirty = alias !== origMeta.alias || comment !== origMeta.comment;
  const changedFields = (fields ?? []).filter((f) => {
    const o = orig[f.id];
    return o && EDIT_KEYS.some((k) => f[k] !== o[k]);
  });
  const changedMask = Object.keys(maskMap).filter((fn) => (maskMap[fn] || '') !== (maskOrig[fn] || ''));
  const dirty = metaDirty || changedFields.length > 0 || changedMask.length > 0;

  const save = async () => {
    if (!table || !dirty) return;
    setSaving(true);
    try {
      const jobs: Promise<unknown>[] = [];
      if (metaDirty) jobs.push(updateTableConfig(table.id, { table_alias: alias, table_comment: comment }));
      changedFields.forEach((f) => jobs.push(updateField(f.id, {
        field_alias: f.field_alias, remark: f.remark,
        is_displayed: f.is_displayed, is_editable: f.is_editable, is_required: f.is_required,
      })));
      if (changedMask.length) {
        // '' = 清除:后端无 remove 路径,用 custom + 空 pattern 作 no-op 清除哨兵。
        const rules = changedMask.map((fn) => (maskMap[fn]
          ? { field_name: fn, rule_type: maskMap[fn] }
          : { field_name: fn, rule_type: 'custom', custom_pattern: '', custom_replace: '' }));
        jobs.push(updateMaskConfig(table.id, rules));
      }
      await Promise.all(jobs);
      const parts = [metaDirty && '表信息', changedFields.length && `${changedFields.length} 字段`, changedMask.length && `${changedMask.length} 脱敏规则`].filter(Boolean);
      message.success(`已保存(${parts.join(' + ')})`);
      load();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setSaving(false);
    }
  };

  const doStructCheck = async () => {
    if (!table) return;
    setChecking(true);
    try {
      const res = await checkTableStructure(table.id);
      if (res.status === 'changed') {
        modal.confirm({
          title: '表结构已变更',
          icon: null,
          content: `${res.message}。是否将当前结构设为新基线(确认接受本次变更)?`,
          okText: '更新基线', cancelText: '暂不',
          onOk: async () => { await checkTableStructure(table.id, true); message.success('已更新结构基线'); load(); },
          onCancel: () => load(),
        });
      } else {
        message[res.status === 'error' ? 'error' : 'success'](res.message);
        load();
      }
    } catch (e) {
      message.error(errText(e));
    } finally {
      setChecking(false);
    }
  };

  const doMaskedExport = async () => {
    if (!table) return;
    setExporting(true);
    try {
      const { blob, filename } = await exportMasked(table.id);
      downloadBlob(blob, filename);
      message.success('已脱敏导出');
    } catch (e) {
      message.error(errText(e));
    } finally {
      setExporting(false);
    }
  };

  const sync = () => {
    if (!table) return;
    modal.confirm({
      title: '从远端重新同步字段',
      icon: null,
      content: '将按物理表当前结构刷新字段清单(新增/缺失会被标记),已配置的中文名/口径会尽量保留。继续?',
      okText: '同步', cancelText: '取消',
      onOk: async () => {
        setSyncing(true);
        try {
          const r = await syncTableFields(table.id);
          message.success(r?.field_count != null ? `同步完成,共 ${r.field_count} 个字段` : '同步完成');
          load();
        } catch (e) {
          message.error(errText(e));
        } finally {
          setSyncing(false);
        }
      },
    });
  };

  const rollback = (v: BackupVersion) => {
    previewRollback(v.id).then((p) => {
      modal.confirm({
        title: `回退到备份 ${v.backup_version_no}`,
        icon: null,
        width: 480,
        content: (
          <Space orientation="vertical" size={6} style={{ marginTop: 8 }}>
            <span>当前 <b>{p.current_record_count}</b> 行 → 还原为备份的 <b>{p.backup_record_count}</b> 行</span>
            {p.warnings?.map((w, i) => <Typography.Text key={i} type="warning">⚠ {w}</Typography.Text>)}
            {p.blocking_warnings?.map((w, i) => <Typography.Text key={i} type="danger">✕ {w}</Typography.Text>)}
            <Typography.Text type="secondary">整表还原:覆盖该表当前数据(回退前会自动再备份一次,可再回退)。</Typography.Text>
          </Space>
        ),
        okText: '确认回退', cancelText: '取消',
        okButtonProps: { danger: true, disabled: !p.can_rollback || (p.blocking_warnings?.length ?? 0) > 0 },
        onOk: () => executeRollback(v.id)
          .then(() => { message.success('已整表回退'); loadVersions(); })
          .catch((e) => message.error(e.response?.data?.detail ?? '回退失败')),
      });
    }).catch((e) => message.error(e.response?.data?.detail ?? '预览失败'));
  };

  const sw = (fid: number, key: keyof EditableField, v: number) =>
    <Switch size="small" checked={!!v} onChange={(c) => setField(fid, { [key]: c ? 1 : 0 })} />;

  const fieldColumns: ColumnsType<FieldConfig> = [
    { title: '字段名', dataIndex: 'field_name', render: (v, r) => <Space><Typography.Text code>{v}</Typography.Text>{r.is_primary_key ? <Tag color="gold">PK</Tag> : null}</Space> },
    { title: '字段中文', dataIndex: 'field_alias', render: (v, r) => <Input size="small" value={v} variant="filled" style={{ width: 130 }} onChange={(e) => setField(r.id, { field_alias: e.target.value })} /> },
    { title: '类型', dataIndex: 'db_data_type', render: (v) => <Typography.Text type="secondary" style={{ fontSize: 12 }}>{v}</Typography.Text> },
    { title: '口径备注', dataIndex: 'remark', render: (v, r) => <Input size="small" value={v} variant="filled" placeholder="填口径/说明" style={{ width: 180 }} onChange={(e) => setField(r.id, { remark: e.target.value })} /> },
    { title: '可见', dataIndex: 'is_displayed', width: 56, render: (v, r) => sw(r.id, 'is_displayed', v) },
    { title: '可编辑', dataIndex: 'is_editable', width: 62, render: (v, r) => sw(r.id, 'is_editable', v) },
    { title: '必填', dataIndex: 'is_required', width: 56, render: (v, r) => sw(r.id, 'is_required', v) },
    { title: '敏感级', dataIndex: 'sensitivity_level', width: 90, render: (v) => <Tag color={SENS[v]?.color}>{SENS[v]?.label}</Tag> },
    {
      title: '脱敏规则', dataIndex: 'field_name', width: 120,
      render: (fn, r) => (
        <Select
          size="small" style={{ width: 104 }} options={MASK_OPTS}
          value={maskMap[r.field_name] ?? ''}
          onChange={(v) => setMaskMap((m) => ({ ...m, [r.field_name]: v }))}
        />
      ),
    },
  ];

  const versionColumns: ColumnsType<BackupVersion> = [
    { title: '备份版本', dataIndex: 'backup_version_no', render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
    { title: '备份时间', dataIndex: 'backup_time', width: 160, render: (v) => <Typography.Text type="secondary">{(v || '').replace('T', ' ').slice(0, 16)}</Typography.Text> },
    { title: '行数', dataIndex: 'record_count', width: 90 },
    { title: '触发', dataIndex: 'trigger_type', width: 110, render: (v) => <Tag>{triggerLabel(v)}</Tag> },
    { title: '状态', dataIndex: 'storage_status', width: 90, render: (v) => v === 'valid' ? <Tag color="green">有效</Tag> : <Tag>已过期</Tag> },
    {
      title: '操作', key: 'op', width: 110,
      render: (_, r) => <Button size="small" danger type="link" icon={<RollbackOutlined />} disabled={!r.can_rollback} onClick={() => rollback(r)}>回退</Button>,
    },
  ];

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Breadcrumb items={[{ title: <a onClick={() => navigate('/data/tables')}>库表管理</a> }, { title: table?.table_alias ?? '单表明细' }]} />

      <Card
        title={<Space><Button size="small" icon={<ArrowLeftOutlined />} onClick={() => navigate('/data/tables')} />单表明细</Space>}
        extra={
          <Space>
            <Tooltip title="对比远端表结构与基线,检测字段是否变更(影响回写/填报映射);变更后可更新基线。">
              <Button icon={<MedicineBoxOutlined />} loading={checking} onClick={doStructCheck}>检测结构</Button>
            </Tooltip>
            <Tooltip title="按字段脱敏规则导出明文 Excel(身份证/手机号等按规则打码)。这是独立的外送/报送文件,不含防篡改元信息、不可回导,避免脱敏值被写回业务表。">
              <Button icon={<SafetyOutlined />} loading={exporting} onClick={doMaskedExport}>脱敏导出</Button>
            </Tooltip>
            <Button icon={<SyncOutlined />} loading={syncing} onClick={sync}>同步字段</Button>
            <Button type="primary" icon={<SaveOutlined />} loading={saving} disabled={!dirty} onClick={save}>保存{dirty ? ' *' : ''}</Button>
          </Space>
        }
      >
        <Descriptions column={2} size="small" styles={{ label: { width: 110 } }}>
          <Descriptions.Item label="表名(物理)">{table?.table_name}</Descriptions.Item>
          <Descriptions.Item label="数据源 / 库">{table?.datasource_name} / {table?.db_name}</Descriptions.Item>
          <Descriptions.Item label="中文名"><Input size="small" value={alias} variant="filled" style={{ width: 220 }} onChange={(e) => setAlias(e.target.value)} /></Descriptions.Item>
          <Descriptions.Item label="主键"><Typography.Text code>{table?.primary_key_fields}</Typography.Text></Descriptions.Item>
          <Descriptions.Item label="库表中文备注" span={2}><Input size="small" value={comment} variant="filled" style={{ width: '60%' }} onChange={(e) => setComment(e.target.value)} /></Descriptions.Item>
        </Descriptions>
      </Card>

      <Card size="small">
        <Tabs
          defaultActiveKey="fields"
          onChange={(k) => { if (k === 'versions' && versions === null) loadVersions(); }}
          items={[
            {
              key: 'fields', label: '字段配置',
              children: <Table rowKey="id" loading={!fields} dataSource={fields ?? []} columns={fieldColumns} pagination={false} size="small" scroll={{ x: 'max-content' }} />,
            },
            {
              key: 'versions',
              label: '版本回退',
              children: (
                <Space orientation="vertical" size={10} style={{ width: '100%' }}>
                  <Space style={{ justifyContent: 'space-between', width: '100%' }}>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>每次回写前自动整表备份;回退=整表还原到某版本(管理员,危险操作)。</Typography.Text>
                    <Button size="small" icon={<ReloadOutlined />} onClick={loadVersions}>刷新</Button>
                  </Space>
                  <Table rowKey="id" loading={versions === null} dataSource={versions ?? []} columns={versionColumns} pagination={{ pageSize: 8 }} size="small" scroll={{ x: 'max-content' }} locale={{ emptyText: '该表暂无备份版本' }} />
                </Space>
              ),
            },
          ]}
        />
      </Card>
    </Space>
  );
}
