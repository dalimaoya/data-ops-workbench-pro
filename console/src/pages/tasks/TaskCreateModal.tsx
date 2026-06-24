import { useEffect, useState } from 'react';
import { Modal, Form, Select, Input, Radio, DatePicker, Alert, App } from 'antd';
import dayjs from 'dayjs';
import { useProject } from '../../context/ProjectContext';
import { createTask, updateTask } from '../../api';
import type { FormItem, FolderNode, TaskItem } from '../../api/types';

const errText = (e: any): string => e?.response?.data?.detail || e?.message || '操作失败';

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
  editing?: TaskItem | null;   // 给了=编辑模式(表单不可改,套到该组每条后端 task)
  onClose: () => void;
  onCreated: () => void;
}

export default function TaskCreateModal({ open, forms, depts, editing, onClose, onCreated }: Props) {
  const { message } = App.useApp();
  const { currentProjectId } = useProject();
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);
  const isEdit = !!editing;

  useEffect(() => {
    if (!open) return;
    if (editing) {
      form.setFieldsValue({
        form_ids: editing.form_ids ?? [],
        task_name: editing.task_name,
        target_folder_ids: editing.target_folder_ids ?? [],
        cycle_type: editing.cycle_type,
        due_at: editing.due_at_raw ? dayjs(editing.due_at_raw) : undefined,
        submit_policy: editing.submit_policy ?? 'per_folder',
      });
    } else {
      form.resetFields();
    }
  }, [open, editing, form]);

  const submit = () => {
    form.validateFields().then(async (v) => {
      setSaving(true);
      // 朴素本地时间(后端按 BJT naive 存),避免 toISOString 的时区偏移。
      const due_at = v.due_at ? v.due_at.format('YYYY-MM-DDTHH:mm:ss') : undefined;
      try {
        if (isEdit) {
          await updateTask(editing!.task_ids ?? [editing!.id], {
            task_name: v.task_name,
            target_folder_ids: v.target_folder_ids as number[],
            cycle_type: v.cycle_type,
            due_at,
            submit_policy: v.submit_policy,
          });
          message.success('任务已保存');
        } else {
          const formIds = v.form_ids as number[];
          const n = await createTask(currentProjectId!, {
            task_name: v.task_name,
            form_ids: formIds,
            target_folder_ids: v.target_folder_ids as number[],
            cycle_type: v.cycle_type,
            due_at,
            submit_policy: v.submit_policy,
          });
          message.success(formIds.length > 1 ? `已下发任务(拆成 ${n} 条单表任务)` : '任务已创建');
        }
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
    <Modal title={isEdit ? '编辑任务' : '新建任务'} open={open} onCancel={onClose} onOk={submit}
      confirmLoading={saving} okText={isEdit ? '保存' : '创建'} cancelText="取消" width={560} forceRender>
      <Alert
        type="info" showIcon style={{ margin: '12px 0 16px' }}
        title="任务 = 把一组表单按周期推送给若干部门"
        description={isEdit
          ? '编辑会套用到该任务下的所有表单子任务;表单集合不可改(如需增减表请新建)。'
          : '可一次下发多张表 × 部门(谁填) × 周期(什么时候)。每个部门独立完成、分别统计完成率。'}
      />
      <Form form={form} layout="vertical" initialValues={{ cycle_type: 'weekly', submit_policy: 'per_folder' }}>
        <Form.Item label="选择表单" name="form_ids" rules={[{ required: true, message: '请选择至少一张表单' }]}
          extra={isEdit ? '编辑模式下表单不可更改' : '可多选:一个任务一次下发多张表填写'}>
          <Select
            mode="multiple" allowClear placeholder="该任务推送哪些表单(可多选)" disabled={isEdit}
            options={forms.map((f) => ({ value: f.id, label: `${f.form_name}（${f.table_alias}）` }))}
          />
        </Form.Item>
        <Form.Item label="任务名称" name="task_name" rules={[{ required: true, message: '请输入任务名称' }]}>
          <Input placeholder="如:本周项目审批填报" />
        </Form.Item>
        <Form.Item label="推送部门" name="target_folder_ids" rules={[{ required: true, message: '请选择至少一个部门' }]} extra="来自项目的部门目录">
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
