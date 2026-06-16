import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  Modal, Input, Button, Table, Tag, Space, Alert, Statistic, Row, Col, message, Spin, Typography,
  Radio, Checkbox,
} from 'antd';
import type { RadioChangeEvent } from 'antd';
import {
  RobotOutlined, EyeOutlined, CheckCircleOutlined, EditOutlined, CloseOutlined,
  ThunderboltOutlined, GlobalOutlined, TableOutlined,
} from '@ant-design/icons';
import { batchFillPreview, batchFillApply } from '../../api/aiBatchFill';
import type { BatchFillPreviewData } from '../../api/aiBatchFill';
import { batchFillMultiPreview, multiConfirm } from '../../api/aiBatchFillMulti';
import type { MultiPreviewData, MultiConfirmResultItem } from '../../api/aiBatchFillMulti';
import MultiTableDiffNavigator from '../../components/MultiTableDiffNavigator';
import type { TableDiffData } from '../../components/MultiTableDiffNavigator';
import BatchActionBar from '../../components/BatchActionBar';
import { api } from '../../api/request';

const { TextArea } = Input;
const { Text } = Typography;

interface ManagedTable {
  id: number;
  table_name: string;
  table_alias: string;
}

interface AIBatchFillPanelProps {
  open: boolean;
  onClose: () => void;
  tableConfigId: number;
  tableAlias?: string;
}

type ScopeType = 'single' | 'multi' | 'global';

