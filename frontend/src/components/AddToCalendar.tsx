import { Button } from 'antd';
import { CalendarOutlined } from '@ant-design/icons';
import { googleCalendarUrl, type CalendarEvent } from '@/lib/googleCalendar';

export function AddToCalendar({ size = 'small', type, ...event }: CalendarEvent & {
  size?: 'small' | 'middle';
  type?: 'primary';
}) {
  return (
    <Button size={size} type={type} icon={<CalendarOutlined />} href={googleCalendarUrl(event)} target="_blank" rel="noopener noreferrer">
      Add to Google Calendar
    </Button>
  );
}
