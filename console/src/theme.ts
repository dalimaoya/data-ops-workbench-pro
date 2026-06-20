import type { ThemeConfig } from 'antd';

// 控制台主题(吸收设计稿 v04 的 token)。换肤主入口;质感(渐变/阴影/底纹)见 styles/skin.css。
// 圆角分层:控件基线 10(设计稿 --radius2 区间),卡片 16~18 —— 不要全局 18,会把输入框/小按钮搞过圆。
export const theme: ThemeConfig = {
  cssVar: {},
  token: {
    colorPrimary: '#1f64e8',
    colorInfo: '#1f64e8',
    colorLink: '#1f64e8',
    colorBgLayout: '#eef4fb',
    colorText: '#102033',
    colorTextSecondary: '#66758a',
    colorBorderSecondary: '#edf2f8',
    borderRadius: 10,
    borderRadiusLG: 16,
    fontSize: 14,
    fontFamily:
      "-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',Arial,sans-serif",
  },
  components: {
    Layout: {
      headerBg: 'rgba(255,255,255,0.86)',
      siderBg: '#06172b',
      bodyBg: '#eef4fb',
    },
    Menu: {
      darkItemBg: 'transparent',
      darkSubMenuItemBg: 'transparent',
      darkItemColor: '#a8bfd9',
      darkItemHoverColor: '#ffffff',
      darkItemSelectedColor: '#ffffff',
      darkItemSelectedBg: '#1f64e8', // 基线;skin.css 升级成渐变 + 青色辉光条
    },
    Card: {
      borderRadiusLG: 18,
    },
    Button: {
      borderRadius: 11,
    },
  },
};
