import { errText } from '../../utils/err';
import { useEffect, useMemo, useState } from 'react';
import {
  Card, Tree, Table, Tag, Space, Button, Input, Switch, Typography, Modal, Form,
  TreeSelect, App, Popconfirm, Empty, Tooltip,
} from 'antd';
import {
  PlusOutlined, EditOutlined, DeleteOutlined, ReloadOutlined, SearchOutlined,
  SwapOutlined, FolderOutlined, AppstoreOutlined, InboxOutlined, DownloadOutlined, UploadOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import type { DataNode } from 'antd/es/tree';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useProject } from '../../context/ProjectContext';
import {
  fetchTables, fetchFolders, fetchDatasources,
  createBatchExportTask, fetchExportTaskStatus, downloadExportTask, exportMasked, checkTableStructure,
  moveTableToFolder, createFolder, updateFolder, deleteFolder,
} from '../../api';
import type { ManagedTable, FolderNode, Datasource } from '../../api/types';
import OnboardWizard from './OnboardWizard';
import BatchImportWizard from './BatchImportWizard';

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
}
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const ymd = () => { const d = new Date(); return `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`; };

const ORIGIN: Record<string, { label: string; color: string }> = {
  onboarded: { label: '既有表', color: 'default' },
  collection: { label: '采集表', color: 'cyan' },
  created: { label: '新建表', color: 'geekblue' },
};
const HEALTH: Record<string, { label: string; color: string }> = {
  normal: { label: '正常', color: 'green' },
  changed: { label: '已变更', color: 'orange' },
  error: { label: '异常', color: 'red' },
};

