import React, { useState } from 'react';
import { useRouter } from '@/lib/router';
import {
  Table,
  Tag,
  Space,
  Select,
  Input,
  Button,
  Typography,
  Modal,
  Spin,
  Tooltip,
} from 'antd';
import { FileDoneOutlined, FileTextOutlined } from '@ant-design/icons';
import {
  useGetApiBuddyReviewSessions,
  useGetApiBuddyReviewSessionIdProfilesnapshot,
} from '@/api/compat';
import PageConstant from '@/lib/pageConstant';
import type { ColumnsType } from 'antd/es/table';

const { Title, Text } = Typography;

const RECOMMENDED_ACTION_COLOR: Record<string, string> = {
  manual_trust_review: 'orange',
  fraud_ops_review: 'red',
  recruiter_review: 'blue',
  proceed_to_next_stage: 'green',
  followup_interview: 'purple',
  request_additional_documentation: 'default',
};

const STATUS_COLOR: Record<string, string> = {
  created: 'default',
  consent_pending: 'default',
  device_check: 'default',
  ready: 'cyan',
  completed: 'green',
  processing: 'blue',
  in_progress: 'gold',
  failed: 'red',
  abandoned: 'default',
};

export const BuddyReviewerSessionList: React.FC = () => {
  const router = useRouter();
  const [filters, setFilters] = useState<{
    status?: string;
    recommendedAction?: string;
    userId?: number;
    nameFilter?: string;
    emailFilter?: string;
    sortBy?: 'createdAt' | 'completedAt';
    sortDir?: 'ASC' | 'DESC';
    page?: number;
    pageSize?: number;
  }>({ page: 1, pageSize: 20, sortBy: 'createdAt', sortDir: 'DESC' });
  const [resumeSessionId, setResumeSessionId] = useState<string | null>(null);

  const { data, isLoading } = useGetApiBuddyReviewSessions({
    ...filters,
    recommendedAction: filters.recommendedAction || undefined,
    status: filters.status || undefined,
    nameFilter: filters.nameFilter || undefined,
    emailFilter: filters.emailFilter || undefined,
  });

  // Response shape: { success, data: { sessions, total, page, pageSize } }
  const sessions = (data as any)?.data?.sessions ?? [];
  const total = (data as any)?.data?.total ?? 0;
  const currPage = (data as any)?.data?.page ?? 1;
  const pageSize = (data as any)?.data?.pageSize ?? 20;

  // Percentage-based widths + tableLayout='fixed' so the whole table fits
  // any viewport without horizontal scroll. Name + Email are 1.5x wider
  // than the standard column so longer values truncate gracefully.
  // 2×15 + 7×10 = 100%.
  const COL_W = '10%';
  const WIDE_COL_W = '15%';

  const columns: ColumnsType<any> = [
    {
      title: 'Candidate',
      dataIndex: 'candidateName',
      key: 'candidateName',
      width: WIDE_COL_W,
      render: (name, record) => (
        <Space direction="vertical" size={0} style={{ width: '100%' }}>
          <Text
            strong
            ellipsis={{ tooltip: name || `User #${record.userId}` }}
            style={{ width: '100%' }}
          >
            {name || `User #${record.userId}`}
          </Text>
          <Text type="secondary" style={{ fontSize: 12 }}>
            {record.sessionId?.slice(0, 8)}…
          </Text>
        </Space>
      ),
    },
    {
      title: 'Email',
      dataIndex: 'email',
      key: 'email',
      width: WIDE_COL_W,
      ellipsis: { showTitle: false },
      render: (v) =>
        v ? (
          <Text
            copyable={{ text: v }}
            ellipsis={{ tooltip: v }}
            style={{ fontSize: 12, width: '100%' }}
          >
            {v}
          </Text>
        ) : (
          <Text type="secondary">—</Text>
        ),
    },
    {
      title: 'Status',
      dataIndex: 'status',
      key: 'status',
      width: COL_W,
      render: (v) =>
        // eslint-disable-next-line security/detect-object-injection
        v ? <Tag color={STATUS_COLOR[v] ?? 'default'}>{v}</Tag> : '—',
    },
    {
      title: 'Recommended Action',
      dataIndex: 'recommendedAction',
      key: 'recommendedAction',
      width: '14%',
      render: (v) =>
        v ? (
          // eslint-disable-next-line security/detect-object-injection
          <Tag color={RECOMMENDED_ACTION_COLOR[v] ?? 'default'}>
            {v?.replace(/_/g, ' ')}
          </Tag>
        ) : (
          <Text type="secondary">—</Text>
        ),
    },
    {
      title: 'Job',
      dataIndex: 'jobId',
      key: 'jobId',
      width: COL_W,
      render: (jobId: number | null, record) => {
        if (!jobId) return <Text type="secondary">—</Text>;
        return (
          <Space direction="vertical" size={0} style={{ width: '100%' }}>
            <a
              href={record.matchingJobUrl ?? undefined}
              target="_blank"
              rel="noreferrer"
              onClick={(e) => e.stopPropagation()}
              style={{ fontWeight: 600 }}
            >
              {jobId}
            </a>
            {record.matchingJobName && (
              <Text
                type="secondary"
                ellipsis={{ tooltip: record.matchingJobName }}
                style={{ fontSize: 12, width: '100%' }}
              >
                {record.matchingJobName}
              </Text>
            )}
          </Space>
        );
      },
    },
    {
      title: 'Score',
      dataIndex: 'matchingScoreDetailUrl',
      key: 'matchingScoreDetailUrl',
      width: '9%',
      align: 'center',
      render: (url: string, record) => (
        <Tooltip title="Open score details on Matching">
          <a
            href={
              url ??
              `https://matching.turing.com/alan-score-detail/${record.sessionId}`
            }
            target="_blank"
            rel="noreferrer"
            onClick={(e) => e.stopPropagation()}
            aria-label="Open score details on Matching"
          >
            <FileDoneOutlined style={{ fontSize: 16 }} />
          </a>
        </Tooltip>
      ),
    },
    {
      title: 'Profile snapshot',
      key: 'resume',
      width: '9%',
      align: 'center',
      render: (_, record) => (
        <Tooltip
          title={
            record.profileSnapshotId
              ? 'View candidate profile JSON'
              : 'No profile snapshot on this session'
          }
        >
          <Button
            size="small"
            type="text"
            icon={<FileTextOutlined style={{ fontSize: 16 }} />}
            disabled={!record.profileSnapshotId}
            onClick={(e) => {
              e.stopPropagation();
              setResumeSessionId(record.sessionId);
            }}
            aria-label="View candidate profile JSON"
          />
        </Tooltip>
      ),
    },
    {
      title: 'Duration',
      dataIndex: 'durationSeconds',
      key: 'durationSeconds',
      width: '9%',
      render: (v) =>
        v != null ? (
          `${Math.floor(v / 60)}m ${v % 60}s`
        ) : (
          <Text type="secondary">—</Text>
        ),
    },
    {
      title: 'Created',
      dataIndex: 'createdAt',
      key: 'createdAt',
      width: '9%',
      sorter: true,
      sortOrder:
        filters.sortBy === 'createdAt'
          ? filters.sortDir === 'ASC'
            ? 'ascend'
            : 'descend'
          : null,
      render: (v) =>
        v ? (
          new Date(v).toLocaleDateString('en-US', {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
          })
        ) : (
          <Text type="secondary">—</Text>
        ),
    },
  ];

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="large">
      <Space
        align="center"
        style={{ justifyContent: 'space-between', width: '100%' }}
      >
        <Title level={4} style={{ margin: 0 }}>
          Buddy — Reviewer Sessions
        </Title>
        <Text type="secondary">{total} sessions</Text>
      </Space>

      {/* Filters */}
      <Space wrap>
        <Input
          placeholder="Name"
          style={{ width: 200 }}
          onChange={(e) =>
            setFilters((f) => ({
              ...f,
              nameFilter: e.target.value || undefined,
              page: 1,
            }))
          }
        />
        <Input
          placeholder="Email"
          style={{ width: 260 }}
          onChange={(e) =>
            setFilters((f) => ({
              ...f,
              emailFilter: e.target.value || undefined,
              page: 1,
            }))
          }
        />
        <Input
          placeholder="User ID"
          style={{ width: 140 }}
          onChange={(e) =>
            setFilters((f) => ({
              ...f,
              userId: e.target.value ? Number(e.target.value) : undefined,
              page: 1,
            }))
          }
        />
        <Select
          placeholder="Status"
          allowClear
          style={{ width: 160 }}
          onChange={(v) => setFilters((f) => ({ ...f, status: v, page: 1 }))}
          options={[
            { value: 'completed', label: 'Completed' },
            { value: 'processing', label: 'Processing' },
            { value: 'in_progress', label: 'In Progress' },
            { value: 'failed', label: 'Failed' },
          ]}
        />
        <Select
          placeholder="Recommended action"
          allowClear
          style={{ width: 220 }}
          onChange={(v) =>
            setFilters((f) => ({ ...f, recommendedAction: v, page: 1 }))
          }
          options={[
            { value: 'manual_trust_review', label: 'Trust review' },
            { value: 'fraud_ops_review', label: 'Fraud ops' },
            { value: 'recruiter_review', label: 'Recruiter review' },
            { value: 'proceed_to_next_stage', label: 'Proceed' },
            { value: 'followup_interview', label: 'Follow-up interview' },
            {
              value: 'request_additional_documentation',
              label: 'Docs requested',
            },
          ]}
        />
      </Space>

      <Table
        columns={columns}
        dataSource={sessions}
        rowKey="sessionId"
        loading={isLoading}
        tableLayout="fixed"
        onRow={(record) => ({
          onClick: () =>
            router.push(
              `${PageConstant.BUDDY_REVIEWER_SESSIONS}/${record.sessionId}`
            ),
          style: { cursor: 'pointer' },
        })}
        onChange={(pagination, _antdFilters, sorter, extra) => {
          // antd fires this for every table change (sort AND pagination), so
          // branch on extra.action to avoid one handler clobbering the other.
          if (extra.action === 'sort') {
            const s = Array.isArray(sorter) ? sorter[0] : sorter;
            const field =
              (s?.field as 'createdAt' | 'completedAt' | undefined) ??
              undefined;
            const order = s?.order; // 'ascend' | 'descend' | undefined
            setFilters((f) => ({
              ...f,
              sortBy: order && field ? field : 'createdAt',
              sortDir: order === 'ascend' ? 'ASC' : 'DESC',
              page: 1,
            }));
          } else if (extra.action === 'paginate') {
            setFilters((f) => ({
              ...f,
              page: pagination.current,
              pageSize: pagination.pageSize,
            }));
          }
        }}
        pagination={{
          current: currPage,
          pageSize,
          total,
          showSizeChanger: true,
        }}
      />

      <ResumeSnapshotModal
        sessionId={resumeSessionId}
        onClose={() => setResumeSessionId(null)}
      />
    </Space>
  );
};

const ResumeSnapshotModal: React.FC<{
  sessionId: string | null;
  onClose: () => void;
}> = ({ sessionId, onClose }) => {
  const { data, isLoading } = useGetApiBuddyReviewSessionIdProfilesnapshot(
    sessionId ?? '',
    { query: { enabled: !!sessionId } }
  );
  const payload = (data as any)?.data ?? null;
  const rawProfile = payload?.rawProfile ?? null;

  return (
    <Modal
      open={!!sessionId}
      onCancel={onClose}
      footer={null}
      title="Candidate profile snapshot (raw JSON)"
      width={900}
      destroyOnClose
    >
      {isLoading ? (
        <Spin />
      ) : rawProfile ? (
        <pre
          style={{
            maxHeight: '70vh',
            overflow: 'auto',
            background: 'var(--buddy-subtle)',
            padding: 16,
            borderRadius: 4,
            fontSize: 12,
            lineHeight: 1.5,
          }}
        >
          {JSON.stringify(rawProfile, null, 2)}
        </pre>
      ) : (
        <Typography.Text type="secondary">
          No profile snapshot available for this session.
        </Typography.Text>
      )}
    </Modal>
  );
};
