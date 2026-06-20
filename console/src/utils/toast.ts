import { message } from 'antd';

// 防 toast 堆叠:全站最多 1 条、距顶 64px(吸收自 smart-data-platform W13.5)。
message.config({ maxCount: 1, top: 64 });

/**
 * 统一轻提示入口(success / warning / info)。
 * 故意不收 error —— 列表加载错误请用 <ErrorBlock>(持久显示 + 重试),
 * 而 mutation 错误(提交/删除等)直接用 message.error 一闪即逝即可。
 * 收口好处:未来切 toast 库 / 加埋点 / 接 sentry 只改这一处。
 */
export const toast = {
  success: (msg: string) => message.success(msg),
  warning: (msg: string) => message.warning(msg),
  info: (msg: string) => message.info(msg),
};