export default function TableManagement() {
  const { currentProjectId, current } = useProject();
  const { message, modal } = App.useApp();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const [folders, setFolders] = useState<FolderNode[]>([]);
  const [tables, setTables] = useState<ManagedTable[]>([]);
  const [datasources, setDatasources] = useState<Datasource[]>([]);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [presetDs, setPresetDs] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<string>('all'); // 'all' | 'none' | folderId
  const [includeSub, setIncludeSub] = useState(true);
  const [kw, setKw] = useState('');
  const [picked, setPicked] = useState<number[]>([]);
  const [checkedFolders, setCheckedFolders] = useState<number[]>([]); // 勾选的目录(批量操作用)
  const [batchExporting, setBatchExporting] = useState(false);
  const [maskExporting, setMaskExporting] = useState<number | null>(null);
  const [structChecking, setStructChecking] = useState<number | null>(null);
  const [batchImportOpen, setBatchImportOpen] = useState(false);
  const [moveOpen, setMoveOpen] = useState(false);
  const [moveTarget, setMoveTarget] = useState<number | null>(null);
  const [moveIds, setMoveIds] = useState<number[]>([]);
  const [folderModal, setFolderModal] = useState<{ mode: 'create' | 'rename'; id?: number } | null>(null);
  const [form] = Form.useForm();

  const load = () => {
    if (!currentProjectId) return;
    setLoading(true);
    Promise.all([fetchFolders(currentProjectId), fetchTables(currentProjectId), fetchDatasources(currentProjectId)]).then(([f, t, d]) => {
      // 真实后端 folder_type 是 data/business/fill;库表纳管展示项目的全部目录(根「默认目录」也在内)。
      setFolders(f);
      setTables(t);
      setDatasources(d);
      setLoading(false);
    });
  };
  useEffect(load, [currentProjectId]);

  // 从「数据源·初始化」跳转过来:?onboard_ds=<id> → 预选数据源直接开纳管向导,然后清掉参数。
  useEffect(() => {
    const ds = searchParams.get('onboard_ds');
    if (ds && datasources.some((d) => d.id === Number(ds))) {
      setPresetDs(Number(ds));
      setWizardOpen(true);
      const next = new URLSearchParams(searchParams); // 不要直接改 hook 返回的对象
      next.delete('onboard_ds');
      setSearchParams(next, { replace: true });
    }
  }, [searchParams, datasources, setSearchParams]);

  // 子树后代 id
  const descendants = useMemo(() => {
    const childMap = new Map<number, number[]>();
    folders.forEach((f) => { if (f.parent_id != null) childMap.set(f.parent_id, [...(childMap.get(f.parent_id) ?? []), f.id]); });
    const walk = (id: number): number[] => {
      const kids = childMap.get(id) ?? [];
      return kids.reduce<number[]>((acc, k) => [...acc, k, ...walk(k)], []);
    };
    return walk;
  }, [folders]);

  const countIn = (folderId: number) => {
    const ids = new Set([folderId, ...descendants(folderId)]);
    return tables.filter((t) => t.folder_id != null && ids.has(t.folder_id)).length;
  };

  // 批量操作目标表:右侧勾选的表 ∪ 左侧勾选目录(含子目录)下的表
  const batchTableIds = useMemo(() => {
    const ids = new Set<number>(picked);
    if (checkedFolders.length) {
      const folderSet = new Set<number>();
      checkedFolders.forEach((fid) => { folderSet.add(fid); descendants(fid).forEach((d) => folderSet.add(d)); });
      tables.forEach((t) => { if (t.folder_id != null && folderSet.has(t.folder_id)) ids.add(t.id); });
    }
    return [...ids];
  }, [picked, checkedFolders, tables, descendants]);

  // 批量导入要落到单一数据源:取选中表的数据源,唯一才可用
  const batchDatasourceId = useMemo(() => {
    const ids = new Set(batchTableIds.map((id) => tables.find((t) => t.id === id)?.datasource_id).filter((v): v is number => v != null));
    return ids.size === 1 ? [...ids][0] : null;
  }, [batchTableIds, tables]);
  const batchDatasourceName = datasources.find((d) => d.id === batchDatasourceId)?.datasource_name ?? '';

  const doBatchExport = async () => {
    const ids = batchTableIds;
    if (!ids.length) { message.warning('请先在右侧选表或左侧勾选目录'); return; }
    if (ids.length > 20) { message.warning(`一次最多导出 20 张表(当前选中 ${ids.length})`); return; }
    setBatchExporting(true);
    const hide = message.loading(`正在后台导出 ${ids.length} 张表…`, 0);
    try {
      const taskId = await createBatchExportTask(ids);
      let done = false;
      for (let i = 0; i < 40; i++) {
        await sleep(1500);
        const st = await fetchExportTaskStatus(taskId);
        if (st?.status === 'completed') { done = true; break; }
        if (st?.status === 'failed') throw new Error(st.error_message || '导出失败');
      }
      if (!done) throw new Error('导出耗时较长,请稍后在导出任务里下载');
      const { blob } = await downloadExportTask(taskId);
      // 易用 zip 名:单选目录→目录名;否则首张表中文名 + 张数
      const checkedSet = new Set(checkedFolders);
      const checkedRoots = checkedFolders.filter((id) => { const f = folders.find((x) => x.id === id); return !f?.parent_id || !checkedSet.has(f.parent_id); });
      const firstAlias = tables.find((t) => t.id === ids[0])?.table_alias || tables.find((t) => t.id === ids[0])?.table_name || '库表';
      let zipName: string;
      if (checkedRoots.length === 1 && picked.length === 0) {
        zipName = `${folders.find((f) => f.id === checkedRoots[0])?.folder_name || '目录'}_数据模板_${ymd()}.zip`;
      } else if (ids.length === 1) {
        zipName = `${firstAlias}_数据模板_${ymd()}.zip`;
      } else {
        zipName = `批量导出_${firstAlias}等${ids.length}张表_${ymd()}.zip`;
      }
      downloadBlob(blob, zipName);
      hide();
      message.success(`已导出 ${ids.length} 张表(zip)`);
    } catch (e) {
      hide();
      message.error(errText(e));
    } finally {
      setBatchExporting(false);
    }
  };

  // 单表结构检测:对比远端结构与基线;变更时可一键「更新基线」(确认接受变更)。
  const doStructCheck = async (r: ManagedTable) => {
    setStructChecking(r.id);
    try {
      const res = await checkTableStructure(r.id);
      if (res.status === 'changed') {
        modal.confirm({
          title: `「${r.table_alias || r.table_name}」结构已变更`,
          icon: null,
          content: `${res.message}。是否将当前结构设为新基线(确认接受本次变更)?`,
          okText: '更新基线', cancelText: '暂不',
          onOk: async () => { await checkTableStructure(r.id, true); message.success('已更新结构基线'); load(); },
          onCancel: () => load(),
        });
      } else {
        message[res.status === 'error' ? 'error' : 'success'](res.message);
        load();
      }
    } catch (e) {
      message.error(errText(e));
    } finally {
      setStructChecking(null);
    }
  };

  // 单表脱敏导出:明文 xlsx(外送/报送用,不可回导);脱敏规则在「结构→字段配置」配。
  const doMaskedExport = async (r: ManagedTable) => {
    setMaskExporting(r.id);
    try {
      const { blob, filename } = await exportMasked(r.id);
      downloadBlob(blob, filename);
      message.success(`已脱敏导出「${r.table_alias || r.table_name}」`);
    } catch (e) {
      message.error(errText(e));
    } finally {
      setMaskExporting(null);
    }
  };

  const treeData: DataNode[] = useMemo(() => {
    const childMap = new Map<number | null, FolderNode[]>();
    folders.forEach((f) => childMap.set(f.parent_id, [...(childMap.get(f.parent_id) ?? []), f]));
    const build = (parent: number | null): DataNode[] =>
      (childMap.get(parent) ?? []).map((f) => ({
        key: String(f.id),
        title: (
          <Space size={6}>
            <span>{f.folder_name}</span>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>{countIn(f.id)}</Typography.Text>
            {f.folder_type === 'topic' && <Tag color="blue" style={{ marginInlineEnd: 0, transform: 'scale(0.85)' }}>专题</Tag>}
          </Space>
        ),
        icon: <FolderOutlined />,
        children: build(f.id),
      }));
    return [
      { key: 'all', checkable: false, title: <Space size={6}><span>全部库表</span><Typography.Text type="secondary" style={{ fontSize: 12 }}>{tables.length}</Typography.Text></Space>, icon: <AppstoreOutlined /> },
      ...build(null),
      { key: 'none', checkable: false, title: <Space size={6}><span>未归类</span><Typography.Text type="secondary" style={{ fontSize: 12 }}>{tables.filter((t) => t.folder_id == null).length}</Typography.Text></Space>, icon: <InboxOutlined /> },
    ];
  }, [folders, tables]);

  const folderTreeSelect = useMemo(() => {
    const childMap = new Map<number | null, FolderNode[]>();
    folders.forEach((f) => childMap.set(f.parent_id, [...(childMap.get(f.parent_id) ?? []), f]));
    const build = (parent: number | null): any[] =>
      (childMap.get(parent) ?? []).map((f) => ({ value: f.id, title: f.folder_name, children: build(f.id) }));
    return [{ value: -1, title: '未归类（移出目录）' }, ...build(null)];
  }, [folders]);

  const visible = useMemo(() => {
    let r = tables;
    if (selected === 'none') r = r.filter((t) => t.folder_id == null);
    else if (selected !== 'all') {
      const fid = Number(selected);
      const ids = new Set(includeSub ? [fid, ...descendants(fid)] : [fid]);
      r = r.filter((t) => t.folder_id != null && ids.has(t.folder_id));
    }
    if (kw) r = r.filter((t) => t.table_name.includes(kw) || t.table_alias.includes(kw));
    return r;
  }, [tables, selected, includeSub, kw, descendants]);

  const selectedFolderName = selected === 'all' ? '全部库表' : selected === 'none' ? '未归类'
    : folders.find((f) => String(f.id) === selected)?.folder_name ?? '';

  const doMove = async () => {
    const target = moveTarget === -1 ? null : moveTarget;
    try {
      await Promise.all(moveIds.map((id) => moveTableToFolder(id, target)));
      setMoveOpen(false); setPicked([]);
      message.success(`已移动 ${moveIds.length} 张表`);
      load();
    } catch (e) { message.error(errText(e)); }
  };

  const saveFolder = () => {
    form.validateFields().then(async (vals) => {
      try {
        if (folderModal?.mode === 'create') {
          await createFolder(currentProjectId!, { folder_name: vals.folder_name, parent_id: vals.parent_id ?? null, folder_type: 'data' });
          message.success('已新建目录');
        } else if (folderModal?.id != null) {
          await updateFolder(currentProjectId!, folderModal.id, vals.folder_name);
          message.success('已重命名');
        }
        setFolderModal(null);
        load();
      } catch (e) { message.error(errText(e)); }
    });
  };

  const delFolder = async () => {
    try {
      await deleteFolder(currentProjectId!, Number(selected));
      setSelected('all');
      setCheckedFolders([]); // 清掉对已删目录的勾选,避免 Tree 残留 key 警告
      message.success('已删除目录,目录下的表已移到未归类');
      load();
    } catch (e) { message.error(errText(e)); }
  };

  const columns: ColumnsType<ManagedTable> = [
    { title: '中文名', dataIndex: 'table_alias', render: (v, r) => (<Space orientation="vertical" size={0}><span style={{ fontWeight: 500 }}>{v}</span><Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.table_name}</Typography.Text></Space>) },
    { title: '数据源 / 库', render: (_, r) => <Tag color="blue">{r.datasource_name}</Tag> },
    { title: '来源', dataIndex: 'origin', width: 86, render: (v) => <Tag color={ORIGIN[v]?.color}>{ORIGIN[v]?.label}</Tag> },
    { title: '字段数', dataIndex: 'field_count', width: 74 },
    { title: '主键', dataIndex: 'primary_key_fields', render: (v) => <Typography.Text code style={{ fontSize: 12 }}>{v}</Typography.Text> },
    {
      title: '结构', dataIndex: 'structure_check_status', width: 130,
      render: (v, r) => (
        <Space size={4}>
          <Tag color={HEALTH[v]?.color}>{HEALTH[v]?.label ?? '未检测'}</Tag>
          <Tooltip title="对比远端表结构与基线,检测字段是否变更(影响回写/填报映射)">
            <Button size="small" type="link" loading={structChecking === r.id} onClick={() => doStructCheck(r)} style={{ padding: 0 }}>检测</Button>
          </Tooltip>
        </Space>
      ),
    },
    {
      title: '操作', key: 'op', width: 230,
      render: (_, r) => (
        <Space size={4}>
          <Button size="small" type="link" onClick={() => navigate(`/data/tables/${r.id}`)}>结构</Button>
          <Button size="small" type="link" onClick={() => navigate(`/data/tables/${r.id}/data`)}>数据</Button>
          <Button size="small" type="link" onClick={() => { setMoveIds([r.id]); setMoveTarget(r.folder_id ?? -1); setMoveOpen(true); }}>移动</Button>
          <Tooltip title="按字段脱敏规则导出明文 Excel(外送/报送用,不可回导)。脱敏规则在「结构 → 字段配置」里配。">
            <Button size="small" type="link" loading={maskExporting === r.id} onClick={() => doMaskedExport(r)}>脱敏导出</Button>
          </Tooltip>
        </Space>
      ),
    },
  ];

  const isRealFolder = selected !== 'all' && selected !== 'none';

  return (
    <Card styles={{ body: { padding: 0 } }}>
      <div style={{ display: 'flex', minHeight: 560 }}>
        {/* 左:目录树 */}
        <div style={{ width: 272, borderRight: '1px solid #f0f0f0', padding: 12, flexShrink: 0 }}>
          <Space style={{ marginBottom: 8, width: '100%', justifyContent: 'space-between' }}>
            <Typography.Text strong>目录</Typography.Text>
            <Space size={2}>
              <Button size="small" type="text" icon={<PlusOutlined />} title="新建目录" onClick={() => { form.resetFields(); setFolderModal({ mode: 'create' }); }} />
              <Button size="small" type="text" icon={<EditOutlined />} title="重命名" disabled={!isRealFolder}
                onClick={() => { const f = folders.find((x) => String(x.id) === selected); form.setFieldsValue({ folder_name: f?.folder_name }); setFolderModal({ mode: 'rename', id: f?.id }); }} />
              <Popconfirm title="删除该目录?" description="目录下的表将移到未归类" onConfirm={delFolder} disabled={!isRealFolder} okText="删除" cancelText="取消">
                <Button size="small" type="text" danger icon={<DeleteOutlined />} title="删除" disabled={!isRealFolder} />
              </Popconfirm>
            </Space>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 8 }}>项目「{current?.project_name}」· 跨库归类</Typography.Text>
          <Tree
            key={`tree-${folders.length}`}
            showIcon
            blockNode
            checkable
            defaultExpandAll
            selectedKeys={[selected]}
            checkedKeys={checkedFolders.map(String)}
            treeData={treeData}
            onSelect={(keys) => keys[0] && setSelected(String(keys[0]))}
            onCheck={(checked) => {
              const keys = (Array.isArray(checked) ? checked : checked.checked) as React.Key[];
              setCheckedFolders(keys.map((k) => Number(k)).filter((n) => !Number.isNaN(n)));
            }}
          />

          {/* 批量操作 bar:右侧选表 或 左侧勾选目录时出现 */}
          {(checkedFolders.length > 0 || picked.length > 0) && (
            <div style={{ marginTop: 10, paddingTop: 10, borderTop: '1px solid #f0f0f0' }}>
              <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 6 }}>
                已选 {batchTableIds.length} 张表{checkedFolders.length ? `（${checkedFolders.length} 个目录）` : ''}
              </Typography.Text>
              <Space size={6} wrap>
                <Button size="small" icon={<DownloadOutlined />} loading={batchExporting} disabled={!batchTableIds.length} onClick={doBatchExport}>批量导出</Button>
                <Tooltip title={batchDatasourceId ? '上传批量包/模板,匹配后逐表回写' : '请选择同一数据源下的表'}>
                  <Button size="small" icon={<UploadOutlined />} disabled={!batchDatasourceId} onClick={() => setBatchImportOpen(true)}>批量导入</Button>
                </Tooltip>
              </Space>
            </div>
          )}
        </div>

        {/* 右:库表列表 */}
        <div style={{ flex: 1, padding: 16, minWidth: 0 }}>
          <Space style={{ marginBottom: 12, width: '100%', justifyContent: 'space-between' }} wrap>
            <Space wrap>
              <Typography.Text strong style={{ fontSize: 15 }}>{selectedFolderName}</Typography.Text>
              {isRealFolder && <Space size={4}><Typography.Text type="secondary" style={{ fontSize: 12 }}>含子目录</Typography.Text><Switch size="small" checked={includeSub} onChange={setIncludeSub} /></Space>}
            </Space>
            <Space wrap>
              <Input allowClear prefix={<SearchOutlined />} placeholder="表名 / 中文名" style={{ width: 180 }} value={kw} onChange={(e) => setKw(e.target.value)} />
              {picked.length > 0 && <Button icon={<SwapOutlined />} onClick={() => { setMoveIds(picked); setMoveTarget(null); setMoveOpen(true); }}>移动到目录 ({picked.length})</Button>}
              <Button icon={<ReloadOutlined />} onClick={load} />
              <Button type="primary" icon={<PlusOutlined />} onClick={() => setWizardOpen(true)}>纳管表</Button>
            </Space>
          </Space>
          <Table
            rowKey="id"
            loading={loading}
            dataSource={visible}
            columns={columns}
            size="middle"
            rowSelection={{ selectedRowKeys: picked, onChange: (k) => setPicked(k as number[]) }}
            pagination={{ pageSize: 10 }}
            scroll={{ x: 'max-content' }}
            locale={{ emptyText: <Empty description="该目录暂无库表" /> }}
          />
        </div>
      </div>

      {/* 移动到目录 */}
      <Modal title="移动到目录" open={moveOpen} onCancel={() => setMoveOpen(false)} onOk={doMove} okText="移动" cancelText="取消" okButtonProps={{ disabled: moveTarget == null }}>
        <Typography.Paragraph type="secondary">将 {moveIds.length} 张表移动到:</Typography.Paragraph>
        <TreeSelect style={{ width: '100%' }} treeData={folderTreeSelect} treeDefaultExpandAll value={moveTarget ?? undefined} onChange={setMoveTarget} placeholder="选择目标目录" />
      </Modal>

      {/* 新建/重命名目录 */}
      <Modal title={folderModal?.mode === 'create' ? '新建目录' : '重命名目录'} open={!!folderModal} onCancel={() => setFolderModal(null)} onOk={saveFolder} okText="保存" cancelText="取消">
        <Form form={form} layout="vertical" style={{ marginTop: 12 }}>
          <Form.Item label="目录名称" name="folder_name" rules={[{ required: true, message: '请输入目录名称' }]}>
            <Input placeholder="如:IOC 综合态势 / 交通" />
          </Form.Item>
          {folderModal?.mode === 'create' && (
            <Form.Item label="上级目录" name="parent_id" extra="不选 = 顶级专题;选中 = 其下的子模块">
              <TreeSelect allowClear style={{ width: '100%' }} treeData={folderTreeSelect.filter((n: any) => n.value !== -1)} treeDefaultExpandAll placeholder="不选则为顶级专题" />
            </Form.Item>
          )}
        </Form>
      </Modal>

      <OnboardWizard
        open={wizardOpen}
        datasources={datasources}
        folders={folders}
        defaultFolderId={isRealFolder ? Number(selected) : null}
        presetDsId={presetDs}
        onClose={() => { setWizardOpen(false); setPresetDs(null); }}
        onOnboard={load}
      />

      <BatchImportWizard
        open={batchImportOpen}
        datasourceId={batchDatasourceId}
        datasourceName={batchDatasourceName}
        scopeTableIds={batchTableIds}
        onClose={() => setBatchImportOpen(false)}
        onDone={load}
      />
    </Card>
  );
}
