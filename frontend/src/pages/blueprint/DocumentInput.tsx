import { useState } from 'react';
import { Alert, Button, Form, Input, Space, Typography, Upload } from 'antd';
import { UploadOutlined } from '@ant-design/icons';
import { errorMessage } from '@/api/client';
import { blueprintApi } from '@/api/blueprint';

const ACCEPT = '.pdf,.docx,.txt,.md,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain,text/markdown';

/** A resume or job description: paste it, or upload a file and check the text that was read. */
export function DocumentInput({ label, value, problem, placeholder, onChange, onBusy }: {
  label: string;
  value: string;
  problem?: string;
  placeholder: string;
  onChange: (text: string) => void;
  onBusy: (busy: boolean) => void;
}) {
  const [reading, setReading] = useState(false);
  const [readError, setReadError] = useState<string>();

  const read = async (file: File) => {
    setReading(true);
    onBusy(true);
    setReadError(undefined);
    try {
      onChange((await blueprintApi.documentText(file)).text);
    } catch (e) {
      setReadError(errorMessage(e));
    } finally {
      setReading(false);
      onBusy(false);
    }
  };

  return (
    <Form.Item label={label} validateStatus={problem ? 'error' : undefined} help={problem}>
      <Space direction="vertical" style={{ width: '100%' }}>
        <Input.TextArea aria-label={label} rows={5} value={value} disabled={reading} placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)} />
        <Space wrap>
          <Upload accept={ACCEPT} showUploadList={false} disabled={reading}
            beforeUpload={(file) => { void read(file); return false; }}>
            <Button icon={<UploadOutlined />} loading={reading}>Upload a file</Button>
          </Upload>
          <Typography.Text type="secondary">PDF, Word (.docx), TXT or Markdown</Typography.Text>
        </Space>
        {readError && <Alert type="error" showIcon message={readError} />}
      </Space>
    </Form.Item>
  );
}