export default function AIBatchFillPanel({ open, onClose, tableConfigId, tableAlias }: AIBatchFillPanelProps) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [ruleText, setRuleText] = useState('');
  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [previewData, setPreviewData] = useState<BatchFillPreviewData | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Multi-table state
  const [scope, setScope] = useState<ScopeType>('single');
  const [managedTables, setManagedTables] = useState<ManagedTable[]>([]);
  const [selectedTableIds, setSelectedTableIds] = useState<number[]>([]);
  const [loadingTables, setLoadingTables] = useState(false);
  const [multiPreview, setMultiPreview] = useState<MultiPreviewData | null>(null);
  const [multiConfirming, setMultiConfirming] = useState(false);
  const [multiConfirmResults, setMultiConfirmResults] = useState<MultiConfirmResultItem[] | null>(null);

  // Fetch managed tables when scope changes to 'multi'
  useEffect(() => {
    if (scope === 'multi' && managedTables.length === 0) {
      setLoadingTables(true);
      api.get('/data-maintenance/tables', { params: { page: 1, page_size: 100 } })
        .then((res: { data: { items: ManagedTable[] } }) => {
          const items = res.data.items || [];
          setManagedTables(items);
          // Pre-select current table
          if (!selectedTableIds.includes(tableConfigId)) {
            setSelectedTableIds([tableConfigId]);
          }
        })
        .catch(() => message.error(t('aiBatchFill.fetchTablesFailed')))
        .finally(() => setLoadingTables(false));
    }
  }, [scope]);

  const handlePreview = async () => {
    if (!ruleText.trim()) {
      message.warning(t('aiBatchFill.enterRule'));
      return;
    }

    if (scope === 'single') {
      // Single table preview (existing logic)
      setLoading(true);
      setError(null);
      setPreviewData(null);
      try {
        const res = await batchFillPreview(tableConfigId, ruleText.trim());
        setPreviewData(res.data.data);
      } catch (e: unknown) {
        const err = e as { response?: { data?: { detail?: string } } };
        setError(err?.response?.data?.detail || t('aiBatchFill.parseFailedCheckInput'));
      } finally {
        setLoading(false);
      }
    } else {
      // Multi-table preview
      const ids = scope === 'global' ? [] : selectedTableIds;
      if (scope === 'multi' && ids.length === 0) {
        message.warning(t('aiBatchFill.selectAtLeastOneTable'));
        return;
      }

      setLoading(true);
      setError(null);
      setMultiPreview(null);
      setMultiConfirmResults(null);
      try {
        const res = await batchFillMultiPreview(
          scope === 'global' ? [] : ids,
          ruleText.trim(),
          scope,
        );
        setMultiPreview(res.data.data);
      } catch (e: unknown) {
        const err = e as { response?: { data?: { detail?: string } } };
        setError(err?.response?.data?.detail || t('aiBatchFill.multiParseFailed'));
      } finally {
        setLoading(false);
      }
    }
  };

  const handleApply = async () => {
    if (!previewData || !previewData.changes.length) return;
    setApplying(true);
    try {
      const res = await batchFillApply(tableConfigId, previewData.changes);
      message.success(t('aiBatchFill.taskCreatedRedirecting'));
      onClose();
      navigate(`/data-maintenance/diff/${res.data.task_id}`);
    } catch (e: unknown) {
      const err = e as { response?: { data?: { detail?: string } } };
      message.error(err?.response?.data?.detail || t('aiBatchFill.applyFailed'));
    } finally {
      setApplying(false);
    }
  };

  const handleMultiConfirm = async (confirmedTableIds: number[]) => {
    if (!multiPreview) return;
    setMultiConfirming(true);
    try {
      const res = await multiConfirm(
        multiPreview.session_id,
        confirmedTableIds.map(id => ({ table_id: id, confirmed: true })),
      );
      setMultiConfirmResults(res.data.data.results);
      message.success(t('aiBatchFill.multiWritebackDone'));
    } catch (e: unknown) {
      const err = e as { response?: { data?: { detail?: string } } };
      message.error(err?.response?.data?.detail || t('aiBatchFill.multiWritebackFailed'));
    } finally {
      setMultiConfirming(false);
    }
  };

  const handleReset = () => {
    setPreviewData(null);
    setMultiPreview(null);
    setMultiConfirmResults(null);
    setError(null);
  };

  const handleClose = () => {
    setRuleText('');
    setPreviewData(null);
    setMultiPreview(null);
    setMultiConfirmResults(null);
    setError(null);
    setScope('single');
    setSelectedTableIds([]);
    onClose();
  };

  const handleScopeChange = (e: RadioChangeEvent) => {
    setScope(e.target.value);
    setPreviewData(null);
    setMultiPreview(null);
    setMultiConfirmResults(null);
    setError(null);
  };

  const exampleRules = [
    t('aiBatchFill.exampleRule1'),
    t('aiBatchFill.exampleRule2'),
    t('aiBatchFill.exampleRule3'),
    t('aiBatchFill.exampleRule4'),
    t('aiBatchFill.exampleRule5'),
  ];

  const columns = [
    {
      title: t('aiBatchFill.colRowNumber'),
      dataIndex: 'row_index',
      key: 'row_index',
      width: 70,
      render: (v: number) => v + 1,
    },
    {
      title: t('aiBatchFill.colPrimaryKey'),
      dataIndex: 'pk_value',
      key: 'pk_value',
      width: 120,
      ellipsis: true,
    },
    {
      title: t('aiBatchFill.colField'),
      dataIndex: 'field_alias',
      key: 'field_alias',
      width: 120,
    },
    {
      title: t('aiBatchFill.colOldValue'),
      dataIndex: 'old_value',
      key: 'old_value',
      width: 160,
      render: (v: string | null) => (
        <span style={{ color: '#cf1322', background: '#fff1f0', padding: '1px 6px', borderRadius: 2 }}>
          {v ?? <i style={{ color: '#ccc' }}>NULL</i>}
        </span>
      ),
    },
    {
      title: t('aiBatchFill.colNewValue'),
      dataIndex: 'new_value',
      key: 'new_value',
      width: 160,
      render: (v: string) => (
        <span style={{ color: '#389e0d', background: '#f6ffed', padding: '1px 6px', borderRadius: 2 }}>
          {v}
        </span>
      ),
    },
  ];

  // Determine modal width based on mode
  const modalWidth = (multiPreview && !multiConfirmResults) ? 1100 : 800;

  return (
    <Modal
      title={
        <Space>
          <RobotOutlined style={{ color: '#1677ff' }} />
          <span>{t('aiBatchFill.title')}</span>
          {scope === 'single' && tableAlias && <Tag>{tableAlias}</Tag>}
          {scope === 'multi' && <Tag color="blue">{t('aiBatchFill.multiMode')}</Tag>}
          {scope === 'global' && <Tag color="purple">{t('aiBatchFill.globalMode')}</Tag>}
        </Space>
      }
      open={open}
      onCancel={handleClose}
      width={modalWidth}
      footer={null}
      destroyOnClose
    >
      {/* ── Multi-table diff view ── */}
      {multiPreview && !previewData && (
        <MultiTableDiffNavigator
          sourceLabel={t('aiBatchFill.sourceLabel')}
          summary={multiPreview.summary}
          tables={multiPreview.tables as TableDiffData[]}
          onConfirm={handleMultiConfirm}
          onCancel={handleClose}
          confirming={multiConfirming}
          confirmResults={multiConfirmResults ?? undefined}
        />
      )}

      {/* ── Single-table mode or input form ── */}
      {!multiPreview && (
        <>
          {/* Scope Selection */}
          <div style={{ marginBottom: 16, padding: '12px 16px', background: '#fafafa', borderRadius: 8 }}>
            <Text strong style={{ display: 'block', marginBottom: 8 }}>{t('aiBatchFill.scopeLabel')}</Text>
            <Radio.Group value={scope} onChange={handleScopeChange}>
              <Radio value="single">
                <TableOutlined /> {tableAlias ? t('aiBatchFill.scopeSingleWithAlias', { alias: tableAlias }) : t('aiBatchFill.scopeSingle')}
              </Radio>
              <Radio value="multi">
                <TableOutlined /> {t('aiBatchFill.scopeMulti')}
              </Radio>
              <Radio value="global">
                <GlobalOutlined /> {t('aiBatchFill.scopeGlobal')}
              </Radio>
            </Radio.Group>

            {/* Multi-table selection */}
            {scope === 'multi' && (
              <div style={{ marginTop: 12, maxHeight: 200, overflowY: 'auto', padding: '8px 0' }}>
                {loadingTables ? (
                  <Spin size="small" />
                ) : (
                  <>
                    <BatchActionBar
                      visible={managedTables.length > 0}
                      selectedCount={selectedTableIds.length}
                      label={t('aiBatchFill.selectedCount', { n: selectedTableIds.length })}
                      clearText={t('aiBatchFill.deselect')}
                      onClear={() => setSelectedTableIds([])}
                      actions={(
                        <>
                          <Button
                            size="small"
                            onClick={() => setSelectedTableIds(managedTables.map(tbl => tbl.id))}
                          >
                            {t('aiBatchFill.selectAll')}
                          </Button>
                          <Button
                            size="small"
                            onClick={() => {
                                const inverted = managedTables
                                .filter(tbl => !selectedTableIds.includes(tbl.id))
                                .map(tbl => tbl.id);
                              setSelectedTableIds(inverted);
                            }}
                          >
                            {t('aiBatchFill.invertSelection')}
                          </Button>
                        </>
                      )}
                    />
                    <Checkbox.Group
                      value={selectedTableIds}
                      onChange={(vals) => setSelectedTableIds(vals as number[])}
                      style={{ display: 'flex', flexDirection: 'column', gap: 4 }}
                    >
                      {managedTables.map(tbl => (
                        <Checkbox key={tbl.id} value={tbl.id}>
                          {tbl.table_alias || tbl.table_name}
                          <Text type="secondary" style={{ fontSize: 12, marginLeft: 4 }}>
                            ({tbl.table_name})
                          </Text>
                        </Checkbox>
                      ))}
                    </Checkbox.Group>
                  </>
                )}
              </div>
            )}

            {scope === 'global' && (
              <Alert
                type="warning"
                message={t('aiBatchFill.globalModeWarning')}
                style={{ marginTop: 8 }}
                showIcon
              />
            )}
          </div>

          {/* Rule Input */}
          <div style={{ marginBottom: 16 }}>
            <Text strong style={{ display: 'block', marginBottom: 8 }}>{t('aiBatchFill.describeRuleLabel')}</Text>
            <TextArea
              placeholder={t('aiBatchFill.rulePlaceholder')}
              value={ruleText}
              onChange={e => setRuleText(e.target.value)}
              onPressEnter={e => {
                if (!e.shiftKey) {
                  e.preventDefault();
                  handlePreview();
                }
              }}
              autoSize={{ minRows: 2, maxRows: 4 }}
              style={{ marginBottom: 8 }}
            />
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div style={{ fontSize: 12, color: '#999' }}>
                <ThunderboltOutlined /> {t('aiBatchFill.examplesLabel')}
                {exampleRules.map((rule, i) => (
                  <Button
                    key={i}
                    type="link"
                    size="small"
                    style={{ fontSize: 12, padding: '0 4px' }}
                    onClick={() => setRuleText(rule)}
                  >
                    {rule}
                  </Button>
                ))}
              </div>
              <Button
                type="primary"
                icon={<EyeOutlined />}
                loading={loading}
                onClick={handlePreview}
                disabled={!ruleText.trim()}
              >
                {t('aiBatchFill.previewChanges')}
              </Button>
            </div>
          </div>

          {/* Error */}
          {error && (
            <Alert
              type="error"
              message={t('aiBatchFill.parseFailed')}
              description={<pre style={{ whiteSpace: 'pre-wrap', margin: 0, fontSize: 13 }}>{error}</pre>}
              showIcon
              closable
              onClose={() => setError(null)}
              style={{ marginBottom: 16 }}
            />
          )}

          {/* Loading */}
          {loading && (
            <div style={{ textAlign: 'center', padding: '32px 0' }}>
              <Spin size="large" tip={scope === 'single' ? t('aiBatchFill.parsingRule') : t('aiBatchFill.parsingMultiRule')} />
            </div>
          )}

          {/* Single-table Preview Results */}
          {previewData && !loading && (
            <>
              <Alert
                type="info"
                message={
                  <Space>
                    <span>{t('aiBatchFill.ruleParseLabel')}</span>
                    <Text strong>{previewData.explanation}</Text>
                    <Tag color={previewData.engine === 'llm' ? 'purple' : 'blue'}>
                      {previewData.engine === 'llm' ? t('aiBatchFill.engineLlm') : t('aiBatchFill.engineRule')}
                    </Tag>
                  </Space>
                }
                style={{ marginBottom: 16 }}
              />

              <Row gutter={16} style={{ marginBottom: 16 }}>
                <Col span={8}>
                  <Statistic
                    title={t('aiBatchFill.statAffectedRows')}
                    value={previewData.affected_rows}
                    suffix={t('aiBatchFill.unitRows')}
                    valueStyle={{ color: previewData.affected_rows > 0 ? '#1677ff' : '#999' }}
                  />
                </Col>
                <Col span={8}>
                  <Statistic title={t('aiBatchFill.statAffectedFields')} value={previewData.affected_fields} suffix={t('aiBatchFill.unitFields')} />
                </Col>
                <Col span={8}>
                  <Statistic title={t('aiBatchFill.statTotalChanges')} value={previewData.total_changes} suffix={t('aiBatchFill.unitChanges')} />
                </Col>
              </Row>

              {previewData.changes.length > 0 ? (
                <>
                  <Table
                    size="small"
                    dataSource={previewData.changes}
                    columns={columns}
                    rowKey={(r, i) => `${r.pk_value}_${r.field}_${i}`}
                    pagination={previewData.changes.length > 10 ? { pageSize: 10, size: 'small' } : false}
                    scroll={{ y: 300 }}
                    style={{ marginBottom: 16 }}
                  />

                  {previewData.total_changes > 500 && (
                    <Alert
                      type="warning"
                      message={t('aiBatchFill.tooManyChanges', { n: previewData.total_changes })}
                      style={{ marginBottom: 16 }}
                      showIcon
                    />
                  )}

                  <Alert
                    type="warning"
                    message={t('aiBatchFill.writebackWarningTitle')}
                    description={t('aiBatchFill.writebackWarningDesc')}
                    style={{ marginBottom: 16 }}
                    showIcon
                  />

                  <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                    <Button onClick={handleClose} icon={<CloseOutlined />}>{t('aiBatchFill.cancel')}</Button>
                    <Button onClick={handleReset} icon={<EditOutlined />}>{t('aiBatchFill.adjustRule')}</Button>
                    <Button
                      type="primary"
                      icon={<CheckCircleOutlined />}
                      loading={applying}
                      onClick={handleApply}
                    >
                      {t('aiBatchFill.confirmAndPreview')}
                    </Button>
                  </div>
                </>
              ) : (
                <Alert
                  type="info"
                  message={t('aiBatchFill.noMatchTitle')}
                  description={t('aiBatchFill.noMatchDesc')}
                  showIcon
                />
              )}
            </>
          )}
        </>
      )}
    </Modal>
  );
}
