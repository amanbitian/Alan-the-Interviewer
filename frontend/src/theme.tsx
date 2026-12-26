import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import { ConfigProvider, App as AntApp, theme as antdTheme } from 'antd';

type Mode = 'light' | 'dark';
const KEY = 'alan.theme';

const ThemeCtx = createContext<{ mode: Mode; toggle: () => void }>({
  mode: 'light',
  toggle: () => undefined,
});

export const useThemeMode = () => useContext(ThemeCtx);

function readMode(): Mode {
  try {
    return localStorage.getItem(KEY) === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

export const ThemeProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [mode, setMode] = useState<Mode>(readMode);
  useEffect(() => {
    document.documentElement.dataset.theme = mode;
    try {
      localStorage.setItem(KEY, mode);
    } catch {
      /* ignore */
    }
  }, [mode]);
  const value = useMemo(
    () => ({ mode, toggle: () => setMode((m) => (m === 'light' ? 'dark' : 'light')) }),
    [mode]
  );
  return (
    <ThemeCtx.Provider value={value}>
      <ConfigProvider
        theme={{
          algorithm: mode === 'dark' ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
          token: {
            colorPrimary: '#3b5bdb', borderRadius: 6, fontSize: 14,
            fontFamily: "'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, 'Helvetica Neue', Arial, sans-serif",
            ...(mode === 'light' && {
              colorText: '#1c2333', colorTextSecondary: '#5d6677', colorTextDescription: '#5d6677',
              colorBorder: '#d3d8e0', colorBorderSecondary: '#e2e5ea', colorBgLayout: '#f5f6f8',
            }),
            ...(mode === 'dark' && { colorLink: '#8ea3f5', colorLinkHover: '#b3c1fa' }),
          },
          components: {
            Menu: { itemHeight: 34, itemMarginBlock: 2, iconMarginInlineEnd: 10, ...(mode === 'dark' && { itemSelectedColor: '#b3c1fa' }) },
            Table: { headerSplitColor: 'transparent', ...(mode === 'light' && { headerBg: '#f8f9fb', headerColor: '#5d6677' }) },
            Card: { headerFontSize: 15 },
          },
        }}
      >
        <AntApp>{children}</AntApp>
      </ConfigProvider>
    </ThemeCtx.Provider>
  );
};
