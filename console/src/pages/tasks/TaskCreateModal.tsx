import { useEffect, useState } from 'react';
import { Modal, Form, Select, Input, Radio, DatePicker, Alert, App } from 'antd';
import { useProject } from '../../context/ProjectContext';
import { createTask } from '../../api';
import type { FormItem, FolderNode } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '创建失败';

const CYCLE_OPTIONS = [
  { value: 'once', label: '一次性' },
  { value: 'daily', label: '每日' },
  { value: 'weekly', label: '每周' },
  { value: 'monthly', label: '每月' },
];

interface Props {
  open: boolean;
  forms: FormItem[];
  depts: FolderNode[];
  onClose: () => void;
  onCreated: () => void;
}

export default function TaskCreateModal({ open, forms, depts, onClose, onCreated }: Props) {
  const { message } = App.useApp();
  const { currentProjectId } = useProject();
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) form.resetFields();
  }, [open, form]);

  const submit = () => {
    form.validateFields().then(async (v) => {
      setSaving(true);
      try {
        const formIds = v.form_ids as number[];
        const n = await createTask(currentProjectId!, {
          task_name: v.task_name,
          form_ids: formIds,
          target_folder_ids: v.target_folder_ids as number[],
          cycle_type: v.cycle_type,
          // 朴素本地时间(后端按 BJT naive 存),避免 toISOString 的时区偏移。
          due_at: v.due_at ? v.due_at.format('YYYY-MM-DDTHH:mm:ss') : undefined,
          submit_policy: v.submit_policy,
        });
        message.success(formIds.length > 1 ? `已下发任务(拆成 ${n} 条单表任务)` : '任务已创建');
        onClose();
        onCreated();
      } catch (e) {
        message.error(errText(e));
      } finally {
        setSaving(false);
      }
    });
  };

  return (
    <Modal title="新建任务" open={open} onCancel={onClose} onOk={submit} confirmLoading={saving} okText="创建" cancelText="取消" width={560} forceRender>
      <Alert
        type="info" showIcon style={{ margin: '12px 0 16px' }}
        title="任务 = 把一组表单按周期推送给若干部门"
        description="可一次下发多张表 × 部门(谁填) × 周期(什么时候)。每个部门独立完成、分别统计完成率。"
      />
      <Form form={form} layout="vertical" initialValues={{ cycle_type: 'weekly', submit_policy: 'per_folder' }}>
        <Form.Item label="选择表单" name="form_ids" rules={[{ required: true, message: '请选择至少一张表单' }]} extra="可多选:一个任务一次下发多张表填写">
          <Select
            mode="multiple" allowClear placeholder="该任务推送哪些表单(可多选)"
            options={forms.map((f) => ({ value: f.id, label: `${f.form_name}（${f.table_alias}）` }))}
          />
        </Form.Item>
        <Form.Item label="任务名称" name="task_name" rules={[{ required: true, message: '请输入任务名称' }]}>
          <Input placeholder="如:本周项目审批填报" />
        </Form.Item>
        <Form.Item label="推送部门" name="target_folder_ids" rules={[{ required: true, message: '请选择至少一个部门' }]} extra="来自项目的部门目录(folder_type=dept)">
          <Select
            mode="multiple" allowClear placeholder="选择要推送的部门(可多选)"
            options={depts.map((d) => ({ value: d.id, label: d.folder_name }))}
          />
        </Form.Item>
        <Form.Item label="周期" name="cycle_type" rules={[{ required: true }]}>
          <Radio.Group optionType="button" buttonStyle="solid" options={CYCLE_OPTIONS} />
        </Form.Item>
        <Form.Item label="截止时间" name="due_at" rules={[{ required: true, message: '请选择截止时间' }]}>
          <DatePicker showTime style={{ width: '100%' }} format="YYYY-MM-DD HH:mm" placeholder="本周期截止" />
        </Form.Item>
        <Form.Item label="提交策略" name="submit_policy">
          <Radio.Group>
            <Radio value="per_folder">每部门独立完成(分部门统计)</Radio>
            <Radio value="per_task">整体完成一次</Radio>
          </Radio.Group>
        </Form.Item>
      </Form>
    </Modal>
  );
}
