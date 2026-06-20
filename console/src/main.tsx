import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import { ConfigProvider, App as AntApp } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
import { theme } from './theme';
import { AuthProvider } from './context/AuthContext';
import { CapabilityProvider } from './capability';
import { ProjectProvider } from './context/ProjectContext';
import { FillTabsProvider } from './context/FillTabsContext';
import App from './App';
import './utils/toast'; // 全局 message.config(maxCount:1)防 toast 堆叠
import './index.css';
import './styles/skin.css'; // 皮肤层(质感);删此行即回 AntD 默认皮

dayjs.locale('zh-cn');

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider locale={zhCN} theme={theme}>
      <AntApp>
        <BrowserRouter>
          <AuthProvider>
            <CapabilityProvider>
              <ProjectProvider>
                <FillTabsProvider>
                  <App />
                </FillTabsProvider>
              </ProjectProvider>
            </CapabilityProvider>
          </AuthProvider>
        </BrowserRouter>
      </AntApp>
    </ConfigProvider>
  </React.StrictMode>,
);
