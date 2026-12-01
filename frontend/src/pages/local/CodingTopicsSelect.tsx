import React from 'react';
import { Select } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';

/**
 * Coding topics a hiring team can ask for (backend tech.constants.CODING_TOPICS).
 * Empty = the standard choice (difficulty, level and role decide). With topics,
 * the coding problems come from them, the first listed first.
 */
export const CodingTopicsSelect: React.FC<{
  value?: string[];
  onChange?: (v: string[]) => void;
  disabled?: boolean;
  width?: number | string;
  placeholder?: string;
}> = ({ value, onChange, disabled, width = '100%', placeholder = 'Standard questions (any topic)' }) => {
  const topics = useQuery(['coding-topics'], api.getCodingTopics, { staleTime: 60_000 });
  return (
    <Select
      mode="multiple"
      allowClear
      disabled={disabled}
      value={value ?? []}
      onChange={(v) => onChange?.(v)}
      placeholder={placeholder}
      style={{ width }}
      loading={topics.isLoading}
      optionFilterProp="label"
      maxTagCount="responsive"
      options={(topics.data ?? []).map((t) => ({
        value: t.id,
        label: `${t.label} (${t.problems})`,
        disabled: t.problems === 0,
      }))}
    />
  );
};
