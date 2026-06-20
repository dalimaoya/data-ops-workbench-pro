import { useEffect, useState } from 'react';
import { Card, Tabs, Empty, Select, Space, Typography } from 'antd';
import { FormOutlined } from '@ant-design/icons';
import { useProject } from '../../context/ProjectContext';
import { useFillTabs } from '../../context/FillTabsContext';
import { fetchForms } from '../../api';
import type { FormItem } from '../../api/types';
import FormFillPanel from './FormFillPanel';

export default function FillWorkbench() {
  const { currentProjectId } = useProject();
  const { tabs, activeId, openForm, closeForm, setActive } = useFillTabs();
  const [forms, setForms] = useState<FormItem[]>([]);

  useEffect(() => {
    if (currentProjectId) fetchForms(currentProjectId).then(setForms);
  }, [currentProjectId]);

  const opener = (
    <Select
      style={{ width: 260 }}
      placeholder="打开表单填报(可同时开多张)"
      value={null}
      suffixIcon={<FormOutlined />}
      onChange={(id) => { const f = forms.find((x) => x.id === id); if (f) openForm(f); }}
      options={forms.map((f) => ({ value: f.id, label: `${f.form_name}（${f.table_alias}）`, disabled: tabs.some((t) => t.id === f.id) }))}
    />
  );

  if (tabs.length === 0) {
    return (
      <Card>
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={<Space orientation="vertical" size={4}><span>还没有打开任何填报表</span><Typography.Text type="secondary" style={{ fontSize: 12 }}>从下方选择,或在「表单」点「填报」打开;可同时打开多张表</Typography.Text></Space>}
        >
          {opener}
        </Empty>
      </Card>
    );
  }

  return (
    <Card styles={{ body: { paddingTop: 12 } }}>
      <Tabs
        type="editable-card"
        hideAdd
        activeKey={activeId != null ? String(activeId) : undefined}
        onChange={(k) => setActive(Number(k))}
        onEdit={(key, action) => { if (action === 'remove') closeForm(Number(key)); }}
        tabBarExtraContent={{ right: opener }}
        items={tabs.map((t) => ({
          key: String(t.id),
          label: t.form_name,
          children: <FormFillPanel form={t} />,
        }))}
      />
    </Card>
  );
}
