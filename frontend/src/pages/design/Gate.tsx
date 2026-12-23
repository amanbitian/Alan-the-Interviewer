/** Shows the section only while its switch is on (Admin → Feature switches). */
import React from 'react';
import { Alert, Skeleton } from 'antd';
import { useFeature } from '@/lib/features';

export const Gate: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const on = useFeature('design_practice');
  if (on === undefined) return <Skeleton active paragraph={{ rows: 10 }} />;
  if (!on) {
    return <Alert type="info" showIcon message="This section is turned off" description="An admin can turn it on under Admin → Feature switches." />;
  }
  return <>{children}</>;
};
