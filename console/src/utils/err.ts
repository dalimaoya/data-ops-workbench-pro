// 统一错误文案。关键:FastAPI 422 的 detail 是 pydantic 错误对象数组,直接当 React child
// 渲染(ErrorBlock description / message.error)会抛 "Objects are not valid as a React child"
// → React 19 卸载整树白屏。这里保证永远返回字符串,各页统一引用,替代以前每页各写一份。
export function errText(e: any, fallback = '操作失败'): string {
  const d = e?.response?.data?.detail;
  if (Array.isArray(d)) return d.map((x) => x?.msg || (typeof x === 'string' ? x : JSON.stringify(x))).join('; ');
  if (d && typeof d === 'object') return JSON.stringify(d);
  return (typeof d === 'string' && d) || e?.message || fallback;
}
