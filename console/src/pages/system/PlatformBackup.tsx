import { errText } from '../../utils/err';
import { useEffect, useState } from 'react';
import { App, Alert, Button, Card, Checkbox, Segmented, Space, Table, Tag, Tooltip, Typography, Upload } from 'antd';
import { CloudServerOutlined, DownloadOutlined, PlusOutlined, ReloadOutlined, UploadOutlined, DeleteOutlined, RedoOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { fetchBackupHistory, createBackup, deleteBackup, uploadBackup, restoreBackup } from '../../api';
import type { PlatformBackupItem } from '../../api/types';
import { ErrorBlock } from '../../components/ErrorBlock';
import { useAuth } from '../../context/AuthContext';

// 平台备份/恢复:整库逻辑导出 + 跨环境迁移 + 灾备。后端覆盖 项目/目录/权限/资源绑定/项目记忆/
// 表单/任务/提交/部门/审批流·连线·实例·任务/任务周期。审批运行态(流/实例/任务)仅「覆盖」模式按原 id 完整还原;
// 「合并」模式只增量并入 部门 + 任务周期(见页内说明)。
export default function PlatformBackup() {
  const { message, modal } = App.useApp();
  const { user } = useAuth();
  const canManage = ['admin', 'superadmin'].includes(user?.role ?? '');

  const [items, setItems] = useState<PlatformBackupItem[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [includeLogs, setIncludeLogs] = useState(false);
  const [includeBackups, setIncludeBackups] = useState(false);

  const load = () => { setItems(null); setErr(null); fetchBackupHistory().then(setItems).catch((e) => setErr(errText(e))); };
  useEffect(load, []);

  const doCreate = async () => {
    setCreating(true);
    try {
      await createBackup({ include_logs: includeLogs, include_backups: includeBackups });
      message.success('已创建平台备份');
      load();
    } catch (e) { message.error(errText(e)); } finally { setCreating(false); }
  };

  const doDelete = (r: PlatformBackupItem) => {
    modal.confirm({
      title: `删除备份「${r.filename}」?`, icon: null, content: '仅删除该备份文件,不影响平台数据。',
      okText: '删除', okButtonProps: { danger: true }, cancelText: '取消',
      onOk: async () => { try { await deleteBackup(r.filename); message.success('已删除'); load(); } catch (e) { message.error(errText(e)); } },
    });
  };

  // 恢复(危险):overwrite=清空重建,merge=按 code 增量。恢复前后端会自动先整库备份一次。
  const doRestore = (filename: string) => {
    let mode = 'overwrite';
    modal.confirm({
      title: '恢复平台数据(危险操作)', width: 480, icon: null,
      content: (
        <Space orientation="vertical" size={8} style={{ marginTop: 8 }}>
          <Typography.Text>从 <Typography.Text code>{filename}</Typography.Text> 恢复。恢复前系统会自动整库备份一次。</Typography.Text>
          <Segmented
            defaultValue="overwrite"
            onChange={(v) => { mode = v as string; }}
            options={[{ label: '覆盖(清空重建)', value: 'overwrite' }, { label: '合并(按编码增量)', value: 'merge' }]}
          />
          <Typography.Text type="danger">覆盖模式会清空并重建 项目/目录/权限/表单/任务/提交/项目记忆/部门/审批流·实例·任务/任务周期,务必确认。</Typography.Text>
        </Space>
      ),
      okText: '确认恢复', okButtonProps: { danger: true }, cancelText: '取消',
      onOk: async () => {
        setRestoring(true);
        try { await restoreBackup({ backup_file: filename, mode, confirm: true }); message.success('已恢复(恢复前已自动备份)'); load(); }
        catch (e) { message.error(errText(e)); } finally { setRestoring(false); }
      },
    });
  };

  const onUpload = async (file: File): Promise<boolean> => {
    try {
      const res = await uploadBackup(file);
      const fn = res?.data?.filename || file.name;
      message.success(`已上传备份「${fn}」,可在列表中选择恢复`);
      load();
    } catch (e) { message.error(errText(e)); }
    return false;
  };

  const columns: ColumnsType<PlatformBackupItem> = [
    { title: '备份文件', dataIndex: 'filename', render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
    { title: '内容', dataIndex: 'contents', width: 220, render: (v) => (v ? String(v).split('+').map((p) => <Tag key={p}>{p}</Tag>) : <Typography.Text type="secondary">—</Typography.Text>) },
    { title: '大小', dataIndex: 'file_size_human', width: 100 },
    { title: '创建时间', dataIndex: 'created_at', width: 170, render: (v) => v || <Typography.Text type="secondary">—</Typography.Text> },
    {
      title: '操作', key: 'op', width: 210, fixed: 'right',
      render: (_v, r) => (
        <Space size={4}>
          <Button size="small" type="link" icon={<DownloadOutlined />} href={`/api${r.download_url.replace(/^\/api/, '')}`} target="_blank">下载</Button>
          <Tooltip title={canManage ? '' : '仅管理员'}>
            <Button size="small" type="link" icon={<RedoOutlined />} disabled={!canManage} loading={restoring} onClick={() => doRestore(r.filename)}>恢复</Button>
          </Tooltip>
          <Button size="small" type="link" danger icon={<DeleteOutlined />} disabled={!canManage} onClick={() => doDelete(r)}>删除</Button>
        </Space>
      ),
    },
  ];

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        title="平台备份 / 恢复 · 整库逻辑导出 + 跨环境迁移 + 灾备"
        description="备份含:项目/目录/文件夹权限/资源绑定/项目记忆/表单/填报任务/提交/部门/审批流·连线·实例·任务/任务周期;敏感密钥脱敏、用户口令哈希保留(可迁移);恢复前自动整库备份 + 失败回滚。⚠️ 「合并」模式仅增量并入 部门 + 任务周期;审批流定义与在途/历史实例为 id 耦合的运行态,只有「覆盖」模式才完整还原(避免把审批待办重复注入运行中的系统)。"
      />

      <Card title="创建 / 上传" size="small">
        <Space wrap>
          <Checkbox checked={includeLogs} onChange={(e) => setIncludeLogs(e.target.checked)}>含操作/审计日志</Checkbox>
          <Checkbox checked={includeBackups} onChange={(e) => setIncludeBackups(e.target.checked)}>含表级备份版本</Checkbox>
          <Tooltip title={canManage ? '' : '仅管理员'}>
            <Button type="primary" icon={<PlusOutlined />} loading={creating} disabled={!canManage} onClick={doCreate}>创建备份</Button>
          </Tooltip>
          <Upload accept=".zip" showUploadList={false} beforeUpload={(f) => onUpload(f as unknown as File)}>
            <Tooltip title={canManage ? '' : '仅管理员'}><Button icon={<UploadOutlined />} disabled={!canManage}>上传备份</Button></Tooltip>
          </Upload>
        </Space>
      </Card>

      <Card
        title={<Space><CloudServerOutlined /><span>历史备份</span></Space>}
        extra={<Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>}
      >
        {err && !items ? (
          <ErrorBlock error={err} onRetry={load} />
        ) : (
          <Table
            rowKey="filename" size="small" loading={!items} columns={columns} dataSource={items ?? []}
            pagination={{ pageSize: 10, hideOnSinglePage: true }} scroll={{ x: 'max-content' }}
            locale={{ emptyText: '暂无历史备份,点「创建备份」生成第一个' }}
          />
        )}
      </Card>
    </Space>
  );
}
