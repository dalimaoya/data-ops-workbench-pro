import { useEffect, useState } from 'react';
import { Modal, Upload, Steps, Space, Button, Typography, Alert, Table, Tag } from 'antd';
import { App } from 'antd';
import { InboxOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { batchImportValidate, batchImportConfirm, importWriteback } from '../../api';
import type { BatchImportValidate, BatchImportTable } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';
const STATUS: Record<string, { label: string; color: string }> = {
  matched: { label: '已匹配', color: 'green' },
  unmatched: { label: '未匹配', color: 'default' },
  error: { label: '错误', color: 'red' },
};

interface Props {
  open: boolean;
  datasourceId: number | null;
  datasourceName: string;
  scopeTableIds?: number[]; // 本次在库表管理选中的表(用于默认勾选 + 标记范围外)
  onClose: () => void;
  onDone: () => void;
}

export default function BatchImportWizard({ open, datasourceId, datasourceName, scopeTableIds, onClose, onDone }: Props) {
  const { message } = App.useApp();
  const [step, setStep] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<BatchImportValidate | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    if (open) { setStep(0); setResult(null); setPicked([]); setUploading(false); setConfirming(false); }
  }, [open]);

  const handleFile = async (file: File) => {
    if (!datasourceId) { message.warning('未确定数据源'); return; }
    setUploading(true);
    try {
      const r = await batchImportValidate(datasourceId, file);
      setResult(r);
      const matchedIds = (r.tables ?? []).filter((t) => t.status === 'matched' && t.table_config_id != null).map((t) => t.table_config_id as number);
      // 默认只勾选「本次所选范围内」的已匹配表;无范围则勾全部已匹配
      const scope = scopeTableIds ?? [];
      setPicked(scope.length ? matchedIds.filter((id) => scope.includes(id)) : matchedIds);
      setStep(1);
    } catch (e) {
      message.error(errText(e));
    } finally {
      setUploading(false);
    }
  };

  const doConfirm = async () => {
    if (!result) return;
    if (!picked.length) { message.warning('请至少选择一张已匹配的表'); return; }
    setConfirming(true);
    try {
      const results = await batchImportConfirm(result.batch_import_id, picked);
      // confirm 只生成导入任务+差异;对有差异的任务逐个回写真正写库。
      let written = 0;
      let totalRows = 0;
      let writeFail = 0;
      for (const r of results) {
        if (r.status !== 'error' && r.import_task_id && (r.diff_count ?? 0) > 0) {
          try {
            const w = await importWriteback(r.import_task_id);
            written += 1;
            totalRows += (w.updated ?? 0) + (w.inserted ?? 0);
          } catch {
            writeFail += 1;
          }
        }
      }
      message.success(
        `批量导入完成:${results.length} 张表已处理,写回 ${written} 张/共 ${totalRows} 行` +
        (writeFail ? `,${writeFail} 张回写失败` : ''),
      );
      onClose();
      onDone();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setConfirming(false);
    }
  };

  const scope = scopeTableIds ?? [];
  const outOfScope = (r: BatchImportTable) => scope.length > 0 && r.table_config_id != null && r.status === 'matched' && !scope.includes(r.table_config_id);

  const columns: ColumnsType<BatchImportTable> = [
    { title: '文件 / sheet', dataIndex: 'source_name', render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
    {
      title: '匹配到库表',
      render: (_, r) => r.table_config_id != null
        ? <Space orientation="vertical" size={0}><Space size={4}><span>{r.table_alias || r.table_name}</span>{outOfScope(r) ? <Tag color="orange">范围外</Tag> : null}</Space><Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.table_name}</Typography.Text></Space>
        : <Typography.Text type="secondary">—</Typography.Text>,
    },
    { title: '数据行', dataIndex: 'row_count', width: 80, render: (v) => v ?? 0 },
    { title: '状态', dataIndex: 'status', width: 90, render: (v, r) => <Space size={2} orientation="vertical"><Tag color={STATUS[v]?.color}>{STATUS[v]?.label ?? v}</Tag>{r.message ? <Typography.Text type="danger" style={{ fontSize: 11 }}>{r.message.slice(0, 40)}</Typography.Text> : null}</Space> },
  ];

  const matchedCount = (result?.tables ?? []).filter((t) => t.status === 'matched').length;

  const footer = step === 0
    ? [<Button key="c" onClick={onClose}>取消</Button>]
    : [
        <Button key="re" onClick={() => { setStep(0); setResult(null); setPicked([]); }}>重新上传</Button>,
        <Button key="ok" type="primary" loading={confirming} disabled={picked.length === 0} onClick={doConfirm}>确认导入({picked.length})</Button>,
      ];

  return (
    <Modal title="批量导入" open={open} onCancel={onClose} footer={footer} width={760} destroyOnHidden>
      <Steps current={step} size="small" style={{ margin: '8px 0 18px' }}
        items={[{ title: '上传压缩包/模板' }, { title: '匹配 · 确认' }]} />

      {step === 0 && (
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Alert type="info" showIcon title={`目标数据源:${datasourceName || '—'}`}
            description="上传「批量导出」得到的 zip(多张表模板),或单个/多 sheet 的 xlsx。匹配只看文件内嵌的库表信息,与导出/导入时选的目录无关:对不上的文件标「未匹配」且不可导入;能对上但不在本次所选范围的标「范围外」、默认不勾选(可手动勾)。" />
          <Upload.Dragger accept=".zip,.xlsx" maxCount={1} showUploadList={false} disabled={uploading || !datasourceId}
            beforeUpload={(file) => { handleFile(file as unknown as File); return false; }}>
            <p className="ant-upload-drag-icon"><InboxOutlined /></p>
            <p className="ant-upload-text">{uploading ? '解析匹配中…' : '点击或拖拽 zip / xlsx 到此上传'}</p>
            <p className="ant-upload-hint">支持平台导出的 .zip 批量包或 .xlsx 模板</p>
          </Upload.Dragger>
        </Space>
      )}

      {step === 1 && result && (
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Space>
            识别 {result.tables?.length ?? 0} 项,匹配 <Tag color="green">{matchedCount}</Tag>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>仅勾选「已匹配」的表会被导入回写</Typography.Text>
          </Space>
          <Table
            rowKey={(r) => (r.table_config_id != null ? `tc${r.table_config_id}` : `src:${r.source_name}`)}
            size="small"
            dataSource={result.tables ?? []}
            columns={columns}
            pagination={false}
            scroll={{ y: 320, x: 'max-content' }}
            rowSelection={{
              selectedRowKeys: picked.map((id) => `tc${id}`),
              onChange: (_keys, rows) => setPicked((rows as BatchImportTable[]).filter((r) => r.table_config_id != null).map((r) => r.table_config_id as number)),
              getCheckboxProps: (r) => ({ disabled: r.status !== 'matched' || r.table_config_id == null }),
            }}
          />
        </Space>
      )}
    </Modal>
  );
}
