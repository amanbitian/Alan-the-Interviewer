import React, { useEffect, useState, useCallback } from 'react';
import {
  Table,
  Input,
  Typography,
  Select,
  Button,
  Modal,
  Form,
  Row,
  Switch,
  Tag,
  Alert,
  notification,
} from 'antd';
import { EditOutlined } from '@ant-design/icons';
import debounce from 'lodash/debounce';
import { api } from '@/api/client';
import { PromptCheck } from '@/components/PromptCheck';
import { useFeature } from '@/lib/features';
import moment from 'dayjs';
import {
  usePostApiAdminGetbuddyaiprompts,
  usePostApiAdminCreatebuddyaiprompt,
  usePutApiAdminUpdatebuddyaiprompt,
  usePostApiAdminCopybuddyaiprompts,
  useGetApiAdminGetbuddyaimodels,
  usePostApiAdminGetbuddychallengesforprompts,
} from '@/api/compat';
import { PageHeader } from '@/components/PageHeader';

const { Text, Title } = Typography;
const { Option } = Select;

interface Prompt {
  id: string;
  promptKey: string;
  version: string;
  modelId?: number | null;
  modelName?: string | null;
  challengeId?: number | null;
  challengeName?: string | null;
  content: string;
  description?: string | null;
  isActive: number;
  createdBy?: string | null;
  createdAt: number | Date;
  updatedAt: number | Date;
}

interface Challenge {
  challengeId: number;
  challengeName: string;
}

interface Model {
  id: number;
  modelName: string;
  displayName?: string | null;
  provider: string;
}

