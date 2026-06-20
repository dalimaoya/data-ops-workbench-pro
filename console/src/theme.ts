import type { ThemeConfig } from 'antd';

// 控制台主题。换肤只改这里。
export const theme: ThemeConfig = {
  token: {
    colorPrimary: '#3b5bdb',
    borderRadius: 8,
    fontSize: 14,
    colorBgLayout: '#f0f2f5',
  },
  components: {
    Layout: {
      headerBg: '#ffffff',
      siderBg: '#001529',
    },
    Menu: {
      darkItemBg: '#001529',
      darkSubMenuItemBg: '#000c17',
    },
  },
};
