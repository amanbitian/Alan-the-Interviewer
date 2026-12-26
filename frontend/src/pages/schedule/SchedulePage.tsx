import { Button } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { PageHeader } from '@/components/PageHeader';
import { Upcoming } from '@/pages/blueprint/Upcoming';

/** Every interview that is planned for later, with its button for Google Calendar. */
export default function SchedulePage() {
  const navigate = useNavigate();
  return (
    <div className="buddy-page">
      <PageHeader title="Schedule" description="Plan an interview for later and put it in your Google Calendar.">
        <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate('/mock-interview', { state: { later: true } })}>
          Schedule interview
        </Button>
      </PageHeader>
      <Upcoming showEmpty />
    </div>
  );
}
