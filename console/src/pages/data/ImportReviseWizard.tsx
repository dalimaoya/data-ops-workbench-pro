import { useEffect, useState } from 'react';
import { Modal, Upload, Steps, Space, Button, Typography, Alert, Table, Tag, Statistic, Row, Col, App, Skeleton } from 'antd';
import { InboxOutlined, UploadOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { importTemplateUpload, fetchImportDiff, importWriteback } from '../../api';
import type { ImportUploadResult, ImportDiff, ImportDiffRow } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';
const STATUS: Record<string, { label: string; color: string }> = {
  success: { label: '校验通过', color: 'green' },
  partial: { label: '部分通过', color: 'orange' },
  failed: { label: '校验未过', color: 'red' },
};

interface Props {
  open: boolean;
  tableId: number;
  tableName: string;
  onClose: () => void;
  onDone: () => void;
}

export default function ImportReviseWizard({ open, tableId, tableName, onClose, onDone }: Props) {
  const { message } = App.useApp();
  const [step, setStep] = useState(0); // 0 上传 / 1 预览 / 2 完成
  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<ImportUploadResult | null>(null);
  const [diff, setDiff] = useState<ImportDiff | null>(null);
  const [writingBack, setWritingBack] = useState(false);

  useEffect(() => {
    if (open) { setStep(0); setResult(null); setDiff(null); setUploading(false); setWritingBack(false); }
  }, [open]);

  const handleFile = async (file: File) => {
    setUploading(true);
    try {
      const r = await importTemplateUpload(tableId, file);
      setResult(r);
      const d = await fetchImportDiff(r.task_id).catch(() => null);
      setDiff(d);
      setStep(1);
    } catch (e) {
      message.error(errText(e));
    } finally {
      setUploading(false);
    }
  };

  const changeCount = (result?.diff_count ?? 0) + (result?.new_count ?? 0);

  const doWriteback = async () => {
    if (!result) return;
    setWritingBack(true);
    try {
      const r = await importWriteback(result.task_id);
      message.success(`已回写:更新 ${r.updated ?? 0} 行 / 新增 ${r.inserted ?? 0} 行(写前已自动整表备份）`);
      onClose();
      onDone();
    } catch (e) {
      message.error(errText(e));
    } finally {
      setWritingBack(false);
    }
  };

  const diffColumns: ColumnsType<ImportDiffRow> = [
    { title: '主键', dataIndex: 'pk_key', width: 120, render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
    { title: '字段', dataIndex: 'field_alias', width: 140, render: (v, r) => <Space size={4}><span>{v}</span><Typography.Text type="secondary" style={{ fontSize: 11 }}>{r.field_name}</Typography.Text></Space> },
    { title: '原值', dataIndex: 'old_value', render: (v) => v == null || v === '' ? <Typography.Text type="secondary">(空)</Typography.Text> : <span>{v}</span> },
    { title: '新值', dataIndex: 'new_value', render: (v) => <Typography.Text style={{ color: '#fa8c16' }}>{v == null || v === '' ? '(空)' : v}</Typography.Text> },
  ];

  const footer = step === 0
    ? [<Button key="c" onClick={onClose}>取消</Button>]
    : [
        <Button key="re" onClick={() => { setStep(0); setResult(null); setDiff(null); }}>重新上传</Button>,
        <Button key="ok" type="primary" loading={writingBack} disabled={changeCount === 0} onClick={doWriteback}>
          确认回写{changeCount ? `(${changeCount} 行)` : ''}
        </Button>,
      ];

  return (
    <Modal title={`导入修订 · ${tableName}`} open={open} onCancel={onClose} footer={footer} width={720} destroyOnHidden>
      <Steps current={step} size="small" style={{ margin: '8px 0 18px' }}
        items={[{ title: '上传模板' }, { title: '校验差异' }, { title: '回写' }]} />

      {step === 0 && (
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Alert type="info" showIcon title="先在「更多 → 导出模板」下载本表模板,改完后上传"
            description="上传后只解析校验、生成差异,不直接写库;确认无误再回写(写前自动整表备份)。" />
          <Upload.Dragger accept=".xlsx,.xls" maxCount={1} showUploadList={false}
            disabled={uploading}
            beforeUpload={(file) => { handleFile(file as unknown as File); return false; }}>
            <p className="ant-upload-drag-icon"><InboxOutlined /></p>
            <p className="ant-upload-text">{uploading ? '解析校验中…' : '点击或拖拽 Excel 模板到此上传'}</p>
            <p className="ant-upload-hint">仅支持平台导出的 .xlsx 模板</p>
          </Upload.Dragger>
        </Space>
      )}

      {step === 1 && (
        <Space orientation="vertical" size={14} style={{ width: '100%' }}>
          <Row gutter={12}>
            <Col span={5}><Statistic title="总行数" value={result?.total ?? 0} /></Col>
            <Col span={5}><Statistic title="通过" value={result?.passed ?? 0} styles={{ content: { color: '#0ca678' } }} /></Col>
            <Col span={5}><Statistic title="失败" value={result?.failed ?? 0} styles={{ content: { color: (result?.failed ?? 0) ? '#e8590c' : undefined } }} /></Col>
            <Col span={4}><Statistic title="修改" value={result?.diff_count ?? 0} /></Col>
            <Col span={5}><Statistic title="新增" value={result?.new_count ?? 0} /></Col>
          </Row>
          <Space>
            校验结果:<Tag color={STATUS[result?.validation_status ?? '']?.color}>{STATUS[result?.validation_status ?? '']?.label ?? result?.validation_status}</Tag>
          </Space>
          {(result?.errors?.length ?? 0) > 0 && (
            <Alert type="warning" showIcon title={`有 ${result!.errors.length} 处校验问题`}
              description={<div style={{ maxHeight: 90, overflow: 'auto', fontSize: 12 }}>{result!.errors.slice(0, 8).map((e: any, i) => <div key={i}>{typeof e === 'string' ? e : JSON.stringify(e)}</div>)}</div>} />
          )}
          {changeCount === 0
            ? <Alert type="success" showIcon title="无差异" description="上传内容与当前业务表一致,无需回写。" />
            : (
              <div>
                <Typography.Text strong>差异明细(修改 {result?.diff_count ?? 0} · 新增 {result?.new_count ?? 0})</Typography.Text>
                {!diff ? <Skeleton active /> : (
                  <Table rowKey={(r) => `${r.pk_key}-${r.field_name}`} size="small" style={{ marginTop: 8 }}
                    dataSource={diff.diff_rows ?? []} columns={diffColumns}
                    pagination={{ pageSize: 6 }} scroll={{ x: 'max-content' }}
                    locale={{ emptyText: (result?.new_count ?? 0) > 0 ? `仅新增 ${result?.new_count} 行(无字段修改)` : '无修改行' }} />
                )}
              </div>
            )}
        </Space>
      )}
    </Modal>
  );
}