const BuddyAiPromptsManagement: React.FC = () => {
  const [pagination, setPagination] = useState({
    total: 0,
    current: 1,
    pageSize: 20,
  });

  const [state, setState] = useState({
    isLoadingPrompts: true,
    isFormSubmitting: false,
    prompts: [] as Prompt[],
    challenges: [] as Challenge[],
    filterChallengeId: null as number | null,
    filterActiveOnly: false,
    formMode: '' as '' | 'edit',
    editPromptId: null as string | null,
    // Live form values used to warn about an existing active prompt for the
    // same key + challenge (which would be deactivated on save).
    formPromptKey: '' as string,
    formChallengeId: null as number | null,
    // Sort state — synced to server via sortBy/sortOrder in the list body.
    sortBy: null as string | null,
    sortOrder: null as 'ascend' | 'descend' | null,
  });

  const [modalVisible, setModalVisible] = useState(false);
  const [copyModalVisible, setCopyModalVisible] = useState(false);
  const [copyState, setCopyState] = useState({
    sourceChallengeId: null as number | null,
    targetChallengeId: null as number | null,
    overwrite: false,
    activeOnly: true,
    isSubmitting: false,
  });
  const [form] = Form.useForm();
  const [copyForm] = Form.useForm();

  const getAllPromptsFetch = usePostApiAdminGetbuddyaiprompts();
  const createPromptFn = usePostApiAdminCreatebuddyaiprompt();
  const updatePromptFn = usePutApiAdminUpdatebuddyaiprompt();
  const copyPromptsFn = usePostApiAdminCopybuddyaiprompts();
  const getAllChallengesFetch = usePostApiAdminGetbuddychallengesforprompts();
  const { data: modelsResp } = useGetApiAdminGetbuddyaimodels();

  const models: Model[] = (modelsResp?.data?.models as Model[]) || [];

  const fetchChallenges = async () => {
    try {
      const response = await getAllChallengesFetch.mutateAsync();
      setState((prevState) => ({
        ...prevState,
        challenges: (response.data.challenges as Challenge[]) || [],
      }));
    } catch (error) {
      console.error('Failed to fetch challenges:', error);
    }
  };

  useEffect(() => {
    fetchChallenges();
  }, []);

  const fetchPrompts = async (searchState, currentPagination) => {
    setState((prevState) => ({ ...prevState, isLoadingPrompts: true }));

    const body = {
      offset: (currentPagination.current - 1) * currentPagination.pageSize,
      limit: currentPagination.pageSize,
      filterChallengeId: searchState.filterChallengeId,
      filterPromptKey: null,
      filterActiveOnly: searchState.filterActiveOnly,
      sortBy: searchState.sortBy,
      sortOrder:
        searchState.sortOrder === 'ascend'
          ? 'asc'
          : searchState.sortOrder === 'descend'
          ? 'desc'
          : null,
    };

    try {
      const response = await getAllPromptsFetch.mutateAsync({ data: body });
      setPagination((prev) => ({
        ...prev,
        total: response.data.total,
      }));
      setState((prevState) => ({
        ...prevState,
        isLoadingPrompts: false,
        prompts: (response.data.prompts as Prompt[]) || [],
      }));
    } catch (error: any) {
      console.error('Failed to fetch prompts:', error);
      notification.error({
        message: 'Error',
        description:
          error?.response?.data?.message ||
          'Something went wrong! Please reach out to administrator.',
        placement: 'topRight',
      });
      setState((prevState) => ({ ...prevState, isLoadingPrompts: false }));
    }
  };

  const handleCreatePrompt = async (values: any) => {
    try {
      setState((prev) => ({ ...prev, isFormSubmitting: true }));
      const resp = await createPromptFn.mutateAsync({
        data: {
          promptKey: values.promptKey?.trim(),
          version: values.version?.trim(),
          content: values.content,
          modelId: values.modelId ?? null,
          challengeId: values.challengeId ?? null,
          description: values.description || null,
          isActive: values.isActive !== false,
        },
      });
      if (resp.success) {
        notification.success({
          message: 'Success',
          description: 'Prompt created successfully.',
          placement: 'topRight',
        });
        handleModalClose();
        fetchPrompts(state, pagination);
      }
    } catch (err: any) {
      notification.error({
        message: 'Error',
        description:
          err.response?.data?.message ||
          'Something went wrong! Please reach out to administrator.',
        placement: 'topRight',
      });
    } finally {
      setState((prev) => ({ ...prev, isFormSubmitting: false }));
    }
  };

  const handleUpdatePrompt = async (values: any) => {
    try {
      setState((prev) => ({ ...prev, isFormSubmitting: true }));
      const resp = await updatePromptFn.mutateAsync({
        data: {
          id: state.editPromptId as string,
          content: values.content,
          version: values.version?.trim() || null,
          modelId: values.modelId ?? null,
          challengeId: values.challengeId ?? null,
          description: values.description || null,
          isActive: values.isActive !== false,
        },
      });
      if (resp.success) {
        notification.success({
          message: 'Success',
          description: 'Prompt updated successfully.',
          placement: 'topRight',
        });
        handleModalClose();
        fetchPrompts(state, pagination);
      }
    } catch (err: any) {
      notification.error({
        message: 'Error',
        description:
          err.response?.data?.message ||
          'Something went wrong! Please reach out to administrator.',
        placement: 'topRight',
      });
    } finally {
      setState((prev) => ({ ...prev, isFormSubmitting: false }));
    }
  };

  // Local addition: try a prompt before it goes live (switch `prompt_check`).
  const checkOn = useFeature('prompt_check');
  const [checking, setChecking] = useState(false);
  /** What was compared last: a later change of the text or the model asks again. */
  const [checked, setChecked] = useState<string | null>(null);
  const version = (v: any) => JSON.stringify([v.promptKey, v.content, v.modelId ?? null, v.challengeId ?? null]);

  const startCheck = () => {
    const v = form.getFieldsValue();
    setChecking(false);
    setChecked(version(v));
    return api.startPromptCheck({
      promptKey: v.promptKey ?? '',
      content: v.content ?? '',
      challengeId: v.challengeId ?? null,
      modelId: v.modelId ?? null,
    });
  };

  const onFinish = async (values: any) => {
    const saved = state.prompts.find((p) => p.id === state.editPromptId);
    const alreadyLive =
      saved?.isActive === 1 && version({ ...values, content: saved.content, modelId: saved.modelId, challengeId: saved.challengeId }) === version(values);
    if (checkOn && values.isActive !== false && !alreadyLive && version(values) !== checked) {
      Modal.confirm({
        title: 'This prompt goes live as soon as you save it',
        content: 'You have not compared it with the live prompt yet. The next interview will use it.',
        okText: 'Save anyway',
        okButtonProps: { type: 'default' },
        cancelText: 'Compare first',
        cancelButtonProps: { type: 'primary' },
        onOk: () => save(values),
        onCancel: () => setChecking(true),
      });
      return;
    }
    await save(values);
  };

  const save = async (values: any) => {
    if (!state.formMode) {
      await handleCreatePrompt(values);
    } else {
      await handleUpdatePrompt(values);
    }
  };

  const handleModalClose = () => {
    form.resetFields();
    setChecking(false);
    setChecked(null);
    setModalVisible(false);
    setState((s) => ({
      ...s,
      isFormSubmitting: false,
      formMode: '',
      editPromptId: null,
      formPromptKey: '',
      formChallengeId: null,
    }));
  };

  const debouncedFetchPrompts = useCallback(debounce(fetchPrompts, 500), []);

  useEffect(() => {
    debouncedFetchPrompts(state, pagination);
  }, [
    state.filterChallengeId,
    state.filterActiveOnly,
    state.sortBy,
    state.sortOrder,
    pagination.current,
    pagination.pageSize,
  ]);

  const handleTableChange = (newPagination, _filters, sorter) => {
    setState((prevState) => ({
      ...prevState,
      isLoadingPrompts: true,
      // Ant Design passes an array when multi-column sort is enabled; we only
      // support one column at a time so pick the first, or reset if cleared.
      sortBy:
        (Array.isArray(sorter) ? sorter[0]?.field : sorter?.field) || null,
      sortOrder:
        (Array.isArray(sorter) ? sorter[0]?.order : sorter?.order) || null,
    }));
    setPagination((prev) => ({ ...prev, ...newPagination }));
  };

  const handleFilterChallenge = (value: number | null) => {
    setState((s) => ({ ...s, filterChallengeId: value ?? null }));
    setPagination((p) => ({ ...p, current: 1 }));
  };

  const handleFilterActiveOnly = (checked: boolean) => {
    setState((s) => ({ ...s, filterActiveOnly: checked }));
    setPagination((p) => ({ ...p, current: 1 }));
  };

  const openCreateModal = () => {
    form.resetFields();
    form.setFieldsValue({ isActive: true });
    setState((s) => ({
      ...s,
      formMode: '',
      editPromptId: null,
      formPromptKey: '',
      formChallengeId: null,
    }));
    setModalVisible(true);
  };

  const handleEditPrompt = (prompt: Prompt) => {
    setModalVisible(true);
    setState((s) => ({
      ...s,
      formMode: 'edit',
      editPromptId: prompt.id,
      formPromptKey: prompt.promptKey,
      formChallengeId: prompt.challengeId ?? null,
    }));
    form.setFieldsValue({
      promptKey: prompt.promptKey,
      version: prompt.version,
      modelId: prompt.modelId ?? undefined,
      challengeId: prompt.challengeId ?? undefined,
      content: prompt.content,
      description: prompt.description || '',
      isActive: prompt.isActive === 1,
    });
  };

  const openCopyModal = () => {
    copyForm.resetFields();
    setCopyState({
      sourceChallengeId: null,
      targetChallengeId: state.filterChallengeId ?? null,
      overwrite: false,
      activeOnly: true,
      isSubmitting: false,
    });
    // Prefill the target if the admin already filtered by challenge — makes
    // "copy INTO the challenge I'm looking at" the one-click path.
    copyForm.setFieldsValue({
      sourceChallengeId: undefined,
      targetChallengeId: state.filterChallengeId ?? undefined,
      overwrite: false,
      activeOnly: true,
    });
    setCopyModalVisible(true);
  };

  const handleCopyModalClose = () => {
    copyForm.resetFields();
    setCopyModalVisible(false);
    setCopyState((s) => ({ ...s, isSubmitting: false }));
  };

  const handleCopyPrompts = async (values: any) => {
    try {
      setCopyState((s) => ({ ...s, isSubmitting: true }));
      const resp = await copyPromptsFn.mutateAsync({
        data: {
          sourceChallengeId: values.sourceChallengeId ?? null,
          targetChallengeId: values.targetChallengeId,
          overwrite: !!values.overwrite,
          activeOnly: values.activeOnly !== false,
        },
      });
      if (resp.success) {
        const data = resp.data;
        notification.success({
          message: 'Prompts copied',
          description:
            `Copied ${data.copiedCount}, overwrote ${data.overwrittenCount}, ` +
            `skipped ${data.skippedCount}` +
            (data.skippedKeys?.length
              ? ` (${data.skippedKeys.slice(0, 5).join(', ')}` +
                (data.skippedKeys.length > 5 ? '…' : '') +
                ')'
              : ''),
          placement: 'topRight',
        });
        handleCopyModalClose();
        fetchPrompts(state, pagination);
      }
    } catch (err: any) {
      notification.error({
        message: 'Error',
        description:
          err.response?.data?.message ||
          'Something went wrong! Please reach out to administrator.',
        placement: 'topRight',
      });
    } finally {
      setCopyState((s) => ({ ...s, isSubmitting: false }));
    }
  };

  // Another active prompt for the same key + challenge as the one being
  // created/edited? It will be deactivated on save (single-active invariant).
  const duplicateActivePrompt = state.prompts.find(
    (p) =>
      p.isActive === 1 &&
      p.promptKey === (state.formPromptKey || '').trim() &&
      (p.challengeId ?? null) === (state.formChallengeId ?? null) &&
      p.id !== state.editPromptId
  );

  return (
    <div className="buddy-page">
      <PageHeader title="AI prompts" description="The instructions Buddy's models get, for every interview or for one challenge." />
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: '10px',
          justifyContent: 'space-between',
        }}
      >
        <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
          <Select
            placeholder="Filter by Challenge"
            value={state.filterChallengeId}
            onChange={handleFilterChallenge}
            style={{ width: 320 }}
            allowClear
            showSearch
            filterOption={(input, option) =>
              String(option?.children ?? '')
                .toLowerCase()
                .indexOf(input.toLowerCase()) >= 0
            }
          >
            {state.challenges.map((challenge) => (
              <Option key={challenge.challengeId} value={challenge.challengeId}>
                {challenge.challengeId} - {challenge.challengeName}
              </Option>
            ))}
          </Select>
          <span
            style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}
          >
            <Switch
              checked={state.filterActiveOnly}
              onChange={handleFilterActiveOnly}
            />
            <Text>Active only</Text>
          </span>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <Button onClick={openCopyModal}>Copy from challenge</Button>
          <Button type="primary" onClick={openCreateModal}>
            Add new prompt
          </Button>
        </div>
      </div>
      <Table
        dataSource={state.prompts.map((prompt) => ({
          key: `prompt-${prompt.id}`,
          ...prompt,
        }))}
        columns={[
          {
            title: 'Prompt Key',
            dataIndex: 'promptKey',
            key: 'promptKey',
            width: 180,
            sorter: true,
            sortOrder:
              state.sortBy === 'promptKey' ? state.sortOrder : undefined,
          },
          {
            title: 'Version',
            dataIndex: 'version',
            key: 'version',
            width: 90,
            sorter: true,
            sortOrder: state.sortBy === 'version' ? state.sortOrder : undefined,
          },
          {
            title: 'Model',
            dataIndex: 'modelName',
            key: 'modelName',
            width: 220,
            render: (text: string | null) =>
              text ? (
                <Tag color="blue">{text}</Tag>
              ) : (
                <Text type="secondary">env default</Text>
              ),
          },
          {
            title: 'Challenge',
            dataIndex: 'challengeName',
            key: 'challengeName',
            width: 200,
            render: (text: string | null, record: Prompt) =>
              record.challengeId
                ? `${text ?? ''} (${record.challengeId})`
                : '-',
          },
          {
            title: 'Active',
            dataIndex: 'isActive',
            key: 'isActive',
            width: 90,
            render: (v: number) =>
              v === 1 ? <Tag color="green">Active</Tag> : <Tag>Inactive</Tag>,
          },
          {
            title: 'Created By',
            dataIndex: 'createdBy',
            key: 'createdBy',
            width: 130,
            sorter: true,
            sortOrder:
              state.sortBy === 'createdBy' ? state.sortOrder : undefined,
            render: (text: string | null) =>
              text ? <Text>{text}</Text> : <Text type="secondary">-</Text>,
          },
          {
            title: 'Created At',
            dataIndex: 'createdAt',
            key: 'createdAt',
            width: 180,
            sorter: true,
            sortOrder:
              state.sortBy === 'createdAt' ? state.sortOrder : undefined,
            render: (date: Date) => moment(date).format('YYYY-MM-DD HH:mm:ss'),
          },
          {
            title: 'Updated At',
            dataIndex: 'updatedAt',
            key: 'updatedAt',
            width: 180,
            sorter: true,
            sortOrder:
              state.sortBy === 'updatedAt' ? state.sortOrder : undefined,
            render: (date: Date) => moment(date).format('YYYY-MM-DD HH:mm:ss'),
          },
          {
            title: 'Actions',
            dataIndex: 'buttons',
            key: 'buttons',
            width: 100,
            fixed: 'right',
            render: (_, record: Prompt) => (
              <Button
                type="link"
                icon={<EditOutlined />}
                onClick={() => handleEditPrompt(record)}
              >
                Edit
              </Button>
            ),
          },
        ]}
        loading={state.isLoadingPrompts}
        pagination={pagination}
        onChange={handleTableChange}
        scroll={{ x: 1500 }}
      />
      <Text>Total results: {pagination.total}</Text>
      <Modal
        open={modalVisible}
        footer={null}
        onCancel={handleModalClose}
        width={900}
      >
        <Form
          labelCol={{ span: 6 }}
          wrapperCol={{ span: 18 }}
          form={form}
          name="buddy-prompt-form"
          onFinish={onFinish}
          onValuesChange={(_, all) =>
            setState((s) => ({
              ...s,
              formPromptKey: all.promptKey ?? '',
              formChallengeId: all.challengeId ?? null,
            }))
          }
          style={{ padding: '24px' }}
        >
          <Title style={{ marginBottom: 16 }} level={4}>
            {state.formMode ? 'Update' : 'Create'} Buddy AI Prompt
          </Title>
          {duplicateActivePrompt && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 16 }}
              message={
                `An active prompt with key "${duplicateActivePrompt.promptKey}"` +
                (duplicateActivePrompt.challengeId
                  ? ` for challenge ${duplicateActivePrompt.challengeId}`
                  : ' (global)') +
                ` already exists (version "${duplicateActivePrompt.version}").`
              }
              description="Saving will deactivate it so only this prompt is used for that challenge + step at runtime."
            />
          )}
          <Form.Item
            name="promptKey"
            label="Prompt Key"
            rules={[{ required: true, message: 'Prompt key is required' }]}
            style={{ marginBottom: 16 }}
            extra="e.g. m1_plan, m4_evaluator_fast, m5_scorer, m5_scorer_lightweight, m5_scorer_summary, m5_location_extractor, m5_tier4_face, m5_tier4_curtain, m5_tier4_video, dynamic_followup"
          >
            <Input placeholder="prompt_key" disabled={!!state.formMode} />
          </Form.Item>
          <Form.Item
            name="version"
            label="Version"
            rules={[{ required: true, message: 'Version is required' }]}
            style={{ marginBottom: 16 }}
            extra="Display label only — the runtime selects by active flag, not version. Uniqueness enforced on prompt_key + challenge + version."
          >
            <Input placeholder="2.3" />
          </Form.Item>
          <Form.Item
            name="modelId"
            label="Model"
            style={{ marginBottom: 16 }}
            extra="Leave empty to use the BUDDY_BRAIN_PROVIDER default for this tier"
          >
            <Select
              placeholder="Select model"
              allowClear
              showSearch
              optionFilterProp="children"
            >
              {models.map((m) => (
                <Option key={m.id} value={m.id}>
                  {m.displayName || m.modelName} [{m.provider}]
                </Option>
              ))}
            </Select>
          </Form.Item>
          <Form.Item
            name="challengeId"
            label="Challenge"
            style={{ marginBottom: 16 }}
          >
            <Select
              placeholder="Select Challenge (optional)"
              allowClear
              showSearch
              filterOption={(input, option) =>
                String(option?.children ?? '')
                  .toLowerCase()
                  .indexOf(input.toLowerCase()) >= 0
              }
            >
              {state.challenges.map((challenge) => (
                <Option
                  key={challenge.challengeId}
                  value={challenge.challengeId}
                >
                  {challenge.challengeId} - {challenge.challengeName}
                </Option>
              ))}
            </Select>
          </Form.Item>
          <Form.Item
            name="content"
            label="Prompt Content"
            rules={[{ required: true, message: 'Prompt content is required' }]}
            style={{ marginBottom: 16 }}
          >
            <Input.TextArea
              autoSize={{ minRows: 8, maxRows: 24 }}
              placeholder="Enter the system prompt text"
            />
          </Form.Item>
          <Form.Item
            name="description"
            label="Description"
            style={{ marginBottom: 16 }}
          >
            <Input.TextArea
              autoSize={{ minRows: 2, maxRows: 4 }}
              placeholder="Optional description"
            />
          </Form.Item>
          <Form.Item
            name="isActive"
            label="Active"
            valuePropName="checked"
            style={{ marginBottom: 16 }}
          >
            <Switch />
          </Form.Item>
          {checkOn && (
            <Form.Item
              label="Before it goes live"
              style={{ marginBottom: 16 }}
              extra="Runs the live prompt and this text on earlier answers and lists what changes. Nothing is saved."
            >
              <PromptCheck
                key={state.editPromptId ?? 'new'}
                button="Compare with the live prompt"
                before="Live"
                after="New"
                autoStart={checking}
                start={startCheck}
              />
            </Form.Item>
          )}
          <Form.Item wrapperCol={{ offset: 10, span: 14 }}>
            <Row justify="space-between">
              <Button
                type="primary"
                htmlType="submit"
                loading={state.isFormSubmitting}
              >
                Submit
              </Button>
              <Button onClick={handleModalClose}>Cancel</Button>
            </Row>
          </Form.Item>
        </Form>
      </Modal>
      <Modal
        open={copyModalVisible}
        footer={null}
        onCancel={handleCopyModalClose}
        width={640}
      >
        <Form
          labelCol={{ span: 8 }}
          wrapperCol={{ span: 16 }}
          form={copyForm}
          name="buddy-prompt-copy-form"
          onFinish={handleCopyPrompts}
          style={{ padding: '24px' }}
        >
          <Title style={{ marginBottom: 16 }} level={4}>
            Copy Buddy AI Prompts
          </Title>
          <Text type="secondary" style={{ display: 'block', marginBottom: 16 }}>
            Copies every active system prompt from the source into the target
            challenge. Rows already present in the target (matched on prompt_key
            + version) are skipped unless "Overwrite" is on.
          </Text>
          <Form.Item
            name="sourceChallengeId"
            label="Source challenge"
            extra="Leave empty to copy from GLOBAL prompts (challenge_id NULL)"
            style={{ marginBottom: 16 }}
          >
            <Select
              placeholder="Global (no challenge)"
              allowClear
              showSearch
              filterOption={(input, option) =>
                String(option?.children ?? '')
                  .toLowerCase()
                  .indexOf(input.toLowerCase()) >= 0
              }
            >
              {state.challenges.map((challenge) => (
                <Option
                  key={challenge.challengeId}
                  value={challenge.challengeId}
                >
                  {challenge.challengeId} - {challenge.challengeName}
                </Option>
              ))}
            </Select>
          </Form.Item>
          <Form.Item
            name="targetChallengeId"
            label="Target challenge"
            rules={[
              { required: true, message: 'Target challenge is required' },
            ]}
            style={{ marginBottom: 16 }}
          >
            <Select
              placeholder="Select target challenge"
              showSearch
              filterOption={(input, option) =>
                String(option?.children ?? '')
                  .toLowerCase()
                  .indexOf(input.toLowerCase()) >= 0
              }
            >
              {state.challenges.map((challenge) => (
                <Option
                  key={challenge.challengeId}
                  value={challenge.challengeId}
                >
                  {challenge.challengeId} - {challenge.challengeName}
                </Option>
              ))}
            </Select>
          </Form.Item>
          <Form.Item
            name="activeOnly"
            label="Active only"
            valuePropName="checked"
            extra="Only copy prompts that are active in the source"
            style={{ marginBottom: 16 }}
          >
            <Switch defaultChecked />
          </Form.Item>
          <Form.Item
            name="overwrite"
            label="Overwrite conflicts"
            valuePropName="checked"
            extra="If a prompt already exists in the target for the same key + version, replace its content with the source"
            style={{ marginBottom: 16 }}
          >
            <Switch />
          </Form.Item>
          <Form.Item wrapperCol={{ offset: 10, span: 14 }}>
            <Row justify="space-between">
              <Button
                type="primary"
                htmlType="submit"
                loading={copyState.isSubmitting}
              >
                Copy prompts
              </Button>
              <Button onClick={handleCopyModalClose}>Cancel</Button>
            </Row>
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
};

export default BuddyAiPromptsManagement;
